"""Contratos compartilhados, validação estrita e auditoria sanitizada do Gateway mínimo.

Reutiliza diretamente as constantes e funções de segurança de `kaggle_worker`
(sem duplicar contratos nem permitir execução arbitrária).
"""

from __future__ import annotations

import ipaddress
import re
import sys
import time
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
_WORKER_SRC = _REPO_ROOT / "kaggle_worker" / "src"
if str(_WORKER_SRC) not in sys.path:
    sys.path.insert(0, str(_WORKER_SRC))

from kaggle_worker.config import OFFICIAL_GATEWAY_ENDPOINTS, REQUIRED_CONTRACT_FIELDS  # noqa: E402
from kaggle_worker.gateway_client import LeaseIdentity  # noqa: E402
from kaggle_worker.safety import redact_mapping, redact_text  # noqa: E402

DEMO_TASK_KIND = "demo_noop"
DEMO_ALLOWED_DOMAINS: frozenset[str] = frozenset({"example.com"})
OPENCODE_ROUTES: dict[str, str] = {
    "health": "/v1/opencode/health",
    "submit_task": "/v1/opencode/tasks",
    "list_tasks": "/v1/opencode/tasks",
    "task_status_prefix": "/v1/opencode/tasks/",
    "audit": "/v1/opencode/audit",
}

MAX_BODY_BYTES = 65_536
MAX_INSTRUCTION_CHARS = 500
MAX_DEMO_STEPS = 5
MAX_DEMO_DURATION_SECONDS = 60
MAX_AUDIT_EVENTS = 1000
MAX_IDENTIFIER_CHARS = 128

_ALLOWED_OPENCODE_SUBMIT_KEYS: frozenset[str] = frozenset(
    {
        "workflow_id",
        "idempotency_key",
        "task_kind",
        "instruction",
        "allowed_domains",
        "max_steps",
        "max_duration_seconds",
        "requested_by",
    }
)
_FORBIDDEN_KEY_SUBSTRINGS: tuple[str, ...] = (
    "code",
    "script",
    "command",
    "shell",
    "sql",
    "database",
    "postgres",
    "password",
    "secret",
    "token",
    "api_key",
    "apikey",
    "credential",
    "cookie",
    "authorization",
)
_FORBIDDEN_TEXT_PATTERNS: tuple[str, ...] = (
    "postgres://",
    "postgresql://",
    "mysql://",
    "sqlite://",
    "database_url",
    "enable_local_env",
)
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._:-]+$")
_SAFE_DOMAIN_RE = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


class GatewayValidationError(ValueError):
    """Payload, cabeçalho ou identificador inválido/não autorizado."""


def is_json_content_type(content_type: str | None) -> bool:
    if not content_type:
        return False
    media_type = content_type.split(";", 1)[0].strip().lower()
    return media_type == "application/json" or media_type.endswith("+json")


def _check_strict_int(value: Any, name: str, *, min_value: int, max_value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise GatewayValidationError(f"Campo '{name}' deve ser inteiro (booleano não permitido).")
    if value < min_value or value > max_value:
        raise GatewayValidationError(
            f"Campo '{name}' fora do limite permitido ({min_value}..{max_value})."
        )
    return value


def _check_safe_identifier(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value or len(value) > MAX_IDENTIFIER_CHARS:
        raise GatewayValidationError(f"Campo '{name}' inválido ou vazio.")
    if not _SAFE_ID_RE.match(value):
        raise GatewayValidationError(f"Campo '{name}' contém caracteres não permitidos.")
    return value


def _check_no_forbidden_keys(obj: Any) -> None:
    if isinstance(obj, dict):
        for raw_key, val in obj.items():
            key_lower = str(raw_key).lower()
            for token in _FORBIDDEN_KEY_SUBSTRINGS:
                if token in key_lower:
                    raise GatewayValidationError(f"Chave proibida detectada no payload: '{raw_key}'.")
            _check_no_forbidden_keys(val)
    elif isinstance(obj, list):
        for item in obj:
            _check_no_forbidden_keys(item)


def _check_no_forbidden_text(text: str, name: str) -> None:
    lowered = text.lower()
    for token in _FORBIDDEN_TEXT_PATTERNS:
        if token in lowered:
            raise GatewayValidationError(f"Conteúdo proibido em '{name}': '{token}'.")


def validate_allowed_domains(raw_domains: Any) -> list[str]:
    if not isinstance(raw_domains, list) or not raw_domains:
        raise GatewayValidationError("Campo 'allowed_domains' deve ser lista não vazia.")
    cleaned: list[str] = []
    for raw in raw_domains:
        if not isinstance(raw, str):
            raise GatewayValidationError("Cada domínio em 'allowed_domains' deve ser string.")
        domain = raw.strip().lower()
        if "*" in domain or "://" in domain or "/" in domain:
            raise GatewayValidationError(f"Domínio inválido ou wildcard proibido: '{domain}'.")
        try:
            ipaddress.ip_address(domain)
            raise GatewayValidationError("Endereços IP literais não são permitidos em 'allowed_domains'.")
        except ValueError:
            pass
        if not _SAFE_DOMAIN_RE.match(domain):
            raise GatewayValidationError(f"Formato de domínio inválido: '{domain}'.")
        if domain not in DEMO_ALLOWED_DOMAINS:
            raise GatewayValidationError(
                f"Domínio não autorizado para tarefa demonstrativa: '{domain}'."
            )
        if domain not in cleaned:
            cleaned.append(domain)
    return cleaned


def validate_opencode_submission(payload: Any) -> dict[str, Any]:
    """Valida estritamente a submissão controlada de uma tarefa demonstrativa pelo OpenCode."""
    if not isinstance(payload, dict):
        raise GatewayValidationError("Payload deve ser um objeto JSON.")

    _check_no_forbidden_keys(payload)
    extra = set(payload.keys()) - _ALLOWED_OPENCODE_SUBMIT_KEYS
    if extra:
        raise GatewayValidationError(f"Campos não permitidos no payload: {sorted(extra)}.")

    requested_by = payload.get("requested_by", "opencode")
    if requested_by != "opencode":
        raise GatewayValidationError("Campo 'requested_by' deve ser exatamente 'opencode'.")

    task_kind = payload.get("task_kind")
    if task_kind != DEMO_TASK_KIND:
        raise GatewayValidationError(
            f"Apenas tarefas demonstrativas '{DEMO_TASK_KIND}' são autorizadas nesta etapa."
        )

    workflow_id = _check_safe_identifier(payload.get("workflow_id"), "workflow_id")
    idempotency_key = _check_safe_identifier(payload.get("idempotency_key"), "idempotency_key")

    instruction = payload.get("instruction")
    if not isinstance(instruction, str) or not instruction.strip():
        raise GatewayValidationError("Campo 'instruction' obrigatório e não vazio.")
    if len(instruction) > MAX_INSTRUCTION_CHARS:
        raise GatewayValidationError(
            f"Campo 'instruction' excede {MAX_INSTRUCTION_CHARS} caracteres."
        )
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in instruction):
        raise GatewayValidationError("Campo 'instruction' contém caracteres de controle não permitidos.")
    _check_no_forbidden_text(instruction, "instruction")

    allowed_domains = validate_allowed_domains(payload.get("allowed_domains", ["example.com"]))
    max_steps = _check_strict_int(payload.get("max_steps", 2), "max_steps", min_value=1, max_value=MAX_DEMO_STEPS)
    max_duration_seconds = _check_strict_int(
        payload.get("max_duration_seconds", 30),
        "max_duration_seconds",
        min_value=1,
        max_value=MAX_DEMO_DURATION_SECONDS,
    )

    return {
        "requested_by": requested_by,
        "task_kind": task_kind,
        "workflow_id": workflow_id,
        "idempotency_key": idempotency_key,
        "instruction": redact_text(instruction.strip()),
        "allowed_domains": allowed_domains,
        "max_steps": max_steps,
        "max_duration_seconds": max_duration_seconds,
    }


def validate_worker_claim_payload(payload: Any, header_worker_id: str | None) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise GatewayValidationError("Payload de claim deve ser um objeto JSON.")
    _check_no_forbidden_keys(payload)
    worker_id = _check_safe_identifier(payload.get("worker_id"), "worker_id")
    if header_worker_id is not None and header_worker_id != worker_id:
        raise GatewayValidationError("Cabeçalho X-Worker-Id diverge de worker_id no payload.")
    idempotency_key = _check_safe_identifier(payload.get("idempotency_key"), "idempotency_key")
    capabilities = payload.get("capabilities", {})
    if not isinstance(capabilities, dict):
        raise GatewayValidationError("Campo 'capabilities' deve ser um objeto JSON.")
    task_id = payload.get("task_id")
    if task_id is not None:
        task_id = _check_safe_identifier(task_id, "task_id")
    workflow_id = payload.get("workflow_id")
    if workflow_id is not None:
        workflow_id = _check_safe_identifier(workflow_id, "workflow_id")
    return {
        "worker_id": worker_id,
        "idempotency_key": idempotency_key,
        "capabilities": redact_mapping(capabilities),
        "task_id": task_id,
        "workflow_id": workflow_id,
    }


def parse_lease_identity(payload: Any, header_worker_id: str | None) -> tuple[str, LeaseIdentity]:
    if not isinstance(payload, dict):
        raise GatewayValidationError("Payload deve ser um objeto JSON.")
    missing = [f for f in REQUIRED_CONTRACT_FIELDS if f not in payload]
    if missing:
        raise GatewayValidationError(f"Campos obrigatórios de contrato ausentes: {missing}.")
    worker_id = _check_safe_identifier(payload.get("worker_id"), "worker_id")
    if header_worker_id is not None and header_worker_id != worker_id:
        raise GatewayValidationError("Cabeçalho X-Worker-Id diverge de worker_id no payload.")

    task_id = _check_safe_identifier(payload["task_id"], "task_id")
    workflow_id = _check_safe_identifier(payload["workflow_id"], "workflow_id")
    idempotency_key = _check_safe_identifier(payload["idempotency_key"], "idempotency_key")
    lease_id = _check_safe_identifier(payload["lease_id"], "lease_id")
    attempt = _check_strict_int(payload["attempt"], "attempt", min_value=1, max_value=10_000)
    lease_generation = _check_strict_int(
        payload["lease_generation"], "lease_generation", min_value=1, max_value=10_000
    )

    return (
        worker_id,
        LeaseIdentity(
            task_id=task_id,
            workflow_id=workflow_id,
            idempotency_key=idempotency_key,
            attempt=attempt,
            lease_id=lease_id,
            lease_generation=lease_generation,
        ),
    )


def build_audit_event(
    *,
    event: str,
    actor: str,
    route: str,
    status_code: int,
    outcome: str,
    reason: str = "",
    identity: LeaseIdentity | None = None,
    worker_id: str | None = None,
    task_id: str | None = None,
    workflow_id: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "timestamp_epoch": round(time.time(), 3),
        "event": redact_text(event)[:80],
        "actor": redact_text(actor)[:40],
        "route": redact_text(route)[:120],
        "status_code": int(status_code),
        "outcome": redact_text(outcome)[:64],
        "reason": redact_text(reason)[:240],
        "worker_id": redact_text(worker_id or "")[:64] or None,
        "task_id": identity.task_id if identity else task_id,
        "workflow_id": identity.workflow_id if identity else workflow_id,
        "idempotency_key": identity.idempotency_key if identity else idempotency_key,
        "attempt": identity.attempt if identity else None,
        "lease_id": identity.lease_id if identity else None,
        "lease_generation": identity.lease_generation if identity else None,
    }
    return redact_mapping(record)


__all__ = [
    "DEMO_ALLOWED_DOMAINS",
    "DEMO_TASK_KIND",
    "MAX_AUDIT_EVENTS",
    "MAX_BODY_BYTES",
    "OFFICIAL_GATEWAY_ENDPOINTS",
    "OPENCODE_ROUTES",
    "REQUIRED_CONTRACT_FIELDS",
    "GatewayValidationError",
    "build_audit_event",
    "is_json_content_type",
    "parse_lease_identity",
    "validate_allowed_domains",
    "validate_opencode_submission",
    "validate_worker_claim_payload",
]
