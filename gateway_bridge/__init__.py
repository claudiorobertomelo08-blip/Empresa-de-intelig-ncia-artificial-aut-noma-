"""Integração mínima e segura: OpenCode <-> Gateway HTTPS <-> Kaggle Worker.

Componentes:
- protocol: contratos, allowlist de tarefa demonstrativa e auditoria sanitizada.
- store: fila/leases em memória (apenas protótipo local; DBOS/Postgres segue como alvo durável).
- server: Gateway HTTPS (stdlib) com separação estrita de papéis OpenCode vs. Worker.
- opencode_client: cliente HTTPS do OpenCode para envio e consulta de tarefas demo.
- demo_worker: executor episódico mínimo reutilizando GatewayClient, EpisodicWorkerRunner e CheckpointStore.
"""

from __future__ import annotations

import sys
from pathlib import Path

_WORKER_SRC = Path(__file__).resolve().parents[1] / "kaggle_worker" / "src"
if str(_WORKER_SRC) not in sys.path:
    sys.path.insert(0, str(_WORKER_SRC))

from .opencode_client import OpenCodeGatewayClient, OpenCodeGatewayError  # noqa: E402
from .protocol import (
    DEMO_ALLOWED_DOMAINS,
    DEMO_TASK_KIND,
    OPENCODE_ROUTES,
    GatewayValidationError,
)
from .server import GatewayServerConfig, create_gateway_server
from .sqlite_store import SQLiteTaskStore
from .store import InMemoryTaskStore, LeaseConflictError, TaskNotFoundError

__all__ = [
    "DEMO_ALLOWED_DOMAINS",
    "DEMO_TASK_KIND",
    "OPENCODE_ROUTES",
    "GatewayServerConfig",
    "GatewayValidationError",
    "InMemoryTaskStore",
    "LeaseConflictError",
    "OpenCodeGatewayClient",
    "OpenCodeGatewayError",
    "SQLiteTaskStore",
    "TaskNotFoundError",
    "create_gateway_server",
]
