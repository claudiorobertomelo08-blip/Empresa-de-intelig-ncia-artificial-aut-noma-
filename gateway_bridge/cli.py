"""CLI simples para iniciar o Gateway HTTPS mínimo ou executar uma verificação ponta a ponta.

Segredos são lidos exclusivamente de variáveis de ambiente (nunca via argumentos de linha de comando):
- OPENCODE_GATEWAY_TOKEN
- KW_GATEWAY_WORKER_TOKEN
- GATEWAY_TLS_CERT
- GATEWAY_TLS_KEY
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import ssl
import tempfile
import threading
from pathlib import Path

from kaggle_worker.secrets_loader import SecretHandle

from .demo_worker import run_single_demo_cycle
from .opencode_client import OpenCodeGatewayClient
from .server import GatewayServerConfig, create_gateway_server


def _require_env(name: str) -> str:
    val = os.environ.get(name, "")
    if not val:
        raise SystemExit(f"[erro] Variável de ambiente obrigatória ausente: {name}")
    return val


def _cmd_serve(args: argparse.Namespace) -> int:
    db_path = args.db_path or os.environ.get("GATEWAY_DB_PATH") or "gateway_state.sqlite3"
    cfg = GatewayServerConfig(
        host=args.host,
        port=args.port,
        opencode_token=_require_env("OPENCODE_GATEWAY_TOKEN"),
        worker_token=_require_env("KW_GATEWAY_WORKER_TOKEN"),
        certfile=_require_env("GATEWAY_TLS_CERT"),
        keyfile=_require_env("GATEWAY_TLS_KEY"),
        db_path=db_path,
    )
    server, store = create_gateway_server(cfg)
    host, port = server.server_address[:2]
    print(f"gateway_listening=https://{host}:{port}", flush=True)
    print(f"gateway_db_path={db_path}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if hasattr(store, "close"):
            store.close()
    return 0


def _cmd_demo_e2e(args: argparse.Namespace) -> int:
    certfile = os.environ.get("GATEWAY_TLS_CERT") or args.cert
    keyfile = os.environ.get("GATEWAY_TLS_KEY") or args.key
    if not certfile or not keyfile:
        raise SystemExit("[erro] Informe --cert/--key (ou GATEWAY_TLS_CERT/GATEWAY_TLS_KEY).")

    opencode_token = secrets.token_urlsafe(24)
    worker_token = secrets.token_urlsafe(24)
    with tempfile.TemporaryDirectory(prefix="eda_demo_e2e_") as tmpdir:
        tmp_path = Path(tmpdir)
        db_path = args.db_path or str(tmp_path / "gateway_demo.sqlite3")
        cfg = GatewayServerConfig(
            host="127.0.0.1",
            port=0,
            opencode_token=opencode_token,
            worker_token=worker_token,
            certfile=certfile,
            keyfile=keyfile,
            db_path=db_path,
        )
        server, store = create_gateway_server(cfg)
        _, port = server.server_address[:2]
        base_url = f"https://127.0.0.1:{port}"

        client_ctx = ssl.create_default_context(cafile=certfile)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            opencode = OpenCodeGatewayClient(
                base_url=base_url,
                token_handle=SecretHandle(name="OPENCODE_GATEWAY_TOKEN", _resolver=lambda: opencode_token),
                ssl_context=client_ctx,
            )
            submit_code, submit_resp = opencode.submit_demo_task(
                {
                    "workflow_id": "wf-demo-e2e-001",
                    "idempotency_key": "idem-demo-e2e-001",
                    "task_kind": "demo_noop",
                    "instruction": "Validar comunicacao OpenCode -> Gateway -> Worker sem acoes externas.",
                    "allowed_domains": ["example.com"],
                    "max_steps": 2,
                    "max_duration_seconds": 30,
                    "requested_by": "opencode",
                }
            )
            task_id = submit_resp["task"]["task_id"]

            outcome = run_single_demo_cycle(
                gateway_base_url=base_url,
                worker_id="worker-demo-local",
                worker_token_handle=SecretHandle(
                    name="KW_GATEWAY_WORKER_TOKEN", _resolver=lambda: worker_token
                ),
                checkpoint_dir=tmp_path / "checkpoints",
                claim_idempotency_key="claim-demo-e2e-001",
                ssl_context=client_ctx,
            )

            status_resp = opencode.get_task_status(task_id)
            output = {
                "submit_http_status": submit_code,
                "task_id": task_id,
                "storage_backend": type(store).__name__,
                "worker_outcome_status": outcome.status if outcome else None,
                "worker_classification": outcome.classification if outcome else None,
                "final_gateway_task_status": status_resp["task"]["status"],
                "audit_event_count": len(store.get_audit_events()),
                "secrets_logged": False,
            }
            print(json.dumps(output, indent=2, ensure_ascii=True))
            return 0 if output["final_gateway_task_status"] == "completed" else 1
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2.0)
            if hasattr(store, "close"):
                store.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Gateway HTTPS mínimo (OpenCode <-> Kaggle Worker).")
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="Inicia o Gateway HTTPS em loopback.")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8443)
    p_serve.add_argument("--db-path", default="")
    p_serve.set_defaults(func=_cmd_serve)

    p_demo = sub.add_parser("demo-e2e", help="Executa o fluxo demonstrativo ponta a ponta via HTTPS.")
    p_demo.add_argument("--cert", default="")
    p_demo.add_argument("--key", default="")
    p_demo.add_argument("--db-path", default="")
    p_demo.set_defaults(func=_cmd_demo_e2e)

    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
