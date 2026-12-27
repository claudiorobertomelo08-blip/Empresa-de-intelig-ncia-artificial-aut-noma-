"""Configuração e verificação de disponibilidade dos endpoints de modelo principal e grounding.

Regras obrigatórias:
- Nenhum provedor pago é obrigatório.
- UI-TARS-1.5-7B é o grounding de referência (execução na GPU Kaggle ainda não comprovada).
- Se qualquer modelo obrigatório estiver indisponível, registrar dependência e interromper
  o início da tarefa de forma controlada (`dependency_unavailable`).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class ModelEndpointSpec:
    """Especificação não secreta de um endpoint de modelo."""

    role: str
    model_id: str
    endpoint_url: str
    api_key_secret_name: str
    required: bool
    timeout_seconds: int = 60
    kaggle_gpu_validated: bool | None = None


@dataclass(frozen=True)
class ModelAvailabilityResult:
    """Resultado declarativo da checagem de disponibilidade de um modelo."""

    role: str
    model_id: str
    configured: bool
    reachable: bool
    status_code: int | None
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_model_specs(worker_config_raw: dict[str, Any]) -> tuple[ModelEndpointSpec, ModelEndpointSpec]:
    """Extrai especificações de modelo principal e grounding do worker.config.json."""
    models = worker_config_raw["models"]
    main_raw = models["main_model"]
    ground_raw = models["grounding_model"]

    main_spec = ModelEndpointSpec(
        role="main_model",
        model_id=str(main_raw["model_id"]),
        endpoint_url=str(main_raw["endpoint_url"]),
        api_key_secret_name=str(main_raw["api_key_secret_name"]),
        required=bool(main_raw.get("required", True)),
        timeout_seconds=int(main_raw.get("timeout_seconds", 60)),
    )
    ground_spec = ModelEndpointSpec(
        role="grounding_model",
        model_id=str(ground_raw["model_id"]),
        endpoint_url=str(ground_raw["endpoint_url"]),
        api_key_secret_name=str(ground_raw["api_key_secret_name"]),
        required=bool(ground_raw.get("required", True)),
        timeout_seconds=int(ground_raw.get("timeout_seconds", 60)),
        kaggle_gpu_validated=bool(ground_raw.get("kaggle_gpu_validated", False)),
    )
    return main_spec, ground_spec


def _is_placeholder(value: str) -> bool:
    return not value or value.startswith("CONFIGURE_") or value.startswith("TBD_")


def probe_model_endpoint(
    spec: ModelEndpointSpec,
    *,
    allow_network: bool = False,
    timeout_seconds: int = 5,
) -> ModelAvailabilityResult:
    """Avalia configuração do modelo e, apenas se autorizado, realiza probe HTTPS leve."""
    if _is_placeholder(spec.model_id) or _is_placeholder(spec.endpoint_url):
        return ModelAvailabilityResult(
            role=spec.role,
            model_id=spec.model_id,
            configured=False,
            reachable=False,
            status_code=None,
            reason="dependency_unavailable: endpoint ou model_id ainda em placeholder.",
        )

    parsed = urlparse(spec.endpoint_url)
    if parsed.scheme != "https" or not parsed.netloc:
        return ModelAvailabilityResult(
            role=spec.role,
            model_id=spec.model_id,
            configured=False,
            reachable=False,
            status_code=None,
            reason="dependency_unavailable: endpoint deve usar HTTPS válido.",
        )

    if not allow_network:
        return ModelAvailabilityResult(
            role=spec.role,
            model_id=spec.model_id,
            configured=True,
            reachable=False,
            status_code=None,
            reason="probe_skipped: checagem de rede desabilitada nesta etapa.",
        )

    req = Request(spec.endpoint_url, method="HEAD")
    try:
        with urlopen(req, timeout=timeout_seconds) as resp:  # noqa: S310 (HTTPS validado acima)
            code = int(getattr(resp, "status", 200))
            return ModelAvailabilityResult(
                role=spec.role,
                model_id=spec.model_id,
                configured=True,
                reachable=200 <= code < 500,
                status_code=code,
                reason="ok" if 200 <= code < 500 else f"dependency_unavailable: HTTP {code}",
            )
    except URLError as exc:
        return ModelAvailabilityResult(
            role=spec.role,
            model_id=spec.model_id,
            configured=True,
            reachable=False,
            status_code=None,
            reason=f"dependency_unavailable: {type(exc).__name__}",
        )
