"""Cliente HTTPS para o gateway próprio (sem conexão direta ao DBOS/Postgres).

Nota de referência:
- Os nomes exatos de rotas e campos JSON definitivos devem ser confirmados pelo fundador
  com base nos Testes 17–20 no Notion (página inacessível durante esta preparação).
- Em modo offline (`dry_run=True`), valida o contrato localmente sem abrir conexões de rede.
"""

from __future__ import annotations

import json
import ssl
import time
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from .safety import redact_mapping, redact_text
from .secrets_loader import SecretHandle


class GatewayContractError(RuntimeError):
    """Erro de configuração, TLS ou resposta inválida do gateway HTTPS."""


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
    """Cliente HTTPS enxuto usando exclusivamente biblioteca padrão."""

    def __init__(
        self,
        config: GatewayConfig,
        token_handle: SecretHandle | None = None,
        *,
        dry_run: bool = True,
    ) -> None:
        if config.require_https is not True or config.verify_tls is not True:
            raise GatewayContractError("Gateway exige HTTPS obrigatório e verificação TLS ativa.")
        self.config = config
        self._token_handle = token_handle
        self.dry_run = dry_run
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
        if "postgres" in url.lower():
            raise GatewayContractError("Worker não deve receber URL de banco de dados.")

    def _route(self, name: str, **kwargs: str) -> str:
        template = self.config.endpoints.get(name)
        if not template:
            raise GatewayContractError(f"Endpoint '{name}' não definido no contrato do gateway.")
        return self.config.base_url.rstrip("/") + template.format(**kwargs)

    def _request_json(self, endpoint_name: str, payload: dict[str, Any], **route_params: str) -> dict[str, Any]:
        url = self._route(endpoint_name, **route_params)
        safe_payload = redact_mapping(payload)

        if self.dry_run:
            return {
                "dry_run": True,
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
        ctx = ssl.create_default_context()

        last_err: Exception | None = None
        for attempt in range(self.config.max_retries + 1):
            req = Request(url, data=body, headers=headers, method="POST")
            try:
                with urlopen(req, timeout=self.config.request_timeout_seconds, context=ctx) as resp:
                    raw = resp.read().decode("utf-8")
                    return json.loads(raw) if raw else {}
            except (HTTPError, URLError, TimeoutError) as exc:
                last_err = exc
                if attempt < self.config.max_retries:
                    time.sleep(self.config.retry_backoff_seconds * (2 ** attempt))
                    continue
                raise GatewayContractError(
                    f"Falha ao chamar gateway '{endpoint_name}': {redact_text(str(exc))}"
                ) from exc

        raise GatewayContractError(f"Falha inesperada no gateway: {last_err}")

    def claim_task(self, capabilities: dict[str, Any]) -> dict[str, Any]:
        return self._request_json("claim_task", {"worker_id": self.config.worker_id, "capabilities": capabilities})

    def send_heartbeat(self, task_id: str, lease_id: str, step_index: int) -> dict[str, Any]:
        return self._request_json(
            "heartbeat",
            {"worker_id": self.config.worker_id, "lease_id": lease_id, "step_index": step_index},
            task_id=task_id,
        )

    def send_checkpoint(self, task_id: str, lease_id: str, checkpoint_payload: dict[str, Any]) -> dict[str, Any]:
        return self._request_json(
            "checkpoint",
            {"lease_id": lease_id, "checkpoint": redact_mapping(checkpoint_payload)},
            task_id=task_id,
        )

    def complete_task(self, task_id: str, lease_id: str, summary: dict[str, Any]) -> dict[str, Any]:
        return self._request_json(
            "complete",
            {"lease_id": lease_id, "status": "completed", "summary": redact_mapping(summary)},
            task_id=task_id,
        )

    def block_task(self, task_id: str, lease_id: str, classification: str, reason: str) -> dict[str, Any]:
        return self._request_json(
            "block",
            {"lease_id": lease_id, "status": classification, "reason": redact_text(reason)},
            task_id=task_id,
        )

    def fail_task(self, task_id: str, lease_id: str, reason: str) -> dict[str, Any]:
        return self._request_json(
            "fail",
            {"lease_id": lease_id, "status": "failed", "reason": redact_text(reason)},
            task_id=task_id,
        )

    def release_task(self, task_id: str, lease_id: str, reason: str) -> dict[str, Any]:
        return self._request_json(
            "release",
            {"lease_id": lease_id, "worker_id": self.config.worker_id, "reason": redact_text(reason)},
            task_id=task_id,
        )
