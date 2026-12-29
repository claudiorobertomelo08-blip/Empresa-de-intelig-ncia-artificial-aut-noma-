"""Cliente HTTPS para o gateway próprio — estritamente as 6 rotas oficiais do Teste 18.

Rotas oficiais (POST):
- /v1/worker/claim
- /v1/worker/heartbeat
- /v1/worker/checkpoint
- /v1/worker/complete
- /v1/worker/fail
- /v1/worker/release

Contrato de tarefa/lease preservado em todas as operações:
- task_id
- workflow_id
- idempotency_key
- attempt
- lease_id
- lease_generation
"""

from __future__ import annotations

import json
import ssl
import time
from dataclasses import asdict, dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from .config import OFFICIAL_GATEWAY_ENDPOINTS
from .safety import redact_mapping, redact_text
from .secrets_loader import SecretHandle

_RETRYABLE_HTTP_STATUS = frozenset({429, 502, 503, 504})
_MAX_RESPONSE_BYTES = 1_048_576


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


def _is_json_content_type(content_type: str | None) -> bool:
    if not content_type:
        return False
    media_type = content_type.split(";", 1)[0].strip().lower()
    return media_type == "application/json" or media_type.endswith("+json")


class GatewayContractError(RuntimeError):
    """Erro de configuração, TLS, contrato de rotas ou resposta inválida do gateway HTTPS."""


class StaleLeaseError(GatewayContractError):
    """Lançado quando uma operação ou resposta pertence a uma lease/tentativa obsoleta."""


@dataclass(frozen=True)
class LeaseIdentity:
    """Identidade completa do contrato de execução e retomada (Teste 18)."""

    task_id: str
    workflow_id: str
    idempotency_key: str
    attempt: int
    lease_id: str
    lease_generation: int

    def __post_init__(self) -> None:
        for field_name in ("task_id", "workflow_id", "idempotency_key", "lease_id"):
            val = getattr(self, field_name)
            if not isinstance(val, str) or not val.strip():
                raise GatewayContractError(f"Campo obrigatório inválido: '{field_name}'.")
        if isinstance(self.attempt, bool) or int(self.attempt) < 1:
            raise GatewayContractError("Campo 'attempt' deve ser inteiro >= 1.")
        if isinstance(self.lease_generation, bool) or int(self.lease_generation) < 1:
            raise GatewayContractError("Campo 'lease_generation' deve ser inteiro >= 1.")

    def to_contract_dict(self) -> dict[str, Any]:
        return asdict(self)

    def assert_matches_active(self, active: LeaseIdentity) -> None:
        """Rejeita resultados produzidos por leases antigas ou tentativas obsoletas."""
        if self.task_id != active.task_id or self.workflow_id != active.workflow_id:
            raise StaleLeaseError("Identidade task_id/workflow_id diverge da lease ativa.")
        if self.attempt < active.attempt:
            raise StaleLeaseError(
                f"Tentativa obsoleta rejeitada (recebida={self.attempt}, ativa={active.attempt})."
            )
        if self.attempt == active.attempt and self.lease_generation < active.lease_generation:
            raise StaleLeaseError(
                f"lease_generation obsoleta rejeitada "
                f"(recebida={self.lease_generation}, ativa={active.lease_generation})."
            )
        if self.lease_id != active.lease_id:
            raise StaleLeaseError(
                f"lease_id divergente rejeitado (recebido={self.lease_id!r}, ativo={active.lease_id!r})."
            )


@dataclass(frozen=True)
class GatewayConfig:
    """Parâmetros não secretos de comunicação com o gateway."""

    base_url: str
    worker_id: str
    endpoints: dict[str, str]
    require_https: bool = True
    verify_tls: bool = True
    request_timeout_seconds: int = 30
    max_retries: int = 3
    retry_backoff_seconds: float = 2.0


class GatewayClient:
    """Cliente HTTPS enxuto usando exclusivamente as 6 rotas oficiais do Teste 18."""

    def __init__(
        self,
        config: GatewayConfig,
        token_handle: SecretHandle | None = None,
        *,
        dry_run: bool = True,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        if config.require_https is not True or config.verify_tls is not True:
            raise GatewayContractError("Gateway exige HTTPS obrigatório e verificação TLS ativa.")
        if config.endpoints != OFFICIAL_GATEWAY_ENDPOINTS:
            raise GatewayContractError(
                f"Rotas divergentes do contrato oficial do Teste 18. "
                f"Esperado: {OFFICIAL_GATEWAY_ENDPOINTS}."
            )
        if ssl_context is not None and ssl_context.verify_mode != ssl.CERT_REQUIRED:
            raise GatewayContractError("ssl_context do gateway deve manter verify_mode=CERT_REQUIRED.")
        self.config = config
        self._token_handle = token_handle
        self.dry_run = dry_run
        self._ssl_context = ssl_context
        self._validate_base_url(allow_placeholder=dry_run)

    def _validate_base_url(self, *, allow_placeholder: bool) -> None:
        url = self.config.base_url
        if not url:
            raise GatewayContractError("gateway.base_url vazio.")
        if allow_placeholder and (url.startswith("CONFIGURE_") or url.startswith("TBD_")):
            return
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.netloc:
            raise GatewayContractError(f"gateway.base_url inválido (HTTPS obrigatório): {url!r}.")
        if parsed.username or parsed.password:
            raise GatewayContractError("gateway.base_url não deve conter credenciais embutidas.")
        lower_url = url.lower()
        for db_token in ("postgres", "sqlite", "mysql", "mariadb", "mongodb", "redis"):
            if db_token in lower_url:
                raise GatewayContractError("Worker não deve receber URL de banco de dados.")

    def _route(self, name: str) -> str:
        route_path = OFFICIAL_GATEWAY_ENDPOINTS.get(name)
        if route_path is None or self.config.endpoints.get(name) != route_path:
            raise GatewayContractError(f"Rota não autorizada ou ausente no contrato: {name!r}.")
        return self.config.base_url.rstrip("/") + route_path

    def _request_json(
        self,
        endpoint_name: str,
        payload: dict[str, Any],
        *,
        lease: LeaseIdentity | None = None,
    ) -> dict[str, Any]:
        url = self._route(endpoint_name)
        safe_payload = redact_mapping(payload)

        if self.dry_run:
            return {
                "dry_run": True,
                "method": "POST",
                "endpoint": endpoint_name,
                "url": url,
                "payload_preview": safe_payload,
            }

        if self._token_handle is None:
            raise GatewayContractError("SecretHandle do token do gateway é obrigatório fora de dry_run.")
        token = self._token_handle.resolve()

        body = json.dumps(safe_payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
            "X-Worker-Id": self.config.worker_id,
        }
        ctx = self._ssl_context if self._ssl_context is not None else ssl.create_default_context()
        opener = build_opener(_NoRedirectHandler(), HTTPSHandler(context=ctx))

        last_err: Exception | None = None
        for attempt in range(self.config.max_retries + 1):
            req = Request(url, data=body, headers=headers, method="POST")
            try:
                with opener.open(req, timeout=self.config.request_timeout_seconds) as resp:
                    status = int(getattr(resp, "status", 200))
                    content_type = resp.headers.get("Content-Type") if getattr(resp, "headers", None) else None
                    if not _is_json_content_type(content_type):
                        raise GatewayContractError(
                            f"Gateway '{endpoint_name}' respondeu HTTP {status} sem Content-Type JSON."
                        )
                    raw_bytes = resp.read(_MAX_RESPONSE_BYTES + 1)
                    if len(raw_bytes) > _MAX_RESPONSE_BYTES:
                        raise GatewayContractError(
                            f"Resposta do gateway '{endpoint_name}' excedeu {_MAX_RESPONSE_BYTES} bytes."
                        )
                    raw = raw_bytes.decode("utf-8", errors="replace")
                    try:
                        data = json.loads(raw) if raw else {}
                    except json.JSONDecodeError as exc:
                        raise GatewayContractError(
                            f"Gateway '{endpoint_name}' retornou JSON inválido."
                        ) from exc
                    if not isinstance(data, dict):
                        raise GatewayContractError(
                            f"Gateway '{endpoint_name}' retornou raiz JSON inesperada."
                        )
                    if status == 409 or data.get("error_code") == "stale_lease":
                        raise StaleLeaseError("Gateway rejeitou operação por lease obsoleta.")
                    if lease is not None and data.get("accepted") is False:
                        reason = redact_text(str(data.get("reason", "rejeitado pelo gateway")))
                        if "stale" in reason.lower() or "lease" in reason.lower():
                            raise StaleLeaseError(f"Lease rejeitada pelo gateway: {reason}")
                    return data
            except (StaleLeaseError, GatewayContractError):
                raise
            except HTTPError as exc:
                if exc.code == 409:
                    raise StaleLeaseError(
                        f"HTTP 409 em '{endpoint_name}': lease antiga ou conflito de idempotência."
                    ) from exc
                if 300 <= exc.code < 400:
                    raise GatewayContractError(
                        f"HTTP {exc.code} em '{endpoint_name}': redirecionamento bloqueado por segurança."
                    ) from exc
                if exc.code not in _RETRYABLE_HTTP_STATUS:
                    err_detail = ""
                    try:
                        err_raw = exc.read(4096).decode("utf-8", errors="replace")
                        err_json = json.loads(err_raw) if err_raw else {}
                        if isinstance(err_json, dict) and err_json.get("error_code"):
                            err_detail = f" ({redact_text(str(err_json['error_code']))})"
                    except Exception:
                        err_detail = ""
                    raise GatewayContractError(
                        f"HTTP {exc.code} em '{endpoint_name}'{err_detail}: requisição rejeitada pelo gateway."
                    ) from exc
                last_err = exc
            except (URLError, TimeoutError, OSError) as exc:
                last_err = exc

            if attempt < self.config.max_retries:
                time.sleep(self.config.retry_backoff_seconds * (2 ** attempt))

        raise GatewayContractError(
            f"Falha ao chamar gateway '{endpoint_name}': {redact_text(str(last_err))}"
        )

    def _lease_payload(self, lease: LeaseIdentity, extra: dict[str, Any]) -> dict[str, Any]:
        payload = lease.to_contract_dict()
        payload["worker_id"] = self.config.worker_id
        payload.update(extra)
        return payload

    def claim(
        self,
        *,
        capabilities: dict[str, Any],
        idempotency_key: str,
        workflow_id: str | None = None,
        task_id: str | None = None,
    ) -> dict[str, Any]:
        """POST /v1/worker/claim"""
        payload: dict[str, Any] = {
            "worker_id": self.config.worker_id,
            "idempotency_key": idempotency_key,
            "capabilities": capabilities,
        }
        if workflow_id is not None:
            payload["workflow_id"] = workflow_id
        if task_id is not None:
            payload["task_id"] = task_id
        return self._request_json("claim", payload)

    def heartbeat(self, lease: LeaseIdentity, *, step_index: int) -> dict[str, Any]:
        """POST /v1/worker/heartbeat"""
        return self._request_json(
            "heartbeat",
            self._lease_payload(lease, {"step_index": int(step_index)}),
            lease=lease,
        )

    def checkpoint(self, lease: LeaseIdentity, *, checkpoint_payload: dict[str, Any]) -> dict[str, Any]:
        """POST /v1/worker/checkpoint"""
        return self._request_json(
            "checkpoint",
            self._lease_payload(lease, {"checkpoint": redact_mapping(checkpoint_payload)}),
            lease=lease,
        )

    def complete(self, lease: LeaseIdentity, *, summary: dict[str, Any]) -> dict[str, Any]:
        """POST /v1/worker/complete"""
        return self._request_json(
            "complete",
            self._lease_payload(lease, {"status": "completed", "summary": redact_mapping(summary)}),
            lease=lease,
        )

    def fail(
        self,
        lease: LeaseIdentity,
        *,
        reason: str,
        classification: str = "failed",
    ) -> dict[str, Any]:
        """POST /v1/worker/fail (suporta failed, blocked_authorization e needs_reconciliation)."""
        return self._request_json(
            "fail",
            self._lease_payload(
                lease,
                {"status": classification, "classification": classification, "reason": redact_text(reason)},
            ),
            lease=lease,
        )

    def release(
        self,
        lease: LeaseIdentity,
        *,
        reason: str,
        classification: str = "released",
    ) -> dict[str, Any]:
        """POST /v1/worker/release"""
        return self._request_json(
            "release",
            self._lease_payload(
                lease,
                {"status": classification, "classification": classification, "reason": redact_text(reason)},
            ),
            lease=lease,
        )
