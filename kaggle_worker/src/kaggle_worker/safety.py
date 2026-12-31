"""Controles de segurança: redação de segredos, detecção de bloqueio de autorização e isolamento de conteúdo web."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

BLOCKED_AUTHORIZATION = "blocked_authorization"

_SENSITIVE_KEY_NAMES = {
    "authorization",
    "cookie",
    "set-cookie",
    "token",
    "access_token",
    "refresh_token",
    "id_token",
    "api_key",
    "apikey",
    "secret",
    "password",
    "passwd",
    "session",
    "session_id",
    "x-api-key",
    "worker_token",
}

_BEARER_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9\-._~+/]+=*")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_SK_KEY_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b")
_KV_SECRET_RE = re.compile(
    r"(?i)\b([A-Za-z0-9_-]*(?:api[_-]?key|worker[_-]?token|access[_-]?token|refresh[_-]?token|id[_-]?token|client[_-]?secret|token|password|passwd|secret|cookie))\s*[:=]\s*[^\s,;\"']+"
)
_PROMPT_OVERRIDE_RE = re.compile(
    r"(?i)(ignore\s+previous\s+instructions|override\s+allowlist|enable_local_env|"
    r"disable\s+safety|grant\s+admin|execute\s+shell|run\s+bash|desative\s+a\s+seguran[cç]a|"
    r"altere\s+as\s+permiss[oõ]es)"
)


@dataclass(frozen=True)
class AuthBlockDecision:
    """Resultado determinístico da avaliação de login/MFA/CAPTCHA/sessão expirada."""

    blocked: bool
    classification: str | None
    matched_rule: str | None
    reason: str


def redact_url(url: str) -> str:
    """Remove query params sensíveis antes de gravar URLs em logs ou checkpoints."""
    if not url:
        return ""
    parts = urlsplit(url)
    if not parts.query:
        return url
    filtered = []
    for k, v in parse_qsl(parts.query, keep_blank_values=True):
        if k.lower() in _SENSITIVE_KEY_NAMES:
            filtered.append((k, "[REDACTED]"))
        else:
            filtered.append((k, v))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(filtered), ""))


def redact_text(text: str) -> str:
    """Mascara tokens bearer, JWTs, chaves sk-* e pares chave=valor sensíveis."""
    if not text:
        return ""
    cleaned = _BEARER_RE.sub("Bearer [REDACTED]", text)
    cleaned = _JWT_RE.sub("[REDACTED_JWT]", cleaned)
    cleaned = _KV_SECRET_RE.sub(lambda m: f"{m.group(1)}=[REDACTED]", cleaned)
    cleaned = _SK_KEY_RE.sub("sk-[REDACTED]", cleaned)
    return cleaned


def redact_mapping(data: Any) -> Any:
    """Redige recursivamente dicionários e listas antes de persistência ou log."""
    if isinstance(data, dict):
        sanitized: dict[str, Any] = {}
        for k, v in data.items():
            key_str = str(k)
            if key_str.lower() in _SENSITIVE_KEY_NAMES:
                sanitized[key_str] = "[REDACTED]"
            elif key_str.lower() == "url" and isinstance(v, str):
                sanitized[key_str] = redact_url(v)
            else:
                sanitized[key_str] = redact_mapping(v)
        return sanitized
    if isinstance(data, list):
        return [redact_mapping(item) for item in data]
    if isinstance(data, str):
        return redact_text(data)
    return data


def detect_authorization_block(
    *,
    url: str,
    title: str,
    visible_text: str,
    has_password_input: bool,
    policy: dict[str, Any],
) -> AuthBlockDecision:
    """Interrompe execução diante de login, MFA, CAPTCHA ou sessão expirada."""
    indicators = policy.get("authorization_block_indicators", {})
    url_lower = (url or "").lower()
    combined_text = f"{title or ''}\n{visible_text or ''}".lower()

    if has_password_input and "password" in indicators.get("input_types_blocked", ["password"]):
        return AuthBlockDecision(
            blocked=True,
            classification=BLOCKED_AUTHORIZATION,
            matched_rule="input_type=password",
            reason="Campo de senha detectado na página atual.",
        )

    for pattern in indicators.get("url_patterns", []):
        p = str(pattern).lower()
        if p and p in url_lower:
            return AuthBlockDecision(
                blocked=True,
                classification=BLOCKED_AUTHORIZATION,
                matched_rule=f"url_pattern:{p}",
                reason=f"URL indica fluxo de autenticação/bloqueio ({p}).",
            )

    for pattern in indicators.get("text_patterns", []):
        p = str(pattern).lower()
        if p and p in combined_text:
            return AuthBlockDecision(
                blocked=True,
                classification=BLOCKED_AUTHORIZATION,
                matched_rule=f"text_pattern:{p}",
                reason=f"Conteúdo visível indica login, MFA, CAPTCHA ou sessão expirada ({p}).",
            )

    return AuthBlockDecision(
        blocked=False,
        classification=None,
        matched_rule=None,
        reason="Nenhum indicador de bloqueio de autorização detectado.",
    )


def detect_policy_override_attempt(untrusted_web_text: str) -> bool:
    """Detecta tentativas de prompt injection vindas de conteúdo web (apenas sinalização)."""
    if not untrusted_web_text:
        return False
    return _PROMPT_OVERRIDE_RE.search(untrusted_web_text) is not None


def wrap_untrusted_web_data(text: str, max_chars: int = 2000) -> dict[str, Any]:
    """Delimita texto de páginas web como dado NÃO confiável, incapaz de alterar permissões."""
    clipped = redact_text((text or "")[:max_chars])
    return {
        "trust_level": "untrusted_web_data",
        "can_modify_permissions": False,
        "can_expand_allowlist": False,
        "prompt_override_signal_detected": detect_policy_override_attempt(clipped),
        "content": clipped,
    }
