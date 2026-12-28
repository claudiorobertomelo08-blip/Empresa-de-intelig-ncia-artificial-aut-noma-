"""Cliente HTTPS mínimo para o OpenCode enviar tarefas demonstrativas ao Gateway."""

from __future__ import annotations

import json
import ssl
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from kaggle_worker.safety import redact_text
from kaggle_worker.secrets_loader import SecretHandle

from .protocol import (
    OPENCODE_ROUTES,
    GatewayValidationError,
    is_json_content_type,
    validate_opencode_submission,
)

_MAX_RESPONSE_BYTES = 1_048_576


class OpenCodeGatewayError(RuntimeError):
    """Erro de configuração, autenticação, timeout ou resposta inválida no lado do OpenCode."""


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


class OpenCodeGatewayClient:
    """Envia solicitações controladas e consulta status de tarefas via HTTPS."""

    def __init__(
        self,
        *,
        base_url: str,
        token_handle: SecretHandle,
        timeout_seconds: float = 15.0,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        parsed = urlparse(base_url)
        if parsed.scheme != "https" or not parsed.netloc:
            raise OpenCodeGatewayError("Gateway base_url deve usar HTTPS válido.")
        if "postgres" in base_url.lower():
            raise OpenCodeGatewayError("OpenCodeGatewayClient não aceita URL de banco.")
        if ssl_context is not None and ssl_context.verify_mode != ssl.CERT_REQUIRED:
            raise OpenCodeGatewayError("ssl_context deve manter verify_mode=CERT_REQUIRED.")
        self.base_url = base_url.rstrip("/")
        self._token_handle = token_handle
        self.timeout_seconds = float(timeout_seconds)
        self._ssl_context = ssl_context

    def _request_json(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        token = self._token_handle.resolve()
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
        }
        data: bytes | None = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=True).encode("utf-8")
            headers["Content-Type"] = "application/json"

        ctx = self._ssl_context if self._ssl_context is not None else ssl.create_default_context()
        opener = build_opener(_NoRedirectHandler(), HTTPSHandler(context=ctx))
        req = Request(self.base_url + path, data=data, headers=headers, method=method)

        try:
            with opener.open(req, timeout=self.timeout_seconds) as resp:
                status = int(getattr(resp, "status", 200))
                content_type = resp.headers.get("Content-Type") if getattr(resp, "headers", None) else None
                if not is_json_content_type(content_type):
                    raise OpenCodeGatewayError(
                        f"Resposta HTTP {status} sem Content-Type JSON em '{path}'."
                    )
                raw = resp.read(_MAX_RESPONSE_BYTES + 1)
                if len(raw) > _MAX_RESPONSE_BYTES:
                    raise OpenCodeGatewayError("Resposta do Gateway excedeu limite de bytes.")
                parsed = json.loads(raw.decode("utf-8", errors="replace")) if raw else {}
                if not isinstance(parsed, dict):
                    raise OpenCodeGatewayError("Raiz JSON inesperada na resposta do Gateway.")
                return status, parsed
        except OpenCodeGatewayError:
            raise
        except HTTPError as exc:
            err_body: dict[str, Any] = {}
            try:
                raw_err = exc.read(4096).decode("utf-8", errors="replace")
                maybe = json.loads(raw_err) if raw_err else {}
                if isinstance(maybe, dict):
                    err_body = maybe
            except Exception:
                err_body = {}
            if 300 <= exc.code < 400:
                raise OpenCodeGatewayError(
                    f"HTTP {exc.code}: redirecionamento bloqueado por segurança."
                ) from exc
            code = redact_text(str(err_body.get("error_code", f"http_{exc.code}")))
            raise OpenCodeGatewayError(
                f"Gateway rejeitou {method} {path} com HTTP {exc.code} ({code})."
            ) from exc
        except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise OpenCodeGatewayError(
                f"Falha ao comunicar com Gateway em {path}: {redact_text(str(exc))}"
            ) from exc

    def submit_demo_task(self, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        try:
            validated = validate_opencode_submission(payload)
        except GatewayValidationError as exc:
            raise OpenCodeGatewayError(f"Payload rejeitado localmente: {exc}") from exc
        return self._request_json("POST", OPENCODE_ROUTES["submit_task"], validated)

    def get_task_status(self, task_id: str) -> dict[str, Any]:
        safe_id = quote(str(task_id), safe="")
        _, data = self._request_json("GET", OPENCODE_ROUTES["task_status_prefix"] + safe_id)
        return data

    def list_tasks(self) -> dict[str, Any]:
        _, data = self._request_json("GET", OPENCODE_ROUTES["list_tasks"])
        return data

    def get_task_checkpoints(self, task_id: str) -> dict[str, Any]:
        safe_id = quote(str(task_id), safe="")
        _, data = self._request_json("GET", OPENCODE_ROUTES["task_status_prefix"] + safe_id + "/checkpoints")
        return data

    def get_audit_events(self) -> dict[str, Any]:
        _, data = self._request_json("GET", OPENCODE_ROUTES["audit"])
        return data
