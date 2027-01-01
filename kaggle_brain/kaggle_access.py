"""Acesso oficial e seguro ao notebook Kaggle existente (sem criar outro notebook).

Usa apenas biblioteca padrao Python (urllib + TLS estrito).
Nunca solicita, grava, imprime ou exporta credenciais Kaggle.
Qualquer operacao remota exige credenciais ja presentes no ambiente seguro
(KAGGLE_API_TOKEN, KAGGLE_USERNAME+KAGGLE_KEY ou ~/.kaggle/kaggle.json).
"""
from __future__ import annotations

import base64
import json
import os
import stat
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.request import HTTPRedirectHandler, build_opener

from brain.opencode_bridge import redact_text

TARGET_KERNEL_ID = "claudiorobertomelo/notebook47bff6217d"
KAGGLE_API_BASE = "https://www.kaggle.com/api/v1"
_MAX_RESPONSE_BYTES = 1_048_576


class KaggleAccessError(RuntimeError):
    """Erro classificado de autenticacao ou chamada a API oficial do Kaggle."""

    def __init__(self, code: str, message: str, *, status_code: int | None = None) -> None:
        super().__init__(redact_text(message))
        self.code = code
        self.status_code = status_code


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


def _check_file_permissions(path: Path) -> bool:
    """Verifica se arquivo de credencial nao esta legivel por grupo/outros em POSIX."""
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
        return (mode & 0o077) == 0
    except OSError:
        return False


def inspect_kaggle_credentials() -> dict[str, Any]:
    """Inspeciona presenca de credenciais Kaggle retornando apenas booleanos (zero vazamento)."""
    has_api_token = bool(os.environ.get("KAGGLE_API_TOKEN", "").strip())
    has_user = bool(os.environ.get("KAGGLE_USERNAME", "").strip())
    has_key = bool(os.environ.get("KAGGLE_KEY", "").strip())
    candidates = [
        Path.home() / ".kaggle" / "kaggle.json",
        Path.home() / ".config" / "kaggle" / "kaggle.json",
    ]
    config_file = next((p for p in candidates if p.is_file()), None)
    file_perms_safe = _check_file_permissions(config_file) if config_file else None
    configured = has_api_token or (has_user and has_key) or (config_file is not None)
    source = (
        "env_api_token"
        if has_api_token
        else ("env_user_key" if (has_user and has_key) else ("kaggle_json" if config_file else "none"))
    )
    return {
        "configured": configured,
        "source": source,
        "has_api_token_env": has_api_token,
        "has_username_env": has_user,
        "has_key_env": has_key,
        "kaggle_json_found": config_file is not None,
        "kaggle_json_permissions_safe": file_perms_safe,
        "target_kernel_id": TARGET_KERNEL_ID,
    }


def _build_auth_headers() -> dict[str, str]:
    api_token = os.environ.get("KAGGLE_API_TOKEN", "").strip()
    if api_token:
        return {"Authorization": f"Bearer {api_token}", "Accept": "application/json"}

    username = os.environ.get("KAGGLE_USERNAME", "").strip()
    key = os.environ.get("KAGGLE_KEY", "").strip()
    if not (username and key):
        for candidate in (
            Path.home() / ".kaggle" / "kaggle.json",
            Path.home() / ".config" / "kaggle" / "kaggle.json",
        ):
            if candidate.is_file():
                try:
                    data = json.loads(candidate.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise KaggleAccessError("invalid_credentials_file", f"kaggle.json invalido: {exc}") from exc
                username = str(data.get("username") or "").strip()
                key = str(data.get("key") or "").strip()
                if username and key:
                    break

    if not (username and key):
        raise KaggleAccessError(
            "credentials_missing",
            "Credenciais Kaggle ausentes. Defina KAGGLE_API_TOKEN ou KAGGLE_USERNAME+KAGGLE_KEY "
            "diretamente no ambiente seguro (nunca pelo chat ou GitHub).",
        )
    encoded = base64.b64encode(f"{username}:{key}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {encoded}", "Accept": "application/json"}


def _validate_target_kernel(kernel_id: str) -> tuple[str, str]:
    cleaned = (kernel_id or "").strip()
    if cleaned != TARGET_KERNEL_ID:
        raise KaggleAccessError(
            "unauthorized_kernel",
            f"Apenas o notebook oficial '{TARGET_KERNEL_ID}' e autorizado (recebido: {cleaned!r}).",
        )
    owner, slug = cleaned.split("/", 1)
    return owner, slug


def _kaggle_api_get(path: str, *, timeout_seconds: float = 15.0) -> dict[str, Any]:
    if not path.startswith("/"):
        raise KaggleAccessError("invalid_path", "Caminho da API Kaggle invalido.")
    url = f"{KAGGLE_API_BASE}{path}"
    headers = _build_auth_headers()
    opener = build_opener(_NoRedirectHandler())
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with opener.open(req, timeout=timeout_seconds) as resp:
            raw = resp.read(_MAX_RESPONSE_BYTES + 1)
            if len(raw) > _MAX_RESPONSE_BYTES:
                raise KaggleAccessError("response_too_large", "Resposta da API Kaggle excedeu limite seguro.")
            if not raw:
                return {}
            parsed = json.loads(raw.decode("utf-8", errors="replace"))
            return parsed if isinstance(parsed, dict) else {"items": parsed}
    except KaggleAccessError:
        raise
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise KaggleAccessError(
                "unauthorized",
                f"Autenticacao recusada pela API Kaggle (HTTP {exc.code}).",
                status_code=exc.code,
            ) from exc
        if 300 <= exc.code < 400:
            raise KaggleAccessError(
                "redirect_blocked",
                f"Redirecionamento HTTP {exc.code} bloqueado por seguranca.",
                status_code=exc.code,
            ) from exc
        raise KaggleAccessError(
            "http_error",
            f"API Kaggle respondeu com HTTP {exc.code}.",
            status_code=exc.code,
        ) from exc
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
        raise KaggleAccessError("network_error", f"Falha ao consultar API Kaggle: {exc}") from exc


def get_existing_kernel_status(kernel_id: str = TARGET_KERNEL_ID) -> dict[str, Any]:
    """Consulta o status real do notebook existente via API oficial do Kaggle (somente leitura)."""
    owner, slug = _validate_target_kernel(kernel_id)
    data = _kaggle_api_get(f"/kernels/status?userName={owner}&kernelSlug={slug}")
    return {
        "ok": True,
        "kernel_id": TARGET_KERNEL_ID,
        "status": data.get("status"),
        "failure_message": redact_text(str(data.get("failureMessage") or ""))[:300] or None,
    }


def list_existing_kernel_outputs(kernel_id: str = TARGET_KERNEL_ID) -> dict[str, Any]:
    """Lista arquivos de Output do notebook existente (somente leitura)."""
    owner, slug = _validate_target_kernel(kernel_id)
    data = _kaggle_api_get(f"/kernels/output?userName={owner}&kernelSlug={slug}")
    files = data.get("files") if isinstance(data.get("files"), list) else []
    sanitized_names = [
        {
            "file_name": redact_text(str(item.get("fileName") or item.get("name") or ""))[:200],
            "total_bytes": item.get("totalBytes"),
        }
        for item in files[:50]
        if isinstance(item, dict)
    ]
    return {
        "ok": True,
        "kernel_id": TARGET_KERNEL_ID,
        "output_count": len(sanitized_names),
        "files": sanitized_names,
    }


def _kaggle_api_post(path: str, payload: dict[str, Any], *, timeout_seconds: float = 30.0) -> dict[str, Any]:
    if not path.startswith("/"):
        raise KaggleAccessError("invalid_path", "Caminho da API Kaggle invalido.")
    url = f"{KAGGLE_API_BASE}{path}"
    headers = _build_auth_headers()
    headers["Content-Type"] = "application/json"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    opener = build_opener(_NoRedirectHandler())
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with opener.open(req, timeout=timeout_seconds) as resp:
            raw = resp.read(_MAX_RESPONSE_BYTES + 1)
            if len(raw) > _MAX_RESPONSE_BYTES:
                raise KaggleAccessError("response_too_large", "Resposta da API Kaggle excedeu limite seguro.")
            if not raw:
                return {}
            parsed = json.loads(raw.decode("utf-8", errors="replace"))
            return parsed if isinstance(parsed, dict) else {"items": parsed}
    except KaggleAccessError:
        raise
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise KaggleAccessError("unauthorized", f"Autenticacao recusada pela API Kaggle (HTTP {exc.code}).", status_code=exc.code) from exc
        if 300 <= exc.code < 400:
            raise KaggleAccessError("redirect_blocked", f"Redirecionamento HTTP {exc.code} bloqueado.", status_code=exc.code) from exc
        raise KaggleAccessError("http_error", f"API Kaggle respondeu com HTTP {exc.code}.", status_code=exc.code) from exc
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
        raise KaggleAccessError("network_error", f"Falha ao enviar para API Kaggle: {exc}") from exc


def build_kernel_push_payload(
    *,
    notebook_path: str | Path,
    kernel_id: str = TARGET_KERNEL_ID,
    title: str = "EDA Brain Real Runtime REV27",
    is_private: bool = True,
    enable_internet: bool = True,
    enable_gpu: bool = False,
    dataset_sources: list[str] | None = None,
) -> dict[str, Any]:
    """Monta payload oficial POST /api/v1/kernels/push fixado no notebook existente e privado."""
    _validate_target_kernel(kernel_id)
    if is_private is not True:
        raise KaggleAccessError("refused_public_notebook", "Notebook do cerebro deve permanecer privado (is_private=True).")
    nb_path = Path(notebook_path)
    if not nb_path.is_file():
        raise KaggleAccessError("notebook_not_found", f"Notebook nao encontrado: {nb_path}")
    raw_text = nb_path.read_text(encoding="utf-8")
    # Garante JSON valido quando .ipynb
    if nb_path.suffix == ".ipynb":
        nb_obj = json.loads(raw_text)
        if not isinstance(nb_obj, dict) or "cells" not in nb_obj:
            raise KaggleAccessError("invalid_notebook", "Arquivo .ipynb invalido.")
    clean_sources = [str(s).strip() for s in (dataset_sources or []) if str(s).strip()]
    return {
        "slug": TARGET_KERNEL_ID,
        "newTitle": title[:80],
        "text": raw_text,
        "language": "python",
        "kernelType": "notebook",
        "isPrivate": True,
        "enableInternet": bool(enable_internet),
        "enableGpu": bool(enable_gpu),
        "enableTpu": False,
        "datasetDataSources": clean_sources,
        "competitionDataSources": [],
        "kernelDataSources": [],
        "modelDataSources": [],
    }


def push_existing_kernel_notebook(
    *,
    notebook_path: str | Path,
    kernel_id: str = TARGET_KERNEL_ID,
    title: str = "EDA Brain Real Runtime REV27",
    enable_internet: bool = True,
    enable_gpu: bool = False,
    dataset_sources: list[str] | None = None,
) -> dict[str, Any]:
    """Atualiza e dispara execucao no notebook Kaggle existente via API oficial v1."""
    payload = build_kernel_push_payload(
        notebook_path=notebook_path,
        kernel_id=kernel_id,
        title=title,
        is_private=True,
        enable_internet=enable_internet,
        enable_gpu=enable_gpu,
        dataset_sources=dataset_sources,
    )
    resp = _kaggle_api_post("/kernels/push", payload)
    return {
        "ok": True,
        "kernel_id": TARGET_KERNEL_ID,
        "is_private": True,
        "enable_internet": bool(enable_internet),
        "enable_gpu": bool(enable_gpu),
        "version_number": resp.get("versionNumber"),
        "error": redact_text(str(resp.get("error") or ""))[:300] or None,
    }


def wait_for_existing_kernel(
    *,
    kernel_id: str = TARGET_KERNEL_ID,
    timeout_seconds: float = 1800.0,
    poll_interval_seconds: float = 15.0,
) -> dict[str, Any]:
    """Acompanha status real do notebook existente ate estado terminal."""
    deadline = time.monotonic() + max(5.0, float(timeout_seconds))
    terminal = {"complete", "error", "cancelacknowledged"}
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        last = get_existing_kernel_status(kernel_id)
        status_norm = str(last.get("status") or "").strip().lower()
        if status_norm in terminal:
            return {"finished": True, **last}
        time.sleep(max(1.0, float(poll_interval_seconds)))
    return {"finished": False, "reason": "timeout", **last}


def validate_safe_output_filename(file_name: str) -> str:
    """Bloqueia path traversal ao salvar evidencias baixadas do Kaggle."""
    cleaned = (file_name or "").strip().replace("\\", "/")
    if not cleaned or cleaned.startswith("/") or ".." in cleaned.split("/"):
        raise KaggleAccessError("invalid_output_filename", f"Nome de arquivo inseguro: {file_name!r}")
    return cleaned


def download_existing_kernel_output_json(
    *,
    file_name: str,
    dest_path: str | Path,
    kernel_id: str = TARGET_KERNEL_ID,
) -> dict[str, Any]:
    """Baixa apenas um arquivo JSON sanitizado de Output do notebook existente."""
    owner, slug = _validate_target_kernel(kernel_id)
    safe_name = validate_safe_output_filename(file_name)
    if not safe_name.endswith(".json"):
        raise KaggleAccessError("refused_non_json_output", "Apenas arquivos de evidencia .json sao baixados por este helper.")
    data = _kaggle_api_get(f"/kernels/output?userName={owner}&kernelSlug={slug}")
    files = data.get("files") if isinstance(data.get("files"), list) else []
    target_item = next(
        (it for it in files if isinstance(it, dict) and str(it.get("fileName") or it.get("name") or "") == safe_name),
        None,
    )
    if not target_item:
        return {"ok": False, "reason": "output_file_not_found", "file_name": safe_name}
    url = str(target_item.get("url") or "").strip()
    if not url.startswith("https://"):
        return {"ok": False, "reason": "missing_https_download_url", "file_name": safe_name}
    opener = build_opener(_NoRedirectHandler())
    with opener.open(urllib.request.Request(url, method="GET"), timeout=30.0) as resp:
        raw = resp.read(_MAX_RESPONSE_BYTES + 1)
        if len(raw) > _MAX_RESPONSE_BYTES:
            raise KaggleAccessError("response_too_large", "Evidencia JSON excedeu limite seguro.")
    parsed = json.loads(raw.decode("utf-8", errors="replace"))
    sanitized = json.loads(redact_text(json.dumps(parsed, ensure_ascii=False)))
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(sanitized, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "file_name": safe_name, "saved_to": str(dest)}
