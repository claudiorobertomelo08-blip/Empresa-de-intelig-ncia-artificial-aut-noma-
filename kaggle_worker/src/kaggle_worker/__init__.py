"""Pacote Python do Kaggle Worker — Empresa Digital Autônoma.

Arquitetura consolidada (Testes 17–20):
- OpenCode permanece como único cérebro central.
- Agent S3 atua exclusivamente como executor visual subordinado.
- Kaggle é um worker episódico (não servidor permanente).
- DBOS/Postgres são a fonte de verdade durável, acessados apenas via gateway HTTPS.
"""

__all__ = [
    "config",
    "secrets_loader",
    "preflight",
    "display",
    "browser",
    "agent_s3_adapter",
    "model_endpoints",
    "safety",
    "allowlist_executor",
    "checkpoint",
    "gateway_client",
    "worker_runner",
    "session_backup",
]

__version__ = "0.1.0-scaffold"
