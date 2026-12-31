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
import ctypes
import ipaddress
import json
import os
import platform
import shutil
import ssl
import sys
import time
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
    try:
        _ = parsed.port
    except ValueError as exc:
        raise OpenCodeBrainError(
            "invalid_config",
            f"Porta invalida na URL de {service_name}.",
            status_code=400,
        ) from exc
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
        reason = getattr(exc, "reason", None)
        if isinstance(exc, ssl.SSLError) or isinstance(reason, ssl.SSLError):
            raise OpenCodeBrainError(
                "tls_error",
                f"Erro TLS/certificado ao conectar: {redact_text(str(exc))}",
                status_code=502,
            ) from exc
        if isinstance(exc, URLError) and isinstance(reason, TimeoutError):
            raise OpenCodeBrainError("timeout", "Tempo esgotado ao aguardar resposta.", status_code=504) from exc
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
                    f"Modelo '{self.target_model}' encontrado no Ollama (num_ctx real em execucao ainda nao comprovado)."
                    if target_ok
                    else (
                        f"Modelo base '{self.fallback_model}' instalado, mas '{self.target_model}' nao esta disponivel. "
                        "ATENCAO: opencode.json seleciona 'ollama/qwen3-1.7b-32k' globalmente; instalar apenas o modelo base "
                        "nao garante que o OpenCode o selecione nem comprova num_ctx=32768."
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


_TOOL_PART_TYPES: frozenset[str] = frozenset(
    {"tool", "tool_use", "tool_call", "tool-invocation", "tool-result", "tool_result"}
)


def _extract_opencode_error(data: Any) -> str | None:
    """Extrai mensagem sanitizada quando OpenCode retorna erro estruturado em JSON."""
    if not isinstance(data, dict):
        return None
    for candidate in (data.get("error"), (data.get("info") or {}).get("error") if isinstance(data.get("info"), dict) else None):
        if isinstance(candidate, str) and candidate.strip():
            return redact_text(candidate.strip())[:240]
        if isinstance(candidate, dict):
            name = str(candidate.get("name") or candidate.get("code") or "").strip()
            msg = str(candidate.get("message") or "").strip()
            if not msg and isinstance(candidate.get("data"), dict):
                msg = str(candidate["data"].get("message") or "").strip()
            combined = f"{name}: {msg}".strip(": ") if (name or msg) else ""
            if combined:
                return redact_text(combined)[:240]
    return None


def _detect_opencode_tool_calls(data: Any) -> list[str]:
    """Identifica honestamente partes de execucao de ferramentas na resposta do OpenCode."""
    found: list[str] = []
    if not isinstance(data, dict):
        return found
    containers: list[dict[str, Any]] = [data]
    msg = data.get("message")
    if isinstance(msg, dict):
        containers.append(msg)
    for obj in containers:
        parts = obj.get("parts")
        if isinstance(parts, list):
            for p in parts:
                if not isinstance(p, dict):
                    continue
                ptype = str(p.get("type") or "").strip().lower()
                if ptype in _TOOL_PART_TYPES:
                    tname = str(p.get("tool") or p.get("name") or ptype).strip()
                    found.append(redact_text(tname)[:48])
        tool_calls = obj.get("tool_calls")
        if isinstance(tool_calls, list):
            for tc in tool_calls:
                if isinstance(tc, dict):
                    fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                    tname = str(tc.get("name") or fn.get("name") or "tool_call").strip()
                    found.append(redact_text(tname)[:48])
    return found[:12]


def _extract_opencode_reply(data: Any) -> str:
    err_detail = _extract_opencode_error(data)
    if err_detail:
        raise OpenCodeBrainError(
            "opencode_provider_error",
            f"OpenCode retornou erro interno/provedor: {err_detail}",
            status_code=502,
        )
    if isinstance(data, dict):
        parts = data.get("parts")
        if isinstance(parts, list):
            texts = [
                p["text"].strip()
                for p in parts
                if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str) and p["text"].strip()
            ]
            if texts:
                return "\n".join(texts)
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


def _classify_ollama_qwen_model(
    provider: str | None,
    model: str | None,
    *,
    target_model: str = DEFAULT_TARGET_MODEL,
    fallback_model: str = DEFAULT_FALLBACK_MODEL,
) -> tuple[bool, str]:
    """Classifica metadados reportados pelo OpenCode sem jamais presumir o modelo.

    Retorna `(model_verified, model_check_outcome)`:
    - `"confirmed_qwen"`: provedor `ollama` + modelo esperado confirmados.
    - `"different_model"`: metadados presentes, mas divergentes do esperado.
    - `"insufficient_metadata"`: API nao informou provedor e/ou modelo suficientes.
    """
    if not provider or not model:
        return False, "insufficient_metadata"
    prov_norm = provider.strip().lower()
    if prov_norm != "ollama":
        return False, "different_model"
    model_norm = model.strip().lower()
    expected = {
        target_model.strip().lower(),
        fallback_model.strip().lower(),
        f"ollama/{target_model.strip().lower()}",
        f"ollama/{fallback_model.strip().lower()}",
    }
    if model_norm in expected or any(model_norm.startswith(f"{exp}:") for exp in expected):
        return True, "confirmed_qwen"
    return False, "different_model"


def _detect_total_ram_mb() -> int | None:
    """Detecta RAM total de forma somente leitura e sem subprocesso (Linux, macOS e Windows)."""
    try:
        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("MemTotal:"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit():
                        return int(parts[1]) // 1024
        if platform.system() == "Windows" and hasattr(ctypes, "windll"):
            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                return int(stat.ullTotalPhys // (1024 * 1024))
        if hasattr(os, "sysconf"):
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            if isinstance(pages, int) and isinstance(page_size, int) and pages > 0 and page_size > 0:
                return (pages * page_size) // (1024 * 1024)
    except (OSError, ValueError, AttributeError):
        return None
    return None


def classify_hardware_profile(ram_total_mb: int | None, disk_free_mb: int | None) -> dict[str, Any]:
    """Classifica capacidade real sem presumir 8 GB de RAM nem declarar contexto 32K comprovado."""
    disk_ok = disk_free_mb is None or disk_free_mb >= 4096
    if ram_total_mb is None:
        return {
            "profile_id": "unknown",
            "label": "Capacidade não detectada",
            "profile_status": "NÃO PRONTO",
            "safe_for_32k": False,
            "safe_for_8k_experimental": False,
            "live_chat_authorized": False,
            "official_opencode_model_match": False,
            "experimental_profile_ready": False,
            "declared_context_proves_ollama_runtime": False,
            "recommended_model_variant": None,
            "guidance": (
                "Nao foi possivel detectar a RAM total automaticamente. Confira nas configuracoes do sistema antes "
                "de prosseguir (recomendado >= 8192 MB para preparar qwen3-1.7b-32k). "
                "opencode.json seleciona globalmente 'ollama/qwen3-1.7b-32k'."
            ),
        }
    if ram_total_mb < 3500:
        return {
            "profile_id": "insufficient_for_local_llm",
            "label": "Memória insuficiente para Qwen local",
            "profile_status": "NÃO PRONTO",
            "safe_for_32k": False,
            "safe_for_8k_experimental": False,
            "live_chat_authorized": False,
            "official_opencode_model_match": False,
            "experimental_profile_ready": False,
            "declared_context_proves_ollama_runtime": False,
            "recommended_model_variant": None,
            "guidance": (
                f"RAM detectada ({ram_total_mb} MB) abaixo do minimo seguro (~3500 MB). "
                "NAO prossiga com Qwen3-1.7B localmente nesta maquina (risco de travamento). "
                "Use um computador com >= 8192 MB de RAM para o perfil 32K oficial."
            ),
        }
    if not disk_ok:
        return {
            "profile_id": "insufficient_disk",
            "label": "Espaço em disco insuficiente",
            "profile_status": "NÃO PRONTO",
            "safe_for_32k": False,
            "safe_for_8k_experimental": False,
            "live_chat_authorized": False,
            "official_opencode_model_match": False,
            "experimental_profile_ready": False,
            "declared_context_proves_ollama_runtime": False,
            "recommended_model_variant": None,
            "guidance": (
                f"Disco livre ({disk_free_mb} MB) abaixo dos 4096 MB recomendados. "
                "Libere espaco antes de baixar o modelo Qwen3-1.7B (~1.4 GB + cache)."
            ),
        }
    if ram_total_mb < 8192:
        return {
            "profile_id": "experimental_8k_only",
            "label": "Perfil experimental 8K (abaixo de 8 GB RAM — NÃO PRONTO)",
            "profile_status": "NÃO PRONTO",
            "safe_for_32k": False,
            "safe_for_8k_experimental": False,
            "live_chat_authorized": False,
            "official_opencode_model_match": False,
            "experimental_profile_ready": False,
            "declared_context_proves_ollama_runtime": False,
            "recommended_model_variant": "qwen3:1.7b",
            "guidance": (
                f"RAM detectada ({ram_total_mb} MB) abaixo dos 8192 MB recomendados para preparar 'qwen3-1.7b-32k'. "
                "Perfil experimental 8K esta NAO PRONTO: NAO prossiga neste perfil usando o opencode.json oficial, "
                "pois ele seleciona globalmente 'ollama/qwen3-1.7b-32k'. Instalar apenas 'qwen3:1.7b' nao altera "
                "a selecao do OpenCode, nao ha perfil 8K separado autorizado/comprovado e o limite declarado no provider "
                "nao comprova o num_ctx real do Ollama."
            ),
        }
    return {
        "profile_id": "recommended_32k_ready",
        "label": "Perfil recomendado para preparar Qwen3-1.7B (32K)",
        "profile_status": "RECOMENDADO PARA PREPARAÇÃO (NÃO COMPROVADO)",
        "safe_for_32k": True,
        "safe_for_8k_experimental": False,
        "live_chat_authorized": False,
        "official_opencode_model_match": True,
        "experimental_profile_ready": False,
        "declared_context_proves_ollama_runtime": False,
        "recommended_model_variant": "qwen3-1.7b-32k",
        "guidance": (
            f"RAM ({ram_total_mb} MB) e disco livre ({disk_free_mb} MB) atendem os requisitos recomendados "
            "para preparar 'qwen3-1.7b-32k' (perfil compativel com opencode.json). "
            "O contexto real (num_ctx=32768) do Ollama e a conexao OpenCode -> Ollama NAO estao comprovados "
            "apenas pela declaracao do provider."
        ),
    }


def inspect_system_prerequisites(base_dir: str | Path | None = None) -> dict[str, Any]:
    """Verifica pre-requisitos do ambiente sem instalar, baixar ou alterar nada."""
    root = Path(base_dir).resolve() if base_dir else _REPO_ROOT
    ram_total_mb = _detect_total_ram_mb()
    disk_free_mb: int | None = None
    try:
        usage = shutil.disk_usage(root)
        disk_free_mb = int(usage.free // (1024 * 1024))
    except OSError:
        disk_free_mb = None

    ollama_bin = shutil.which("ollama")
    opencode_bin = shutil.which("opencode")
    warnings: list[str] = []
    if ram_total_mb is not None and ram_total_mb < 8192:
        warnings.append(
            f"RAM detectada ({ram_total_mb} MB) abaixo dos 8192 MB recomendados para preparar 'qwen3-1.7b-32k'. "
            "Perfil experimental 8K esta NAO PRONTO enquanto opencode.json selecionar 'ollama/qwen3-1.7b-32k'."
        )
    if disk_free_mb is not None and disk_free_mb < 4096:
        warnings.append(
            f"Espaco livre em disco ({disk_free_mb} MB) abaixo dos 4096 MB recomendados."
        )
    if not ollama_bin:
        warnings.append("Binario 'ollama' nao encontrado no PATH deste ambiente.")
    if not opencode_bin:
        warnings.append("Binario 'opencode' nao encontrado no PATH deste ambiente.")

    return {
        "os": platform.system(),
        "os_release": platform.release(),
        "arch": platform.machine(),
        "python_version": platform.python_version(),
        "ram_total_mb": ram_total_mb,
        "ram_recommended_mb": 8192,
        "ram_meets_32k_recommendation": (ram_total_mb >= 8192) if ram_total_mb is not None else None,
        "disk_free_mb": disk_free_mb,
        "disk_recommended_mb": 4096,
        "hardware_profile": classify_hardware_profile(ram_total_mb, disk_free_mb),
        "ollama_binary_found": bool(ollama_bin),
        "opencode_binary_found": bool(opencode_bin),
        "opencode_config_exists": (root / "opencode.json").is_file(),
        "modelfile_exists": (root / "brain" / "ollama" / "Modelfile.qwen3-1.7b-32k").is_file(),
        "warnings": warnings,
    }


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

        explicit_session: str | None = None
        if isinstance(session_id, str) and session_id.strip():
            candidate_sid = session_id.strip()
            if len(candidate_sid) > 128 or any(ord(ch) < 32 or ord(ch) == 127 for ch in candidate_sid):
                raise OpenCodeBrainError(
                    "invalid_session_id",
                    "Identificador de sessao invalido.",
                    status_code=400,
                )
            explicit_session = candidate_sid

        started = time.monotonic()
        try:
            active_session = explicit_session if explicit_session is not None else self.create_session()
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
            latency_ms = round((time.monotonic() - started) * 1000.0, 1)
            tool_call_names = _detect_opencode_tool_calls(data)
            tool_calls_detected = bool(tool_call_names)
            reply_text = redact_text(_extract_opencode_reply(data))
            raw_provider, raw_model = _extract_opencode_model_metadata(data)
            provider_reported = redact_text(raw_provider)[:80] if raw_provider else None
            model_reported = redact_text(raw_model)[:120] if raw_model else None
            expected_target = os.environ.get("OLLAMA_MODEL") or DEFAULT_TARGET_MODEL
            model_verified, model_check_outcome = _classify_ollama_qwen_model(
                provider_reported,
                model_reported,
                target_model=expected_target,
                fallback_model=DEFAULT_FALLBACK_MODEL,
            )
            if model_verified:
                verification_status = "verified_end_to_end_qwen"
                verification_detail = (
                    f"Conversa real concluida: OpenCode confirmou provedor '{provider_reported}' "
                    f"e modelo '{model_reported}'."
                )
            elif model_check_outcome == "different_model":
                verification_status = "opencode_responded_model_unverified"
                verification_detail = (
                    f"OpenCode respondeu, mas reportou provedor='{provider_reported or 'ausente'}' / "
                    f"modelo='{model_reported or 'ausente'}' (divergente de Ollama + Qwen esperado)."
                )
            else:
                verification_status = "opencode_responded_model_unverified"
                verification_detail = (
                    "OpenCode respondeu, mas os metadados retornados sao insuficientes para confirmar "
                    "o provedor Ollama e o modelo Qwen esperado."
                )
            if tool_calls_detected:
                verification_detail += (
                    f" ATENCAO: resposta incluiu chamada(s) de ferramenta ({', '.join(tool_call_names)})."
                )
            return {
                "ok": True,
                "source": "opencode_live",
                "session_id": active_session,
                "mode": mode,
                "reply": reply_text,
                "latency_ms": latency_ms,
                "opencode_reply_verified": True,
                "provider_reported": provider_reported,
                "model_reported": model_reported,
                "model_verified": model_verified,
                "model_check_outcome": model_check_outcome,
                "verification_status": verification_status,
                "verification_detail": verification_detail,
                "tool_calls_detected": tool_calls_detected,
                "tool_call_names": tool_call_names,
                "executed_actions": tool_calls_detected,
            }
        except OpenCodeBrainError as exc:
            if exc.error_code == "service_offline":
                raise OpenCodeBrainError(
                    "opencode_offline",
                    "Servidor OpenCode indisponivel no momento. Inicie 'opencode serve' com Ollama local.",
                    status_code=503,
                ) from exc
            if explicit_session is not None and exc.error_code == "http_error" and "HTTP 404" in str(exc):
                raise OpenCodeBrainError(
                    "session_not_found",
                    "Sessao OpenCode anterior nao foi encontrada ou expirou. Inicie uma nova sessao.",
                    status_code=404,
                ) from exc
            raise


_COMM_FAILURE_CODES: frozenset[str] = frozenset(
    {
        "unauthorized",
        "redirect_blocked",
        "insecure_remote_scheme",
        "invalid_config",
        "invalid_response",
        "response_too_large",
        "timeout",
        "tls_error",
    }
)

READINESS_READY = "PRONTO"
READINESS_MISSING = "AUSENTE"
READINESS_UNAVAILABLE = "INDISPONÍVEL"
READINESS_INVALID = "CONFIGURAÇÃO INVÁLIDA"
READINESS_UNPROVEN = "NÃO COMPROVADO"

ALLOWED_READINESS_STATES: frozenset[str] = frozenset(
    {
        READINESS_READY,
        READINESS_MISSING,
        READINESS_UNAVAILABLE,
        READINESS_INVALID,
        READINESS_UNPROVEN,
    }
)


def inspect_opencode_config(base_dir: str | Path | None = None) -> dict[str, Any]:
    """Valida opencode.json e Modelfile em modo somente leitura (sem alterar arquivos)."""
    root = Path(base_dir).resolve() if base_dir else _REPO_ROOT
    config_path = root / "opencode.json"
    modelfile_path = root / "brain" / "ollama" / "Modelfile.qwen3-1.7b-32k"
    issues: list[str] = []
    if not config_path.is_file():
        return {
            "exists": False,
            "valid": False,
            "status": READINESS_MISSING,
            "model": None,
            "provider_ollama_present": False,
            "ollama_base_url": None,
            "context_limit": None,
            "modelfile_exists": modelfile_path.is_file(),
            "modelfile_num_ctx": None,
            "issues": ["Arquivo opencode.json nao encontrado na raiz do repositorio."],
        }
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "exists": True,
            "valid": False,
            "status": READINESS_INVALID,
            "model": None,
            "provider_ollama_present": False,
            "ollama_base_url": None,
            "context_limit": None,
            "modelfile_exists": modelfile_path.is_file(),
            "modelfile_num_ctx": None,
            "issues": [f"opencode.json invalido: {redact_text(str(exc))[:160]}"],
        }
    if not isinstance(raw, dict):
        issues.append("Raiz de opencode.json deve ser um objeto JSON.")
        raw = {}
    model = raw.get("model") if isinstance(raw.get("model"), str) else None
    if not model or not model.startswith("ollama/"):
        issues.append("Campo 'model' em opencode.json deve apontar para o provedor 'ollama/...'")
    provider_map = raw.get("provider") if isinstance(raw.get("provider"), dict) else {}
    ollama_cfg = provider_map.get("ollama") if isinstance(provider_map.get("ollama"), dict) else None
    provider_ollama_present = ollama_cfg is not None
    ollama_base_url: str | None = None
    context_limit: int | None = None
    if ollama_cfg is None:
        issues.append("Provedor 'ollama' ausente em opencode.json.")
    else:
        opts = ollama_cfg.get("options") if isinstance(ollama_cfg.get("options"), dict) else {}
        base_url = opts.get("baseURL") if isinstance(opts.get("baseURL"), str) else None
        ollama_base_url = base_url
        if not base_url:
            issues.append("provider.ollama.options.baseURL ausente em opencode.json.")
        else:
            try:
                validate_service_url(base_url, service_name="Ollama(opencode.json)", allow_non_loopback=False)
            except OpenCodeBrainError as exc:
                issues.append(f"baseURL em opencode.json invalido: {exc}")
        models_map = ollama_cfg.get("models") if isinstance(ollama_cfg.get("models"), dict) else {}
        target_key = model.split("/", 1)[1] if model and "/" in model else DEFAULT_TARGET_MODEL
        target_cfg = models_map.get(target_key) if isinstance(models_map.get(target_key), dict) else None
        if target_cfg is None:
            issues.append(f"Modelo alvo '{target_key}' nao declarado em provider.ollama.models.")
        else:
            limit_cfg = target_cfg.get("limit") if isinstance(target_cfg.get("limit"), dict) else {}
            if isinstance(limit_cfg.get("context"), int) and not isinstance(limit_cfg.get("context"), bool):
                context_limit = int(limit_cfg["context"])

    modelfile_num_ctx: int | None = None
    if not modelfile_path.is_file():
        issues.append("Modelfile brain/ollama/Modelfile.qwen3-1.7b-32k ausente.")
    else:
        try:
            for line in modelfile_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                stripped = line.strip()
                if stripped.upper().startswith("PARAMETER NUM_CTX "):
                    parts = stripped.split()
                    if len(parts) >= 3 and parts[2].isdigit():
                        modelfile_num_ctx = int(parts[2])
                        break
        except OSError:
            issues.append("Nao foi possivel ler Modelfile.qwen3-1.7b-32k.")

    return {
        "exists": True,
        "valid": not issues,
        "status": READINESS_READY if not issues else READINESS_INVALID,
        "model": model,
        "provider_ollama_present": provider_ollama_present,
        "ollama_base_url": ollama_base_url,
        "context_limit": context_limit,
        "modelfile_exists": modelfile_path.is_file(),
        "modelfile_num_ctx": modelfile_num_ctx,
        "issues": issues,
    }


def inspect_gateway_readiness(base_dir: str | Path | None = None) -> dict[str, Any]:
    """Verifica integridade local de gateway_bridge sem abrir rede nem ler segredos."""
    root = Path(base_dir).resolve() if base_dir else _REPO_ROOT
    expected_files = (
        "gateway_bridge/protocol.py",
        "gateway_bridge/server.py",
        "gateway_bridge/opencode_client.py",
        "gateway_bridge/sqlite_store.py",
        "gateway_bridge/cli.py",
    )
    missing = [rel for rel in expected_files if not (root / rel).is_file()]
    return {
        "files_present": not missing,
        "missing_files": missing,
        "auto_coupled_to_brain_chat": False,
        "live_gateway_verified": False,
        "status": READINESS_INVALID if missing else READINESS_UNPROVEN,
        "detail": (
            f"Arquivos ausentes em gateway_bridge/: {', '.join(missing)}"
            if missing
            else "Arquivos do Gateway presentes e desacoplados do chat do cerebro; disponibilidade HTTPS real nao comprovada nesta verificacao."
        ),
    }


def build_component_readiness(
    *,
    prerequisites: dict[str, Any],
    status: dict[str, Any],
    opencode_config: dict[str, Any],
    gateway_readiness: dict[str, Any],
    end_to_end_verified: bool,
    model_verified: bool,
    probe: dict[str, Any],
    memory_overview: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Classifica os 10 requisitos do runtime estritamente nos 5 estados oficiais."""
    oc = status.get("opencode", {})
    ol = status.get("ollama", {})
    oc_err = str(oc.get("error_code") or "")
    ol_err = str(ol.get("error_code") or "")
    has_qwen = bool(status.get("qwen_confirmed_in_ollama"))
    py_ver = str(prerequisites.get("python_version") or "")
    py_ok = False
    try:
        major_minor = tuple(int(p) for p in py_ver.split(".")[:2])
        py_ok = major_minor >= (3, 11)
    except (ValueError, IndexError):
        py_ok = False

    if not ol.get("reachable"):
        if ol_err in _COMM_FAILURE_CODES:
            ol_state = READINESS_INVALID
        elif not prerequisites.get("ollama_binary_found"):
            ol_state = READINESS_MISSING
        else:
            ol_state = READINESS_UNAVAILABLE
    else:
        ol_state = READINESS_READY

    cfg_model = str(opencode_config.get("model") or "").strip().lower()
    ol_target_ok = bool(ol.get("model_available"))
    ol_fallback_ok = bool(ol.get("fallback_model_available"))
    ol_target_name = str(ol.get("target_model") or DEFAULT_TARGET_MODEL).strip()
    ol_fallback_name = str(ol.get("fallback_model") or DEFAULT_FALLBACK_MODEL).strip()
    cfg_expects_target = bool(cfg_model) and cfg_model == f"ollama/{ol_target_name}".lower()
    cfg_expects_base = bool(cfg_model) and cfg_model == f"ollama/{ol_fallback_name}".lower()
    base_only_mismatch = bool(
        ol.get("reachable")
        and not ol_target_ok
        and ol_fallback_ok
        and cfg_expects_target
    )

    if ol_err in _COMM_FAILURE_CODES:
        qwen_state = READINESS_INVALID
        qwen_detail = str(ol.get("detail") or "")
    elif not ol.get("reachable"):
        qwen_state = READINESS_UNAVAILABLE
        qwen_detail = str(ol.get("detail") or "")
    elif base_only_mismatch:
        qwen_state = READINESS_INVALID
        qwen_detail = (
            f"Modelo base '{ol_fallback_name}' instalado, mas opencode.json seleciona globalmente "
            f"'{opencode_config.get('model')}'. Instalar apenas o modelo base nao garante selecao pelo OpenCode "
            "nem comprova num_ctx=32768."
        )
    elif ol_target_ok or (cfg_expects_base and ol_fallback_ok) or (has_qwen and not cfg_expects_target):
        qwen_state = READINESS_READY
        qwen_detail = str(ol.get("detail") or "")
    else:
        qwen_state = READINESS_MISSING
        qwen_detail = str(ol.get("detail") or "")

    probe_err = str(probe.get("error_code") or "")
    if end_to_end_verified and model_verified and not probe.get("tool_calls_detected"):
        link_state = READINESS_READY
        link_detail = "Conversa real verificada ponta a ponta confirmando provedor Ollama e modelo Qwen esperado sem ferramentas acionadas."
    elif probe_err == "hardware_not_ready":
        link_state = READINESS_UNPROVEN
        link_detail = (
            "Comunicacao real bloqueada antes de iniciar sessao ou enviar mensagem (hardware_not_ready): "
            "hardware abaixo do minimo ou perfil experimental nao pronto."
        )
    elif probe_err == "live_chat_not_authorized":
        link_state = READINESS_UNPROVEN
        link_detail = (
            "Comunicacao real bloqueada antes de iniciar sessao ou enviar mensagem (live_chat_not_authorized): "
            "autorizacao explicita para live-chat nao concedida."
        )
    elif probe_err in _COMM_FAILURE_CODES or (probe.get("attempted") and probe.get("model_check_outcome") == "different_model"):
        link_state = READINESS_INVALID
        link_detail = str(probe.get("detail") or "Falha de comunicacao ou modelo divergente na conversa real.")
    elif probe.get("attempted") and probe.get("tool_calls_detected"):
        link_state = READINESS_INVALID
        link_detail = "Conversa respondeu, mas acionou ferramenta(s); revise opencode.json antes de aprovar."
    else:
        link_state = READINESS_UNPROVEN
        link_detail = "Conversa real OpenCode -> Ollama -> Qwen ainda nao foi comprovada ponta a ponta."

    if oc_err in _COMM_FAILURE_CODES or ol_err in _COMM_FAILURE_CODES:
        endpoints_state = READINESS_INVALID
    elif oc.get("healthy") and ol.get("reachable"):
        endpoints_state = READINESS_READY
    else:
        endpoints_state = READINESS_UNAVAILABLE

    ram_mb = prerequisites.get("ram_total_mb")
    disk_mb = prerequisites.get("disk_free_mb")
    ram_rec = int(prerequisites.get("ram_recommended_mb") or 8192)
    disk_rec = int(prerequisites.get("disk_recommended_mb") or 4096)
    if (disk_mb is not None and disk_mb < disk_rec) or (ram_mb is not None and ram_mb < 3500):
        hw_state = READINESS_INVALID
        hw_detail = f"Recursos abaixo do minimo (RAM={ram_mb} MB, disco livre={disk_mb} MB)."
    elif ram_mb is None or disk_mb is None:
        hw_state = READINESS_UNPROVEN
        hw_detail = f"Leitura incompleta de hardware (RAM={ram_mb} MB, disco livre={disk_mb} MB)."
    elif ram_mb >= ram_rec and disk_mb >= disk_rec:
        hw_state = READINESS_READY
        hw_detail = (
            f"RAM {ram_mb} MB (>= {ram_rec} MB) e disco livre {disk_mb} MB (>= {disk_rec} MB) atendem "
            "o perfil recomendado para preparar 32K (num_ctx real do Ollama ainda nao comprovado)."
        )
    else:
        hw_state = READINESS_UNPROVEN
        hw_detail = (
            f"RAM {ram_mb} MB abaixo dos {ram_rec} MB recomendados para 32K (disco livre {disk_mb} MB). "
            "Perfil experimental 8K: NAO PRONTO (opencode.json seleciona ollama/qwen3-1.7b-32k e nao ha "
            "perfil 8K separado autorizado/comprovado)."
        )

    mem_mode = "desabilitada por env" if (memory_overview and not memory_overview.get("memory_enabled", True)) else "Markdown local manual (separada do chat)"
    return [
        {
            "id": "python_and_dependencies",
            "component": "Python e dependências",
            "status": READINESS_READY if py_ok else READINESS_INVALID,
            "detail": f"Python {py_ver or 'desconhecido'} (minimo recomendado 3.11+); apenas biblioteca padrao.",
        },
        {
            "id": "opencode_cli",
            "component": "OpenCode CLI",
            "status": READINESS_READY if prerequisites.get("opencode_binary_found") else READINESS_MISSING,
            "detail": "Binario 'opencode' encontrado no PATH." if prerequisites.get("opencode_binary_found") else "Binario 'opencode' nao encontrado no PATH.",
        },
        {
            "id": "ollama_service",
            "component": "Ollama",
            "status": ol_state,
            "detail": str(ol.get("detail") or ""),
        },
        {
            "id": "qwen_model",
            "component": "Modelo Qwen3-1.7B",
            "status": qwen_state,
            "detail": qwen_detail,
        },
        {
            "id": "opencode_to_ollama_link",
            "component": "Comunicação OpenCode → Ollama",
            "status": link_state,
            "detail": link_detail,
        },
        {
            "id": "local_endpoints_and_ports",
            "component": "Endpoints e portas locais",
            "status": endpoints_state,
            "detail": f"OpenCode={oc.get('url')} ({oc.get('error_code') or 'ok'}) | Ollama={ol.get('url')} ({ol.get('error_code') or 'ok'})",
        },
        {
            "id": "provider_configuration",
            "component": "Configuração do provedor",
            "status": str(opencode_config.get("status") or READINESS_UNPROVEN),
            "detail": (
                f"opencode.json valido ({opencode_config.get('model')}; "
                f"limit.context declarado={opencode_config.get('context_limit')}, "
                f"Modelfile num_ctx={opencode_config.get('modelfile_num_ctx')} — nao comprova num_ctx real no Ollama)."
                if opencode_config.get("valid")
                else "; ".join(opencode_config.get("issues") or ["Configuracao nao validada."])
            ),
        },
        {
            "id": "memory_and_gateway",
            "component": "Memória e integração com o Gateway",
            "status": str(gateway_readiness.get("status") or READINESS_UNPROVEN),
            "detail": f"Memoria: {mem_mode}. {gateway_readiness.get('detail')}",
        },
        {
            "id": "timeouts_and_error_handling",
            "component": "Timeouts e tratamento de falhas",
            "status": READINESS_READY,
            "detail": "Healthcheck 3s, sessao 10s, chat 30s (CLI) / 35-40s (servidor); bloqueio de redirecionamento, TLS, timeout e erros estruturados ativos.",
        },
        {
            "id": "hardware_and_context",
            "component": "Requisitos de RAM, disco e contexto",
            "status": hw_state,
            "detail": hw_detail,
        },
    ]


def _safe_opencode_health(opencode_client: OpenCodeBrainClient | None) -> dict[str, Any]:
    if opencode_client is not None:
        return opencode_client.check_health()
    try:
        return OpenCodeBrainClient().check_health()
    except OpenCodeBrainError as exc:
        return {
            "url": redact_text(os.environ.get("OPENCODE_SERVER_URL") or DEFAULT_OPENCODE_URL),
            "reachable": False,
            "healthy": False,
            "version": None,
            "auth_configured": bool(os.environ.get("OPENCODE_SERVER_PASSWORD", "").strip()),
            "error_code": exc.error_code,
            "detail": str(exc),
        }


def _safe_ollama_status(ollama_client: OllamaClient | None) -> dict[str, Any]:
    if ollama_client is not None:
        return ollama_client.check_availability()
    try:
        return OllamaClient().check_availability()
    except OpenCodeBrainError as exc:
        return {
            "url": redact_text(os.environ.get("OLLAMA_BASE_URL") or DEFAULT_OLLAMA_URL),
            "reachable": False,
            "models": [],
            "target_model": (os.environ.get("OLLAMA_MODEL") or DEFAULT_TARGET_MODEL).strip(),
            "fallback_model": DEFAULT_FALLBACK_MODEL,
            "model_available": False,
            "fallback_model_available": False,
            "error_code": exc.error_code,
            "detail": str(exc),
        }


def build_brain_status(
    *,
    opencode_client: OpenCodeBrainClient | None = None,
    ollama_client: OllamaClient | None = None,
) -> dict[str, Any]:
    oc_health = _safe_opencode_health(opencode_client)
    ol_status = _safe_ollama_status(ollama_client)
    has_model = bool(ol_status["model_available"] or ol_status["fallback_model_available"])
    oc_err = str(oc_health.get("error_code") or "")
    ol_err = str(ol_status.get("error_code") or "")

    if oc_health["healthy"] and ol_status["reachable"] and has_model:
        # Servicos acessiveis separadamente NAO comprovam que o OpenCode usou Ollama/Qwen.
        connection_state = "services_available_unverified"
        verification_detail = (
            "OpenCode e Ollama estao acessiveis separadamente e o modelo Qwen foi confirmado no Ollama, "
            "mas a conversa ponta a ponta OpenCode -> Ollama -> Qwen ainda nao foi verificada."
        )
    elif oc_err in _COMM_FAILURE_CODES or (not ol_status["reachable"] and ol_err in _COMM_FAILURE_CODES):
        connection_state = "communication_failed"
        failed_parts: list[str] = []
        if oc_err in _COMM_FAILURE_CODES:
            failed_parts.append(f"OpenCode ({oc_err}): {oc_health.get('detail')}")
        if not ol_status["reachable"] and ol_err in _COMM_FAILURE_CODES:
            failed_parts.append(f"Ollama ({ol_err}): {ol_status.get('detail')}")
        verification_detail = "Falha de comunicacao ou configuracao: " + " | ".join(failed_parts)
    elif oc_health["healthy"] and not has_model:
        connection_state = "opencode_only_model_missing"
        verification_detail = (
            "OpenCode esta disponivel, mas o modelo Qwen3-1.7B esperado nao foi encontrado no Ollama."
        )
    elif ol_status["reachable"] and not oc_health["healthy"]:
        connection_state = "ollama_only_opencode_offline"
        verification_detail = (
            "Ollama esta disponivel, mas o OpenCode server nao respondeu ao healthcheck."
        )
    else:
        connection_state = "configured_offline"
        verification_detail = (
            "Servicos indisponiveis: OpenCode e Ollama estao offline ou nao instalados neste ambiente."
        )

    return {
        "orchestrator": "opencode",
        "config_file": "opencode.json",
        "modelfile": "brain/ollama/Modelfile.qwen3-1.7b-32k",
        "connection_state": connection_state,
        "real_connection": False,
        "end_to_end_verified": False,
        "model_verified": False,
        "qwen_confirmed_in_ollama": has_model,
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


_DEFAULT_PROBE_PROMPT = (
    "Responda em uma frase curta apenas com: OK-EDA-RUNTIME. "
    "Nao execute comandos, nao altere arquivos e nao acione ferramentas."
)


def run_brain_diagnostics(
    *,
    include_live_chat: bool = False,
    probe_prompt: str = _DEFAULT_PROBE_PROMPT,
    opencode_client: OpenCodeBrainClient | None = None,
    ollama_client: OllamaClient | None = None,
    memory_overview: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Executa diagnostico completo e nao destrutivo do runtime OpenCode + Ollama + Qwen3-1.7B."""
    prerequisites = inspect_system_prerequisites()
    opencode_config = inspect_opencode_config()
    gateway_readiness = inspect_gateway_readiness()
    hw_profile = prerequisites.get("hardware_profile") if isinstance(prerequisites.get("hardware_profile"), dict) else {}
    block_reason = str(
        hw_profile.get("guidance")
        or "Hardware abaixo dos 8192 MB recomendados ou perfil experimental nao pronto: NAO prossiga com o opencode.json oficial nesta maquina."
    )

    # Gate fail-closed (REV22.3 + REV22.4): se include_live_chat=True, exigir AMBOS
    # safe_for_32k is True E live_chat_authorized is True (identidade booleana estrita)
    # ANTES de qualquer healthcheck, consulta HTTP, criacao de sessao ou send_message().
    hw_ready = hw_profile.get("safe_for_32k") is True
    live_authorized = hw_profile.get("live_chat_authorized") is True
    if include_live_chat and not (hw_ready and live_authorized):
        gate_code = "hardware_not_ready" if not hw_ready else "live_chat_not_authorized"
        oc_url = (
            getattr(opencode_client, "base_url", None)
            or redact_text(os.environ.get("OPENCODE_SERVER_URL") or DEFAULT_OPENCODE_URL)
        )
        ol_url = (
            getattr(ollama_client, "base_url", None)
            or redact_text(os.environ.get("OLLAMA_BASE_URL") or DEFAULT_OLLAMA_URL)
        )
        if gate_code == "hardware_not_ready":
            gate_reason = block_reason
        else:
            gate_reason = (
                "Autorizacao explicita para live-chat nao concedida (live_chat_authorized != True). "
                "A primeira conversa real com o Qwen (H3) exige autorizacao expressa do fundador."
            )
        blocked_detail = f"Live-chat bloqueado antes de qualquer comunicacao ({gate_code}): {gate_reason}"
        status: dict[str, Any] = {
            "orchestrator": "opencode",
            "config_file": "opencode.json",
            "modelfile": "brain/ollama/Modelfile.qwen3-1.7b-32k",
            "connection_state": gate_code,
            "real_connection": False,
            "end_to_end_verified": False,
            "model_verified": False,
            "qwen_confirmed_in_ollama": False,
            "verification_detail": blocked_detail,
            "paid_external_provider_required": False,
            "simulated_replies_enabled": False,
            "opencode": {
                "url": oc_url,
                "reachable": False,
                "healthy": False,
                "version": None,
                "auth_configured": bool(os.environ.get("OPENCODE_SERVER_PASSWORD", "").strip()),
                "error_code": gate_code,
                "detail": blocked_detail,
            },
            "ollama": {
                "url": ol_url,
                "reachable": False,
                "models": [],
                "target_model": (os.environ.get("OLLAMA_MODEL") or DEFAULT_TARGET_MODEL).strip(),
                "fallback_model": DEFAULT_FALLBACK_MODEL,
                "model_available": False,
                "fallback_model_available": False,
                "error_code": gate_code,
                "detail": blocked_detail,
            },
            "modes": [
                {"id": "conversation", "label": "Conversa", "executes_actions": False},
                {"id": "planning", "label": "Planejamento", "executes_actions": False},
                {"id": "execution_proposal", "label": "Proposta de execução", "executes_actions": False},
            ],
        }
        next_steps: list[str] = []
        if not opencode_config["valid"]:
            next_steps.append("Revise opencode.json e Modelfile.qwen3-1.7b-32k (sem ampliar permissoes).")
        next_steps.append(gate_reason)
        probe_result: dict[str, Any] = {
            "attempted": False,
            "ok": False,
            "error_code": gate_code,
            "verification_status": gate_code,
            "model_check_outcome": "not_attempted",
            "provider_reported": None,
            "model_reported": None,
            "reply_preview": None,
            "detail": blocked_detail,
        }
        component_readiness = build_component_readiness(
            prerequisites=prerequisites,
            status=status,
            opencode_config=opencode_config,
            gateway_readiness=gateway_readiness,
            end_to_end_verified=False,
            model_verified=False,
            probe=probe_result,
            memory_overview=memory_overview,
        )
        return {
            "ok": True,
            "overall_state": gate_code,
            "end_to_end_verified": False,
            "model_verified": False,
            "qwen_confirmed_in_ollama": False,
            "simulated_replies_enabled": False,
            "diagnostic_summary": blocked_detail,
            "prerequisites": prerequisites,
            "opencode_config_check": opencode_config,
            "gateway_readiness": gateway_readiness,
            "timeouts": {
                "healthcheck_seconds": 3.0,
                "session_create_seconds": 10.0,
                "chat_seconds": 30.0,
                "server_chat_timeout_seconds": 35.0,
                "server_diagnose_live_timeout_seconds": 40.0,
            },
            "component_readiness": component_readiness,
            "status": status,
            "probe": probe_result,
            "next_steps": next_steps,
        }

    status = build_brain_status(opencode_client=opencode_client, ollama_client=ollama_client)

    oc_healthy = bool(status["opencode"]["healthy"])
    oc_err = str(status["opencode"].get("error_code") or "")
    ol_reachable = bool(status["ollama"]["reachable"])
    qwen_in_ollama = bool(status["qwen_confirmed_in_ollama"])

    next_steps = []
    ol_target_ok = bool(status["ollama"].get("model_available"))
    ol_fallback_ok = bool(status["ollama"].get("fallback_model_available"))
    cfg_model_str = str(opencode_config.get("model") or "").strip().lower()
    if not opencode_config["valid"]:
        next_steps.append("Revise opencode.json e Modelfile.qwen3-1.7b-32k (sem ampliar permissoes).")
    if not hw_ready:
        next_steps.append(block_reason)
    else:
        if not ol_reachable:
            next_steps.append(
                "Verifique primeiro se o Ollama ja responde em http://127.0.0.1:11434/api/tags. "
                "No Windows, abra o app oficial Ollama no Menu Iniciar se instalado; use 'ollama serve' apenas se continuar indisponivel."
            )
        elif not ol_target_ok and ol_fallback_ok and cfg_model_str == f"ollama/{DEFAULT_TARGET_MODEL}".lower():
            next_steps.append(
                "Modelo base 'qwen3:1.7b' encontrado, mas 'opencode.json' seleciona 'ollama/qwen3-1.7b-32k'. "
                "Execute separadamente: ollama create qwen3-1.7b-32k -f brain/ollama/Modelfile.qwen3-1.7b-32k"
            )
        elif not qwen_in_ollama:
            next_steps.append(
                "Passo 1: baixe o modelo base ('ollama pull qwen3:1.7b'). "
                "Passo 2 (apos codigo de saida 0): crie a variante 32K ('ollama create qwen3-1.7b-32k -f brain/ollama/Modelfile.qwen3-1.7b-32k')."
            )
        if not oc_healthy:
            next_steps.append("Inicie o OpenCode server localmente ('opencode serve --hostname 127.0.0.1 --port 4096').")

    probe_result = {
        "attempted": False,
        "ok": False,
        "error_code": None,
        "verification_status": "not_attempted",
        "model_check_outcome": "not_attempted",
        "provider_reported": None,
        "model_reported": None,
        "reply_preview": None,
        "detail": "Teste de conversa ponta a ponta nao solicitado nesta verificacao (somente leitura).",
    }

    overall_state = status["connection_state"]
    end_to_end_verified = False
    model_verified = False
    diagnostic_summary = status["verification_detail"]

    if include_live_chat:
        if not oc_healthy:
            probe_result.update(
                {
                    "attempted": False,
                    "error_code": oc_err or "opencode_offline",
                    "verification_status": "communication_failed",
                    "detail": "OpenCode indisponivel; nao foi possivel enviar o teste ponta a ponta.",
                }
            )
            overall_state = (
                "communication_failed"
                if (ol_reachable or oc_err in _COMM_FAILURE_CODES)
                else "configured_offline"
            )
            diagnostic_summary = probe_result["detail"]
        else:
            oc = opencode_client or OpenCodeBrainClient(timeout_seconds=30.0)
            probe_result["attempted"] = True
            probe_started = time.monotonic()
            try:
                live = oc.send_message(message=probe_prompt, mode="conversation")
                probe_latency = live.get("latency_ms")
                if not isinstance(probe_latency, (int, float)):
                    probe_latency = round((time.monotonic() - probe_started) * 1000.0, 1)
                model_verified = bool(live["model_verified"])
                end_to_end_verified = True
                overall_state = (
                    "conversation_verified_qwen"
                    if model_verified
                    else "opencode_responded_model_unverified"
                )
                diagnostic_summary = str(live["verification_detail"])
                probe_result.update(
                    {
                        "ok": True,
                        "error_code": None,
                        "latency_ms": float(probe_latency),
                        "verification_status": live["verification_status"],
                        "model_check_outcome": live["model_check_outcome"],
                        "provider_reported": live["provider_reported"],
                        "model_reported": live["model_reported"],
                        "tool_calls_detected": bool(live.get("tool_calls_detected")),
                        "tool_call_names": list(live.get("tool_call_names") or []),
                        "reply_preview": str(live["reply"])[:240],
                        "detail": live["verification_detail"],
                    }
                )
                if live.get("tool_calls_detected"):
                    next_steps.append(
                        "ATENCAO: o OpenCode acionou ferramenta(s) durante o teste somente leitura. Revise permissoes em opencode.json antes de prosseguir."
                    )
                if not model_verified:
                    next_steps.append(
                        "Verifique em opencode.json se o provedor ativo e 'ollama' e o modelo e 'ollama/qwen3-1.7b-32k'."
                    )
            except OpenCodeBrainError as exc:
                probe_latency = round((time.monotonic() - probe_started) * 1000.0, 1)
                overall_state = "communication_failed"
                diagnostic_summary = f"Falha de comunicacao ao testar conversa real ({exc.error_code}): {exc}"
                probe_result.update(
                    {
                        "ok": False,
                        "error_code": exc.error_code,
                        "latency_ms": probe_latency,
                        "verification_status": "communication_failed",
                        "model_check_outcome": "not_attempted",
                        "detail": str(exc),
                    }
                )
                if exc.error_code == "unauthorized":
                    next_steps.append("Confira OPENCODE_SERVER_PASSWORD / OPENCODE_SERVER_USERNAME no ambiente privado.")
                elif exc.error_code == "insecure_remote_scheme":
                    next_steps.append("Use HTTPS para qualquer conexao remota (HTTP e permitido apenas em loopback local).")
                elif exc.error_code == "invalid_response":
                    next_steps.append("Verifique se o OpenCode server esta em versao compativel com /session e /session/{id}/message.")
                else:
                    next_steps.append("Confira logs locais do OpenCode server e acessibilidade da porta 11434 (Ollama).")
    elif (
        hw_ready
        and oc_healthy
        and ol_reachable
        and (ol_target_ok or (cfg_model_str == f"ollama/{DEFAULT_FALLBACK_MODEL}".lower() and ol_fallback_ok))
    ):
        next_steps.append(
            "Execute o diagnostico com teste de conversa real (--live-chat) somente apos autorizacao expressa do fundador."
        )

    component_readiness = build_component_readiness(
        prerequisites=prerequisites,
        status=status,
        opencode_config=opencode_config,
        gateway_readiness=gateway_readiness,
        end_to_end_verified=end_to_end_verified,
        model_verified=model_verified,
        probe=probe_result,
        memory_overview=memory_overview,
    )

    return {
        "ok": True,
        "overall_state": overall_state,
        "end_to_end_verified": end_to_end_verified,
        "model_verified": model_verified,
        "qwen_confirmed_in_ollama": qwen_in_ollama,
        "simulated_replies_enabled": False,
        "diagnostic_summary": diagnostic_summary,
        "prerequisites": prerequisites,
        "opencode_config_check": opencode_config,
        "gateway_readiness": gateway_readiness,
        "timeouts": {
            "healthcheck_seconds": 3.0,
            "session_create_seconds": 10.0,
            "chat_seconds": 30.0,
            "server_chat_timeout_seconds": 35.0,
            "server_diagnose_live_timeout_seconds": 40.0,
        },
        "component_readiness": component_readiness,
        "status": status,
        "probe": probe_result,
        "next_steps": next_steps,
    }


def build_sanitized_h3_evidence(report: dict[str, Any]) -> dict[str, Any]:
    """Extrai pacote compacto e sanitizado de evidencias do diagnostico (zero segredos)."""
    pre = report.get("prerequisites") if isinstance(report.get("prerequisites"), dict) else {}
    probe = report.get("probe") if isinstance(report.get("probe"), dict) else {}
    cfg = report.get("opencode_config_check") if isinstance(report.get("opencode_config_check"), dict) else {}
    mem = report.get("memory") if isinstance(report.get("memory"), dict) else {}
    hw = pre.get("hardware_profile") if isinstance(pre.get("hardware_profile"), dict) else {}
    reply_preview = probe.get("reply_preview")
    detail = probe.get("detail")
    summary = report.get("diagnostic_summary")
    return {
        "schema_version": "1",
        "captured_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "overall_state": report.get("overall_state"),
        "diagnostic_summary": redact_text(str(summary or ""))[:300],
        "end_to_end_verified": bool(report.get("end_to_end_verified")),
        "model_verified": bool(report.get("model_verified")),
        "qwen_confirmed_in_ollama": bool(report.get("qwen_confirmed_in_ollama")),
        "os": pre.get("os"),
        "arch": pre.get("arch"),
        "python_version": pre.get("python_version"),
        "ram_total_mb": pre.get("ram_total_mb"),
        "disk_free_mb": pre.get("disk_free_mb"),
        "hardware_profile_id": hw.get("profile_id"),
        "ollama_binary_found": bool(pre.get("ollama_binary_found")),
        "opencode_binary_found": bool(pre.get("opencode_binary_found")),
        "opencode_config_valid": bool(cfg.get("valid")),
        "probe": {
            "attempted": bool(probe.get("attempted")),
            "ok": bool(probe.get("ok")),
            "latency_ms": probe.get("latency_ms"),
            "error_code": probe.get("error_code"),
            "verification_status": probe.get("verification_status"),
            "model_check_outcome": probe.get("model_check_outcome"),
            "provider_reported": redact_text(str(probe["provider_reported"]))[:80] if probe.get("provider_reported") else None,
            "model_reported": redact_text(str(probe["model_reported"]))[:120] if probe.get("model_reported") else None,
            "tool_calls_detected": bool(probe.get("tool_calls_detected")),
            "tool_call_names": [redact_text(str(n))[:48] for n in (probe.get("tool_call_names") or [])][:12],
            "reply_preview": redact_text(str(reply_preview))[:240] if reply_preview else None,
            "detail": redact_text(str(detail))[:300] if detail else None,
        },
        "component_readiness": [
            {
                "id": item.get("id"),
                "component": item.get("component"),
                "status": item.get("status"),
            }
            for item in (report.get("component_readiness") or [])
            if isinstance(item, dict)
        ],
        "memory_auto_integrated": bool(mem.get("brain_chat_auto_memory_integrated")),
        "memory_enabled": bool(mem.get("memory_enabled", True)),
        "secrets_included": False,
    }


def save_sanitized_h3_evidence(
    report: dict[str, Any],
    *,
    base_dir: str | Path | None = None,
) -> Path:
    """Grava evidencia sanitizada exclusivamente dentro de `.runtime/h3_evidence/` (permissao 0600)."""
    evidence_dir = (Path(base_dir).resolve() if base_dir else (_REPO_ROOT / ".runtime" / "h3_evidence").resolve())
    evidence_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    mode_tag = "live" if report.get("probe", {}).get("attempted") else "check"
    target = (evidence_dir / f"h3-evidence-{mode_tag}-{stamp}.json").resolve()
    try:
        target.relative_to(evidence_dir)
    except ValueError as exc:
        raise OpenCodeBrainError("invalid_config", "Destino de evidencia fora do diretorio autorizado.", status_code=400) from exc
    payload = build_sanitized_h3_evidence(report)
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        target.chmod(0o600)
    except OSError:
        pass
    return target
