"""Adaptador seguro para importação e preparação do Agent S3 (gui-agents==0.3.2).

Regras obrigatórias:
- Agent S3 atua apenas como executor visual subordinado ao OpenCode.
- `--enable_local_env` permanece estritamente DESABILITADO.
- Nenhuma string de código produzida pelo Agent S3 é executada diretamente (sem exec/eval/shell).
- As ações sugeridas devem ser convertidas em objetos estruturados validados pela allowlist.
"""

from __future__ import annotations

import importlib
import importlib.metadata
from dataclasses import dataclass
from typing import Any


class AgentS3AdapterError(RuntimeError):
    """Erro ao validar ou preparar o Agent S3."""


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

    return AgentS3ImportCheck(
        package_installed=package_installed,
        installed_version=installed_version,
        expected_version=expected_version,
        version_matches=version_matches,
        imported_modules=imported,
        enable_local_env=False,
        execute_model_code=False,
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
    """Constrói parâmetros declarativos (sem segredos) para uso futuro após confirmação do Notion."""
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
