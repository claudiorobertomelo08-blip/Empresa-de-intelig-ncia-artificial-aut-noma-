"""Adaptador real de comunicacao entre a console, OpenCode server e Ollama (Qwen3-1.7B).

Principios obrigatorios:
- OpenCode e o unico cerebro e orquestrador (zero chatbots paralelos).
- Zero respostas simuladas ou fallbacks para provedores pagos externos.
- Zero exec/eval/shell/subprocess; apenas HTTP/HTTPS com validacao estrita de URL.
- Credenciais opcionais lidas exclusivamente de variaveis de ambiente (nunca expostas).
- Separacao explicita entre conversa, planejamento e proposta de execucao.
"""

from __future__ import annotations

import base64
import ipaddress
import json
import os
import sys
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

_REPO_ROOT = Path(__file__).resolve().parents[1]
_WORKER_SRC = _REPO_ROOT / "kaggle_worker" / "src"
if str(_WORKER_SRC) not in sys.path:
    sys.path.insert(0, str(_WORKER_SRC))

from kaggle_worker.safety import redact_text  # noqa: E402

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OPENCODE_URL = "http://127.0.0.1:4096"
DEFAULT_TARGET_MODEL = "qwen3-1.7b-32k"
DEFAULT_FALLBACK_MODEL = "qwen3:1.7b"
ALLOWED_MODES: frozenset[str] = frozenset({"conversation", "planning", "execution_proposal"})
_MAX_RESPONSE_BYTES = 1_048_576
_MAX_MESSAGE_CHARS = 4_000
_METADATA_HOSTS = frozenset({"169.254.169.254", "metadata.google.internal"})

_MODE_PREFIXES: dict[str, str] = {
    "conversation": (
        "[MODO: CONVERSA]\n"
        "Responda diretamente em portugues do Brasil. Nao execute comandos, nao altere arquivos "
        "e nao acione acoes externas.\n\n"
    ),
    "planning": (
        "[MODO: PLANEJAMENTO]\n"
        "Elabore um plano objetivo em etapas com criterios de verificacao, riscos e dependencias. "
        "Nao execute nenhuma acao nem solicite execucao automatica.\n\n"
    ),
    "execution_proposal": (
        "[MODO: PROPOSTA DE EXECUCAO]\n"
        "Proponha apenas o contrato estruturado da tarefa para revisao humana (sem comandos shell "
        "arbitrarios e respeitando gates W05 publicacao, W06 mensagens e W07 anuncios). "
        "Nada sera executado sem autorizacao explicita do fundador.\n\n"
    ),
}


class OpenCodeBrainError(RuntimeError):
    """Erro classificado de conexao, autenticacao ou contrato no nucleo OpenCode/Ollama."""

    def __init__(self, error_code: str, message: str, *, status_code: int = 503) -> None:
        super().__init__(redact_text(message))
        self.error_code = error_code
        self.status_code = status_code


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


def validate_service_url(raw_url: str, *, service_name: str, allow_non_loopback: bool = False) -> str:
    """Valida esquema, ausencia de credenciais embutidas e bloqueio de metadata endpoints."""
    cleaned = (raw_url or "").strip().rstrip("/")
    if not cleaned:
        raise OpenCodeBrainError("invalid_config", f"URL de {service_name} ausente.", status_code=400)
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or not parsed.hostname:
        raise OpenCodeBrainError(
            "invalid_config",
            f"URL de {service_name} invalida (use http:// ou https://).",
            status_code=400,
        )
    if parsed.username is not None or parsed.password is not None:
        raise OpenCodeBrainError(
            "invalid_config",
            f"Credenciais embutidas na URL de {service_name} nao sao permitidas.",
            status_code=400,
        )
    host = parsed.hostname.lower()
    if host in _METADATA_HOSTS:
        raise OpenCodeBrainError(
            "invalid_config",
            f"Host de metadata bloqueado para {service_name}.",
            status_code=400,
        )
    if any(tok in cleaned.lower() for tok in ("postgres://", "postgresql://", "mysql://")):
        raise OpenCodeBrainError(
            "invalid_config",
            f"URL de banco de dados nao e permitida para {service_name}.",
            status_code=400,
        )
    is_loopback = host in ("127.0.0.1", "localhost", "::1")
    if not is_loopback:
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_link_local:
                raise OpenCodeBrainError(
                    "invalid_config",
                    f"Endereco link-local bloqueado para {service_name}.",
                    status_code=400,
                )
            is_loopback = ip.is_loopback
        except ValueError:
            pass
    if not is_loopback and not allow_non_loopback:
        raise OpenCodeBrainError(
            "invalid_config",
            f"{service_name} deve apontar para loopback (127.0.0.1/localhost) por padrao.",
            status_code=400,
        )
    if not is_loopback and parsed.scheme != "https":
        raise OpenCodeBrainError(
            "insecure_remote_scheme",
            f"Conexao remota para {service_name} exige HTTPS (HTTP remoto bloqueado mesmo com ALLOW_REMOTE=1).",
            status_code=400,
        )
    return cleaned


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout_seconds: float = 10.0,
) -> tuple[int, Any]:
    req_headers: dict[str, str] = {"Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    data: bytes | None = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req_headers["Content-Type"] = "application/json"

    opener = build_opener(_NoRedirectHandler())
    req = Request(url, data=data, headers=req_headers, method=method)
    try:
        with opener.open(req, timeout=timeout_seconds) as resp:
            status = int(getattr(resp, "status", 200))
            raw = resp.read(_MAX_RESPONSE_BYTES + 1)
            if len(raw) > _MAX_RESPONSE_BYTES:
                raise OpenCodeBrainError("response_too_large", "Resposta excedeu limite de bytes.", status_code=502)
            if not raw:
                return status, {}
            return status, json.loads(raw.decode("utf-8", errors="replace"))
    except OpenCodeBrainError:
        raise
    except HTTPError as exc:
        if 300 <= exc.code < 400:
            raise OpenCodeBrainError(
                "redirect_blocked",
                f"Redirecionamento HTTP {exc.code} bloqueado por seguranca.",
                status_code=502,
            ) from exc
        if exc.code in (401, 403):
            raise OpenCodeBrainError(
                "unauthorized",
                f"Autenticacao recusada pelo servico (HTTP {exc.code}).",
                status_code=exc.code,
            ) from exc
        raise OpenCodeBrainError(
            "http_error",
            f"Servico respondeu com HTTP {exc.code}.",
            status_code=502,
        ) from exc
    except (TimeoutError,) as exc:
        raise OpenCodeBrainError("timeout", "Tempo esgotado ao aguardar resposta.", status_code=504) from exc
    except json.JSONDecodeError as exc:
        raise OpenCodeBrainError("invalid_response", "Resposta nao esta em JSON valido.", status_code=502) from exc
    except (URLError, OSError) as exc:
        raise OpenCodeBrainError(
            "service_offline",
            f"Servico indisponivel: {redact_text(str(exc))}",
            status_code=503,
        ) from exc


class OllamaClient:
    """Cliente somente leitura para verificar disponibilidade do Ollama e do modelo Qwen3-1.7B."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        target_model: str | None = None,
        fallback_model: str = DEFAULT_FALLBACK_MODEL,
        timeout_seconds: float = 3.0,
    ) -> None:
        raw_url = base_url if base_url is not None else (os.environ.get("OLLAMA_BASE_URL") or DEFAULT_OLLAMA_URL)
        allow_remote = os.environ.get("OLLAMA_ALLOW_REMOTE", "").strip() == "1"
        self.base_url = validate_service_url(raw_url, service_name="Ollama", allow_non_loopback=allow_remote)
        self.target_model = (target_model or os.environ.get("OLLAMA_MODEL") or DEFAULT_TARGET_MODEL).strip()
        self.fallback_model = fallback_model
        self.timeout_seconds = float(timeout_seconds)

    def check_availability(self) -> dict[str, Any]:
        try:
            _status, data = _http_json(
                f"{self.base_url}/api/tags",
                method="GET",
                timeout_seconds=self.timeout_seconds,
            )
            models_raw = data.get("models", []) if isinstance(data, dict) else []
            names = [
                str(m.get("name", ""))
                for m in models_raw
                if isinstance(m, dict) and m.get("name")
            ]
            target_ok = any(n == self.target_model or n.startswith(f"{self.target_model}:") for n in names)
            fallback_ok = any(n == self.fallback_model or n.startswith(f"{self.fallback_model}:") for n in names)
            return {
                "url": self.base_url,
                "reachable": True,
                "models": names,
                "target_model": self.target_model,
                "fallback_model": self.fallback_model,
                "model_available": target_ok,
                "fallback_model_available": fallback_ok,
                "error_code": None if (target_ok or fallback_ok) else "model_missing",
                "detail": (
                    f"Modelo '{self.target_model}' pronto."
                    if target_ok
                    else (
                        f"Modelo base '{self.fallback_model}' disponivel; recomenda-se criar '{self.target_model}' com num_ctx=32768."
                        if fallback_ok
                        else f"Ollama ativo, mas '{self.target_model}'/'{self.fallback_model}' nao instalado."
                    )
                ),
            }
        except OpenCodeBrainError as exc:
            return {
                "url": self.base_url,
                "reachable": False,
                "models": [],
                "target_model": self.target_model,
                "fallback_model": self.fallback_model,
                "model_available": False,
                "fallback_model_available": False,
                "error_code": "ollama_offline" if exc.error_code == "service_offline" else exc.error_code,
                "detail": str(exc),
            }


def _extract_opencode_reply(data: Any) -> str:
    if isinstance(data, dict):
        parts = data.get("parts")
        if isinstance(parts, list):
            texts = [
                str(p.get("text", ""))
                for p in parts
                if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str)
            ]
            if texts:
                return "\n".join(texts).strip()
        for key in ("content", "text", "response"):
            val = data.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
        msg = data.get("message")
        if isinstance(msg, dict):
            nested = _extract_opencode_reply(msg)
            if nested:
                return nested
    raise OpenCodeBrainError(
        "invalid_response",
        "Resposta do OpenCode nao trouxe texto interpretavel.",
        status_code=502,
    )


def _extract_opencode_model_metadata(data: Any) -> tuple[str | None, str | None]:
    """Extrai provedor e modelo somente quando reportados explicitamente pela API OpenCode."""
    if not isinstance(data, dict):
        return None, None
    candidates: list[dict[str, Any]] = [data]
    for nested_key in ("info", "message", "metadata"):
        nested = data.get(nested_key)
        if isinstance(nested, dict):
            candidates.append(nested)
            deep = nested.get("info")
            if isinstance(deep, dict):
                candidates.append(deep)

    provider: str | None = None
    model: str | None = None
    for obj in candidates:
        if provider is None:
            for pk in ("providerID", "provider_id", "provider"):
                val = obj.get(pk)
                if isinstance(val, str) and val.strip():
                    provider = val.strip()
                    break
        if model is None:
            for mk in ("modelID", "model_id"):
                val = obj.get(mk)
                if isinstance(val, str) and val.strip():
                    model = val.strip()
                    break
            if model is None:
                mval = obj.get("model")
                if isinstance(mval, str) and mval.strip():
                    model = mval.strip()
                elif isinstance(mval, dict):
                    mp = mval.get("providerID") or mval.get("provider")
                    mi = mval.get("modelID") or mval.get("id")
                    if provider is None and isinstance(mp, str) and mp.strip():
                        provider = mp.strip()
                    if isinstance(mi, str) and mi.strip():
                        model = mi.strip()
    return provider, model


def _is_expected_ollama_qwen_model(provider: str | None, model: str | None) -> bool:
    if not provider or not model:
        return False
    prov_norm = provider.strip().lower()
    if prov_norm != "ollama":
        return False
    model_norm = model.strip().lower()
    expected = {
        DEFAULT_TARGET_MODEL.lower(),
        DEFAULT_FALLBACK_MODEL.lower(),
        f"ollama/{DEFAULT_TARGET_MODEL.lower()}",
        f"ollama/{DEFAULT_FALLBACK_MODEL.lower()}",
    }
    if model_norm in expected:
        return True
    return any(model_norm.startswith(f"{exp}:") for exp in expected)


class OpenCodeBrainClient:
    """Cliente real para a HTTP REST API oficial do OpenCode (`GET /global/health`, `/session`, `/message`)."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        password: str | None = None,
        username: str | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        raw_url = base_url if base_url is not None else (os.environ.get("OPENCODE_SERVER_URL") or DEFAULT_OPENCODE_URL)
        allow_remote = os.environ.get("OPENCODE_ALLOW_REMOTE", "").strip() == "1"
        self.base_url = validate_service_url(raw_url, service_name="OpenCode", allow_non_loopback=allow_remote)
        self._password = (password if password is not None else os.environ.get("OPENCODE_SERVER_PASSWORD", "")).strip()
        self._username = (username if username is not None else os.environ.get("OPENCODE_SERVER_USERNAME", "opencode")).strip() or "opencode"
        self.timeout_seconds = float(timeout_seconds)

    def _auth_headers(self) -> dict[str, str]:
        if not self._password:
            return {}
        scheme = os.environ.get("OPENCODE_SERVER_AUTH_SCHEME", "basic").strip().lower()
        if scheme == "bearer":
            return {"Authorization": f"Bearer {self._password}"}
        encoded = base64.b64encode(f"{self._username}:{self._password}".encode("utf-8")).decode("ascii")
        return {"Authorization": f"Basic {encoded}"}

    def check_health(self, *, timeout_seconds: float = 3.0) -> dict[str, Any]:
        try:
            _status, data = _http_json(
                f"{self.base_url}/global/health",
                method="GET",
                headers=self._auth_headers(),
                timeout_seconds=timeout_seconds,
            )
            healthy = bool(isinstance(data, dict) and data.get("healthy") is True)
            version = str(data.get("version", "")) if isinstance(data, dict) and data.get("version") else None
            return {
                "url": self.base_url,
                "reachable": True,
                "healthy": healthy,
                "version": version,
                "auth_configured": bool(self._password),
                "error_code": None if healthy else "opencode_unhealthy",
                "detail": "OpenCode server saudavel." if healthy else "OpenCode respondeu, mas healthy != true.",
            }
        except OpenCodeBrainError as exc:
            return {
                "url": self.base_url,
                "reachable": False,
                "healthy": False,
                "version": None,
                "auth_configured": bool(self._password),
                "error_code": "opencode_offline" if exc.error_code == "service_offline" else exc.error_code,
                "detail": str(exc),
            }

    def create_session(self, title: str = "Conversa Fundador — EDA") -> str:
        _status, data = _http_json(
            f"{self.base_url}/session",
            method="POST",
            payload={"title": title[:120]},
            headers=self._auth_headers(),
            timeout_seconds=min(self.timeout_seconds, 10.0),
        )
        sid = data.get("id") if isinstance(data, dict) else None
        if not isinstance(sid, str) or not sid.strip():
            raise OpenCodeBrainError(
                "invalid_response",
                "OpenCode nao retornou identificador de sessao valido.",
                status_code=502,
            )
        return sid.strip()

    def send_message(
        self,
        *,
        message: str,
        mode: str = "conversation",
        session_id: str | None = None,
    ) -> dict[str, Any]:
        if mode not in ALLOWED_MODES:
            raise OpenCodeBrainError(
                "invalid_mode",
                f"Modo invalido: '{mode}'. Use conversation, planning ou execution_proposal.",
                status_code=400,
            )
        text = (message or "").strip()
        if not text:
            raise OpenCodeBrainError("empty_message", "Mensagem nao pode estar vazia.", status_code=400)
        if len(text) > _MAX_MESSAGE_CHARS:
            raise OpenCodeBrainError(
                "message_too_long",
                f"Mensagem excede limite de {_MAX_MESSAGE_CHARS} caracteres.",
                status_code=400,
            )

        try:
            active_session = session_id.strip() if isinstance(session_id, str) and session_id.strip() else self.create_session()
            safe_sid = quote(active_session, safe="")
            composed = _MODE_PREFIXES[mode] + text
            payload: dict[str, Any] = {
                "parts": [{"type": "text", "text": composed}],
            }
            _status, data = _http_json(
                f"{self.base_url}/session/{safe_sid}/message",
                method="POST",
                payload=payload,
                headers=self._auth_headers(),
                timeout_seconds=self.timeout_seconds,
            )
            reply_text = redact_text(_extract_opencode_reply(data))
            provider_reported, model_reported = _extract_opencode_model_metadata(data)
            model_verified = _is_expected_ollama_qwen_model(provider_reported, model_reported)
            if model_verified:
                verification_status = "verified_end_to_end_qwen"
                verification_detail = (
                    f"OpenCode respondeu confirmando provedor '{provider_reported}' e modelo '{model_reported}'."
                )
            elif provider_reported or model_reported:
                verification_status = "opencode_responded_model_unverified"
                verification_detail = (
                    f"OpenCode respondeu, mas reportou provedor='{provider_reported or 'ausente'}' / "
                    f"modelo='{model_reported or 'ausente'}' (nao confirma Ollama + Qwen esperado)."
                )
            else:
                verification_status = "opencode_responded_model_unverified"
                verification_detail = (
                    "OpenCode respondeu, mas a API nao confirmou o provedor nem o modelo efetivamente utilizado."
                )
            return {
                "ok": True,
                "source": "opencode_live",
                "session_id": active_session,
                "mode": mode,
                "reply": reply_text,
                "opencode_reply_verified": True,
                "provider_reported": provider_reported,
                "model_reported": model_reported,
                "model_verified": model_verified,
                "verification_status": verification_status,
                "verification_detail": verification_detail,
                "executed_actions": False,
            }
        except OpenCodeBrainError as exc:
            if exc.error_code == "service_offline":
                raise OpenCodeBrainError(
                    "opencode_offline",
                    "Servidor OpenCode indisponivel no momento. Inicie 'opencode serve' com Ollama local.",
                    status_code=503,
                ) from exc
            raise


def build_brain_status(
    *,
    opencode_client: OpenCodeBrainClient | None = None,
    ollama_client: OllamaClient | None = None,
) -> dict[str, Any]:
    oc = opencode_client or OpenCodeBrainClient()
    ol = ollama_client or OllamaClient()
    oc_health = oc.check_health()
    ol_status = ol.check_availability()
    has_model = bool(ol_status["model_available"] or ol_status["fallback_model_available"])

    if oc_health["healthy"] and ol_status["reachable"] and has_model:
        # Servicos acessiveis separadamente NAO comprovam que o OpenCode usou Ollama/Qwen.
        connection_state = "services_available_unverified"
        verification_detail = (
            "OpenCode e Ollama estao acessiveis separadamente e o modelo foi encontrado no Ollama, "
            "mas a comunicacao ponta a ponta OpenCode -> Ollama -> Qwen ainda nao foi verificada "
            "por resposta real com metadados confiaveis."
        )
    elif oc_health["healthy"] and not has_model:
        connection_state = "opencode_only_model_missing"
        verification_detail = (
            "OpenCode esta saudavel, mas o modelo Qwen esperado nao esta disponivel no Ollama."
        )
    elif ol_status["reachable"] and not oc_health["healthy"]:
        connection_state = "ollama_only_opencode_offline"
        verification_detail = (
            "Ollama esta acessivel, mas o OpenCode server nao respondeu ao healthcheck."
        )
    else:
        connection_state = "configured_offline"
        verification_detail = (
            "OpenCode e Ollama estao offline ou nao instalados neste ambiente."
        )

    return {
        "orchestrator": "opencode",
        "config_file": "opencode.json",
        "modelfile": "brain/ollama/Modelfile.qwen3-1.7b-32k",
        "connection_state": connection_state,
        "real_connection": False,
        "end_to_end_verified": False,
        "model_verified": False,
        "verification_detail": verification_detail,
        "paid_external_provider_required": False,
        "simulated_replies_enabled": False,
        "opencode": oc_health,
        "ollama": ol_status,
        "modes": [
            {"id": "conversation", "label": "Conversa", "executes_actions": False},
            {"id": "planning", "label": "Planejamento", "executes_actions": False},
            {"id": "execution_proposal", "label": "Proposta de execução", "executes_actions": False},
        ],
    }
