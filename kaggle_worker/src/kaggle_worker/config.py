"""Carregamento e validação fail-closed da configuração não secreta do worker."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


class ConfigValidationError(ValueError):
    """Erro disparado quando a configuração viola invariantes de segurança ou arquitetura."""


@dataclass(frozen=True)
class WorkerConfig:
    """Wrapper imutável sobre o JSON validado de configuração não secreta."""

    raw: dict[str, Any]
    source_path: Path

    @property
    def display_width(self) -> int:
        return int(self.raw["display"]["width"])

    @property
    def display_height(self) -> int:
        return int(self.raw["display"]["height"])

    @property
    def browser_headless(self) -> bool:
        return bool(self.raw["browser"]["headless"])

    @property
    def max_steps(self) -> int:
        return int(self.raw["execution_limits"]["max_steps"])

    @property
    def max_duration_seconds(self) -> int:
        return int(self.raw["execution_limits"]["max_duration_seconds"])

    @property
    def enable_local_env(self) -> bool:
        return bool(self.raw["agent_s3"]["enable_local_env"])

    @property
    def gateway_base_url(self) -> str:
        return str(self.raw["gateway"]["base_url"])

    @property
    def checkpoint_dir(self) -> Path:
        return Path(self.raw["artifacts_and_logs"]["checkpoint_dir"])

    @property
    def artifacts_dir(self) -> Path:
        return Path(self.raw["artifacts_and_logs"]["base_dir"])


_REQUIRED_SECTIONS = (
    "role",
    "display",
    "browser",
    "execution_limits",
    "agent_s3",
    "models",
    "artifacts_and_logs",
    "checkpoint",
    "python_policy",
    "gateway",
    "safety",
)

OFFICIAL_GATEWAY_ENDPOINTS: dict[str, str] = {
    "claim": "/v1/worker/claim",
    "heartbeat": "/v1/worker/heartbeat",
    "checkpoint": "/v1/worker/checkpoint",
    "complete": "/v1/worker/complete",
    "fail": "/v1/worker/fail",
    "release": "/v1/worker/release",
}

REQUIRED_CONTRACT_FIELDS: tuple[str, ...] = (
    "task_id",
    "workflow_id",
    "idempotency_key",
    "attempt",
    "lease_id",
    "lease_generation",
)

ALLOWED_PROTOTYPE_ACTIONS: frozenset[str] = frozenset(
    {
        "screenshot",
        "click",
        "double_click",
        "scroll",
        "press_key",
        "type_text",
        "wait",
    }
)

_FORBIDDEN_CONFIG_SUBSTRINGS = (
    "postgres://",
    "postgresql://",
    "mysql://",
    "sqlite://",
    "database_url",
)


def _is_placeholder(value: str) -> bool:
    return value.startswith("CONFIGURE_") or value.startswith("TBD_")


def validate_worker_config(data: dict[str, Any], *, require_resolved_endpoints: bool = False) -> None:
    """Valida invariantes arquiteturais, operacionais e de segurança."""
    if not isinstance(data, dict):
        raise ConfigValidationError("Configuração deve ser um objeto JSON.")

    for section in _REQUIRED_SECTIONS:
        if section not in data or not isinstance(data[section], dict):
            raise ConfigValidationError(f"Seção obrigatória ausente ou inválida: '{section}'.")

    # Proíbe credenciais ou conexão direta ao banco no arquivo não secreto.
    serialized_lower = json.dumps(data).lower()
    for token in _FORBIDDEN_CONFIG_SUBSTRINGS:
        if token in serialized_lower:
            raise ConfigValidationError(
                f"Configuração viola arquitetura: referência proibida '{token}' detectada. "
                "O worker não acessa Postgres/DB diretamente."
            )

    role = data["role"]
    if role.get("central_brain") != "opencode":
        raise ConfigValidationError("role.central_brain deve permanecer 'opencode'.")
    if role.get("visual_executor") != "agent_s3":
        raise ConfigValidationError("role.visual_executor deve permanecer 'agent_s3'.")
    if role.get("execution_mode") != "episodic_worker":
        raise ConfigValidationError("role.execution_mode deve permanecer 'episodic_worker'.")
    if role.get("direct_db_access_allowed") is not False:
        raise ConfigValidationError("role.direct_db_access_allowed deve ser false.")

    display = data["display"]
    width = int(display.get("width", 0))
    height = int(display.get("height", 0))
    if width < 640 or height < 480:
        raise ConfigValidationError("Resolução de display inválida (mínimo 640x480).")

    browser = data["browser"]
    if browser.get("engine") != "chromium":
        raise ConfigValidationError("browser.engine deve ser 'chromium'.")
    if browser.get("headless") is not False:
        raise ConfigValidationError("Chromium deve executar em modo headed (headless=false).")
    if browser.get("persist_cookies_across_tasks") is not False:
        raise ConfigValidationError("Cookies não podem persistir entre tarefas distintas.")

    limits = data["execution_limits"]
    if int(limits.get("max_steps", 0)) <= 0 or int(limits.get("max_steps", 0)) > 500:
        raise ConfigValidationError("execution_limits.max_steps deve estar entre 1 e 500.")
    if int(limits.get("max_duration_seconds", 0)) <= 0:
        raise ConfigValidationError("execution_limits.max_duration_seconds deve ser > 0.")
    if int(limits.get("step_timeout_seconds", 0)) <= 0:
        raise ConfigValidationError("execution_limits.step_timeout_seconds deve ser > 0.")

    agent_s3 = data["agent_s3"]
    if agent_s3.get("enable_local_env") is not False:
        raise ConfigValidationError(
            "Violação crítica de segurança: agent_s3.enable_local_env deve ser false."
        )
    if agent_s3.get("execute_model_code") is not False:
        raise ConfigValidationError(
            "Violação crítica de segurança: agent_s3.execute_model_code deve ser false."
        )

    models = data["models"]
    if models.get("require_paid_provider") is not False:
        raise ConfigValidationError("models.require_paid_provider deve permanecer false.")
    if models.get("fail_closed_when_unavailable") is not True:
        raise ConfigValidationError("models.fail_closed_when_unavailable deve ser true.")

    for key in ("main_model", "grounding_model"):
        cfg = models.get(key, {})
        endpoint = str(cfg.get("endpoint_url", ""))
        if not endpoint:
            raise ConfigValidationError(f"models.{key}.endpoint_url não pode estar vazio.")
        if not _is_placeholder(endpoint):
            parsed = urlparse(endpoint)
            if parsed.scheme != "https" or not parsed.netloc:
                raise ConfigValidationError(
                    f"models.{key}.endpoint_url deve usar HTTPS válido."
                )
        elif require_resolved_endpoints:
            raise ConfigValidationError(
                f"models.{key}.endpoint_url ainda é placeholder ({endpoint})."
            )

    python_policy = data["python_policy"]
    if python_policy.get("preferred") != "3.11":
        raise ConfigValidationError("python_policy.preferred deve ser '3.11'.")
    accepted_py = list(python_policy.get("accepted", []))
    if set(accepted_py) != {"3.11", "3.12"}:
        raise ConfigValidationError(
            "python_policy.accepted deve conter exatamente ['3.11', '3.12'] (3.10 e >=3.13 não aceitos)."
        )

    gateway = data["gateway"]
    if gateway.get("require_https") is not True or gateway.get("verify_tls") is not True:
        raise ConfigValidationError("Gateway exige require_https=true e verify_tls=true.")
    base_url = str(gateway.get("base_url", ""))
    if not base_url:
        raise ConfigValidationError("gateway.base_url não pode estar vazio.")
    if not _is_placeholder(base_url):
        parsed_gw = urlparse(base_url)
        if parsed_gw.scheme != "https" or not parsed_gw.netloc:
            raise ConfigValidationError("gateway.base_url deve usar HTTPS válido.")
    elif require_resolved_endpoints:
        raise ConfigValidationError(f"gateway.base_url ainda é placeholder ({base_url}).")

    endpoints = gateway.get("endpoints")
    if endpoints != OFFICIAL_GATEWAY_ENDPOINTS:
        raise ConfigValidationError(
            f"gateway.endpoints deve corresponder exatamente às 6 rotas oficiais do Teste 18: "
            f"{OFFICIAL_GATEWAY_ENDPOINTS}."
        )

    contract_fields = tuple(gateway.get("required_contract_fields", ()))
    if contract_fields != REQUIRED_CONTRACT_FIELDS:
        raise ConfigValidationError(
            f"gateway.required_contract_fields deve ser exatamente {REQUIRED_CONTRACT_FIELDS}."
        )

    safety = data["safety"]
    if safety.get("blocked_classification") != "blocked_authorization":
        raise ConfigValidationError(
            "safety.blocked_classification deve ser 'blocked_authorization'."
        )
    if safety.get("uncertain_effect_classification") != "needs_reconciliation":
        raise ConfigValidationError(
            "safety.uncertain_effect_classification deve ser 'needs_reconciliation'."
        )
    if safety.get("untrusted_web_content_cannot_modify_policy") is not True:
        raise ConfigValidationError(
            "safety.untrusted_web_content_cannot_modify_policy deve ser true."
        )

    art = data["artifacts_and_logs"]
    for numeric_field in (
        "max_screenshots",
        "max_screenshot_bytes",
        "max_total_artifacts_mb",
        "max_log_lines",
        "max_log_bytes",
    ):
        if int(art.get(numeric_field, 0)) <= 0:
            raise ConfigValidationError(f"artifacts_and_logs.{numeric_field} deve ser > 0.")


def load_worker_config(
    path: str | Path,
    *,
    require_resolved_endpoints: bool = False,
) -> WorkerConfig:
    """Lê e valida worker.config.json."""
    config_path = Path(path)
    if not config_path.exists():
        raise FileNotFoundError(f"Arquivo de configuração não encontrado: {config_path}")
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    validate_worker_config(raw, require_resolved_endpoints=require_resolved_endpoints)
    return WorkerConfig(raw=raw, source_path=config_path)


def load_allowlist_policy(path: str | Path) -> dict[str, Any]:
    """Carrega e valida política declarativa imutável restrita às 7 ações autorizadas."""
    policy_path = Path(path)
    if not policy_path.exists():
        raise FileNotFoundError(f"Política de allowlist não encontrada: {policy_path}")
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    if not isinstance(policy, dict) or policy.get("immutable_during_task") is not True:
        raise ConfigValidationError("Política deve declarar immutable_during_task=true.")
    actions = policy.get("allowed_actions")
    if not isinstance(actions, list) or not actions:
        raise ConfigValidationError("Política deve listar allowed_actions não vazio.")
    normalized = {str(a).strip().lower() for a in actions}
    extra = normalized - ALLOWED_PROTOTYPE_ACTIONS
    if extra:
        raise ConfigValidationError(
            f"Política contém ações não autorizadas para o protótipo: {sorted(extra)}."
        )
    if normalized != ALLOWED_PROTOTYPE_ACTIONS:
        missing = ALLOWED_PROTOTYPE_ACTIONS - normalized
        raise ConfigValidationError(
            f"Política está incompleta em relação às 7 ações autorizadas: ausentes={sorted(missing)}."
        )
    return policy
