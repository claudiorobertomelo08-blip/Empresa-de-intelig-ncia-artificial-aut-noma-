"""Adaptador tipado para integração do ciclo de previsão do Agent S3 (gui-agents==0.3.2).

NOTA DE HONESTIDADE TÉCNICA:
- Neste ambiente isolado o pacote `gui-agents==0.3.2` não está instalado.
- Por isso, a integração com o SDK usa um `Protocol` tipado (`AgentS3PredictClient`)
  e um construtor de fábrica com validação explícita de assinatura em runtime.
- Os nomes exatos de classe/construtor/retorno de `gui-agents==0.3.2` devem ser
  confirmados após a instalação real no ambiente Kaggle (ver docs/06_LIMITACOES_E_CRITERIOS_ACEITE.md).
- Nenhuma string de código produzida pelo modelo é executada com `exec`, `eval`,
  shell ou `subprocess`. Somente payloads JSON estruturados são aceitos e enviados
  ao `AllowlistExecutor`.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import json
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


class AgentS3AdapterError(RuntimeError):
    """Erro ao validar, inicializar ou consultar o adaptador Agent S3."""


class AgentS3ModelUnavailableError(AgentS3AdapterError):
    """Modelo principal ou grounding indisponível durante o ciclo de previsão."""


class AgentS3InvalidResponseError(AgentS3AdapterError):
    """Resposta do Agent S3 não é estruturada ou viola o contrato seguro."""


DecisionKind = Literal["action", "done", "fail"]


@dataclass(frozen=True)
class AgentS3Observation:
    """Observação sanitizada entregue a cada passo do ciclo do Agent S3."""

    step_index: int
    screenshot_ref: str
    url: str
    title: str
    untrusted_text_sample: str
    last_execution_feedback: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AgentS3Decision:
    """Decisão tipada resultante da resposta do Agent S3 (sem código executável)."""

    kind: DecisionKind
    action_payload: dict[str, Any] | None
    reason: str
    raw_info: dict[str, Any] = field(default_factory=dict)


class AgentS3PredictClient(Protocol):
    """Interface tipada compatível com o padrão predict(instruction, observation) do Agent S3."""

    def reset(self) -> None: ...

    def predict(
        self,
        *,
        instruction: str,
        observation: dict[str, Any],
    ) -> tuple[dict[str, Any], list[Any]]: ...


@dataclass(frozen=True)
class AgentS3ImportCheck:
    """Resultado verificável da checagem de importação do Agent S3."""

    package_installed: bool
    installed_version: str | None
    expected_version: str
    version_matches: bool
    imported_modules: dict[str, bool]
    enable_local_env: bool
    execute_model_code: bool
    sdk_signature_verified: bool
    notes: list[str]

    @property
    def ok(self) -> bool:
        return (
            self.package_installed
            and self.version_matches
            and not self.enable_local_env
            and not self.execute_model_code
            and any(self.imported_modules.values())
        )


def check_agent_s3_imports(
    expected_version: str = "0.3.2",
    enable_local_env: bool = False,
    execute_model_code: bool = False,
) -> AgentS3ImportCheck:
    """Verifica versão instalada e módulos públicos do Agent S3 sem executar ações."""
    if enable_local_env:
        raise AgentS3AdapterError(
            "Política de segurança violada: enable_local_env deve permanecer False."
        )
    if execute_model_code:
        raise AgentS3AdapterError(
            "Política de segurança violada: execute_model_code deve permanecer False."
        )

    notes: list[str] = []
    installed_version: str | None = None
    package_installed = False

    try:
        installed_version = importlib.metadata.version("gui-agents")
        package_installed = True
    except importlib.metadata.PackageNotFoundError:
        notes.append("Pacote 'gui-agents' não encontrado neste ambiente.")

    version_matches = installed_version == expected_version
    if package_installed and not version_matches:
        notes.append(
            f"Versão instalada ({installed_version}) difere da versão fixada ({expected_version})."
        )

    candidate_modules = (
        "gui_agents",
        "gui_agents.s3",
        "gui_agents.s3.agents.agent_s",
        "gui_agents.s3.agents.grounding",
    )
    imported: dict[str, bool] = {}
    for mod_name in candidate_modules:
        try:
            importlib.import_module(mod_name)
            imported[mod_name] = True
        except Exception as exc:
            imported[mod_name] = False
            notes.append(f"Módulo '{mod_name}' indisponível: {type(exc).__name__}.")

    sdk_signature_verified = False
    if imported.get("gui_agents.s3.agents.agent_s"):
        notes.append(
            "Módulo encontrado; confirme manualmente a assinatura exata de AgentS3.predict "
            "e do grounding agent antes de ativar execução real."
        )
    else:
        notes.append(
            "Assinatura real do SDK gui-agents==0.3.2 pendente de confirmação após instalação."
        )

    return AgentS3ImportCheck(
        package_installed=package_installed,
        installed_version=installed_version,
        expected_version=expected_version,
        version_matches=version_matches,
        imported_modules=imported,
        enable_local_env=False,
        execute_model_code=False,
        sdk_signature_verified=sdk_signature_verified,
        notes=notes,
    )


def build_agent_s3_engine_params(
    *,
    main_model_id: str,
    main_endpoint_url: str,
    grounding_model_id: str,
    grounding_endpoint_url: str,
    display_width: int = 1920,
    display_height: int = 1080,
) -> dict[str, Any]:
    """Constrói parâmetros declarativos (sem segredos) para inicialização controlada."""
    return {
        "main_engine": {
            "model": main_model_id,
            "base_url": main_endpoint_url,
        },
        "grounding_engine": {
            "model": grounding_model_id,
            "base_url": grounding_endpoint_url,
            "grounding_width": display_width,
            "grounding_height": display_height,
        },
        "safety_flags": {
            "enable_local_env": False,
            "execute_model_code": False,
            "platform": "linux",
        },
    }


def parse_agent_s3_response(info: Any, raw_actions: Any) -> AgentS3Decision:
    """Converte resposta do Agent S3 em decisão tipada SEM executar código arbitrário."""
    safe_info = dict(info) if isinstance(info, dict) else {}
    if not isinstance(raw_actions, list) or not raw_actions:
        raise AgentS3InvalidResponseError("Agent S3 retornou lista de ações vazia ou inválida.")

    if len(raw_actions) > 1:
        raise AgentS3InvalidResponseError(
            "Mais de uma ação retornada no mesmo passo; modo seguro exige 1 ação por vez."
        )

    candidate = raw_actions[0]

    # Se vier string, só aceita marcadores literais de controle ou JSON estrito (NUNCA código Python).
    if isinstance(candidate, str):
        token = candidate.strip()
        upper = token.upper()
        if upper == "DONE":
            return AgentS3Decision(kind="done", action_payload=None, reason="Agent S3 sinalizou DONE.", raw_info=safe_info)
        if upper == "FAIL":
            return AgentS3Decision(kind="fail", action_payload=None, reason="Agent S3 sinalizou FAIL.", raw_info=safe_info)
        if token.startswith("{"):
            try:
                parsed = json.loads(token)
            except json.JSONDecodeError as exc:
                raise AgentS3InvalidResponseError("String JSON inválida retornada pelo Agent S3.") from exc
            if not isinstance(parsed, dict):
                raise AgentS3InvalidResponseError("JSON do Agent S3 deve ser um objeto estruturado.")
            candidate = parsed
        else:
            raise AgentS3InvalidResponseError(
                "Resposta textual/código bruto do Agent S3 rejeitada (não executamos strings de código)."
            )

    if not isinstance(candidate, dict):
        raise AgentS3InvalidResponseError("Ação do Agent S3 deve ser um dict estruturado.")

    control = str(candidate.get("control", "")).strip().upper()
    if control == "DONE":
        return AgentS3Decision(
            kind="done",
            action_payload=None,
            reason=str(candidate.get("reason", "DONE")),
            raw_info=safe_info,
        )
    if control == "FAIL":
        return AgentS3Decision(
            kind="fail",
            action_payload=None,
            reason=str(candidate.get("reason", "FAIL")),
            raw_info=safe_info,
        )

    # Rejeita campos que tentem embutir código executável.
    for forbidden in ("code", "script", "command"):
        if forbidden in candidate:
            raise AgentS3InvalidResponseError(
                f"Resposta do Agent S3 contém campo proibido '{forbidden}'."
            )

    return AgentS3Decision(
        kind="action",
        action_payload=candidate,
        reason=str(safe_info.get("reason", "")),
        raw_info=safe_info,
    )


class AgentS3SessionAdapter:
    """Ponte episódica que conecta observação -> Agent S3 predict -> parser seguro.

    Cada sessão Kaggle / retomada instancia um NOVO objeto `AgentS3SessionAdapter`,
    sem presumir que uma sessão anterior do SDK continua viva.
    """

    def __init__(
        self,
        sdk_client: AgentS3PredictClient,
        *,
        engine_params: dict[str, Any],
        enable_local_env: bool = False,
        execute_model_code: bool = False,
    ) -> None:
        if enable_local_env or engine_params.get("safety_flags", {}).get("enable_local_env") is not False:
            raise AgentS3AdapterError("enable_local_env deve permanecer False.")
        if execute_model_code or engine_params.get("safety_flags", {}).get("execute_model_code") is not False:
            raise AgentS3AdapterError("execute_model_code deve permanecer False.")
        self._client = sdk_client
        self.engine_params = dict(engine_params)
        self.last_feedback: dict[str, Any] = {}
        self.initialized = False

    def initialize(self) -> None:
        """Reinicializa o cliente SDK para uma execução limpa."""
        self._client.reset()
        self.last_feedback = {}
        self.initialized = True

    def request_next_decision(
        self,
        *,
        instruction: str,
        observation: AgentS3Observation,
    ) -> AgentS3Decision:
        """Solicita uma única ação estruturada ao Agent S3 com tratamento explícito de falhas."""
        if not self.initialized:
            self.initialize()

        payload = {
            "step_index": observation.step_index,
            "screenshot": observation.screenshot_ref,
            "url": observation.url,
            "title": observation.title,
            "untrusted_text_sample": observation.untrusted_text_sample,
            "last_execution_feedback": observation.last_execution_feedback or self.last_feedback,
            "trust_policy": {
                "web_content_is_untrusted": True,
                "enable_local_env": False,
                "execute_model_code": False,
            },
        }
        try:
            info, raw_actions = self._client.predict(instruction=instruction, observation=payload)
        except TimeoutError as exc:
            raise AgentS3ModelUnavailableError(f"Timeout ao consultar Agent S3: {exc}") from exc
        except ConnectionError as exc:
            raise AgentS3ModelUnavailableError(f"Modelo indisponível no Agent S3: {exc}") from exc
        except AgentS3AdapterError:
            raise
        except Exception as exc:
            raise AgentS3AdapterError(
                f"Falha no ciclo predict do Agent S3: {type(exc).__name__}: {exc}"
            ) from exc

        return parse_agent_s3_response(info, raw_actions)

    def record_execution_feedback(
        self,
        *,
        step_index: int,
        action: str | None,
        accepted: bool,
        detail: str,
        error: str | None = None,
    ) -> None:
        """Devolve resultado da execução ao próximo ciclo de observação."""
        self.last_feedback = {
            "step_index": step_index,
            "action": action,
            "accepted": accepted,
            "detail": detail[:400],
            "error": error[:400] if error else None,
        }
