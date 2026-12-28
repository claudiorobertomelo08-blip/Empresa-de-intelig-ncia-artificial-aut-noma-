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

from .demo_worker import probe_gateway_healthz, run_single_demo_cycle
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


def _build_ssl_context(ca_file: str | None) -> ssl.SSLContext:
    if ca_file:
        return ssl.create_default_context(cafile=ca_file)
    return ssl.create_default_context()


def _cmd_submit_demo(args: argparse.Namespace) -> int:
    opencode_token = _require_env("OPENCODE_GATEWAY_TOKEN")
    base_url = args.base_url or _require_env("GATEWAY_BASE_URL")
    ca_file = args.ca_file or os.environ.get("GATEWAY_TLS_CA") or None
    client = OpenCodeGatewayClient(
        base_url=base_url,
        token_handle=SecretHandle(name="OPENCODE_GATEWAY_TOKEN", _resolver=lambda: opencode_token),
        ssl_context=_build_ssl_context(ca_file),
    )
    suffix = secrets.token_hex(4)
    workflow_id = args.workflow_id or f"wf-demo-{suffix}"
    idempotency_key = args.idempotency_key or f"idem-demo-{suffix}"
    code, resp = client.submit_demo_task(
        {
            "workflow_id": workflow_id,
            "idempotency_key": idempotency_key,
            "task_kind": "demo_noop",
            "instruction": args.instruction,
            "allowed_domains": ["example.com"],
            "max_steps": int(args.max_steps),
            "max_duration_seconds": int(args.max_duration_seconds),
            "requested_by": "opencode",
        }
    )
    print(json.dumps({"http_status": code, "response": resp}, indent=2, ensure_ascii=True))
    return 0 if code in (200, 201) else 1


def _cmd_run_worker_once(args: argparse.Namespace) -> int:
    worker_token = _require_env("KW_GATEWAY_WORKER_TOKEN")
    base_url = args.base_url or _require_env("GATEWAY_BASE_URL")
    ca_file = args.ca_file or os.environ.get("GATEWAY_TLS_CA") or None
    worker_id = args.worker_id or os.environ.get("KW_WORKER_ID") or "worker-demo-local"
    claim_key = args.claim_idempotency_key or f"claim-{secrets.token_hex(6)}"

    with tempfile.TemporaryDirectory(prefix="eda_worker_once_") as tmpdir:
        ckpt_dir = Path(args.checkpoint_dir) if args.checkpoint_dir else Path(tmpdir) / "checkpoints"
        outcome = run_single_demo_cycle(
            gateway_base_url=base_url,
            worker_id=worker_id,
            worker_token_handle=SecretHandle(
                name="KW_GATEWAY_WORKER_TOKEN", _resolver=lambda: worker_token
            ),
            checkpoint_dir=ckpt_dir,
            claim_idempotency_key=claim_key,
            ssl_context=_build_ssl_context(ca_file),
            timeout_seconds=int(args.timeout_seconds),
        )
    if outcome is None:
        print(json.dumps({"accepted": False, "status": "no_task_available"}, indent=2, ensure_ascii=True))
        return 0
    payload = {
        "accepted": True,
        "worker_id": worker_id,
        "task_id": outcome.identity.task_id,
        "attempt": outcome.identity.attempt,
        "lease_id": outcome.identity.lease_id,
        "lease_generation": outcome.identity.lease_generation,
        "status": outcome.status,
        "classification": outcome.classification,
        "steps_executed": outcome.steps_executed,
        "reason": outcome.reason,
    }
    print(json.dumps(payload, indent=2, ensure_ascii=True))
    return 0 if outcome.status == "completed" else 1


def _cmd_demo_recovery(args: argparse.Namespace) -> int:
    """Simula interrupção real de Worker + reinício do Gateway + expiração/retomada de lease."""
    import time

    from kaggle_worker.config import OFFICIAL_GATEWAY_ENDPOINTS
    from kaggle_worker.gateway_client import GatewayClient, GatewayConfig, LeaseIdentity, StaleLeaseError

    certfile = os.environ.get("GATEWAY_TLS_CERT") or args.cert
    keyfile = os.environ.get("GATEWAY_TLS_KEY") or args.key
    if not certfile or not keyfile:
        raise SystemExit("[erro] Informe --cert/--key (ou GATEWAY_TLS_CERT/GATEWAY_TLS_KEY).")

    opencode_token = secrets.token_urlsafe(24)
    worker_token = secrets.token_urlsafe(24)
    client_ctx = ssl.create_default_context(cafile=certfile)
    ttl_seconds = 1.0

    def _start_gw(db_path: str):
        cfg = GatewayServerConfig(
            host="127.0.0.1",
            port=0,
            opencode_token=opencode_token,
            worker_token=worker_token,
            certfile=certfile,
            keyfile=keyfile,
            db_path=db_path,
            lease_ttl_seconds=ttl_seconds,
        )
        srv, st = create_gateway_server(cfg)
        _, port = srv.server_address[:2]
        thr = threading.Thread(target=srv.serve_forever, daemon=True)
        thr.start()

        def _stop() -> None:
            srv.shutdown()
            srv.server_close()
            thr.join(timeout=2.0)
            if hasattr(st, "close"):
                st.close()

        return f"https://127.0.0.1:{port}", st, _stop

    with tempfile.TemporaryDirectory(prefix="eda_recovery_") as tmpdir:
        tmp_path = Path(tmpdir)
        db_file = str(tmp_path / "recovery.sqlite3")
        timeline: list[dict[str, object]] = []

        # Instância #1: submissão + claim pelo Worker A + checkpoint + interrupção abrupta
        url1, _st1, stop1 = _start_gw(db_file)
        try:
            oc1 = OpenCodeGatewayClient(
                base_url=url1,
                token_handle=SecretHandle(name="OPENCODE_GATEWAY_TOKEN", _resolver=lambda: opencode_token),
                ssl_context=client_ctx,
            )
            submit_code, submit_resp = oc1.submit_demo_task(
                {
                    "workflow_id": "wf-recovery-drill",
                    "idempotency_key": f"idem-recovery-{secrets.token_hex(4)}",
                    "task_kind": "demo_noop",
                    "instruction": "Drill de interrupcao, reinicio do Gateway e retomada segura.",
                    "allowed_domains": ["example.com"],
                    "max_steps": 2,
                    "max_duration_seconds": 30,
                    "requested_by": "opencode",
                }
            )
            task_id = submit_resp["task"]["task_id"]
            timeline.append({"step": "opencode_submit", "http_status": submit_code, "task_id": task_id})

            worker_a = GatewayClient(
                GatewayConfig(
                    base_url=url1,
                    worker_id="worker-a-interrupted",
                    endpoints=dict(OFFICIAL_GATEWAY_ENDPOINTS),
                    request_timeout_seconds=10,
                    max_retries=0,
                ),
                token_handle=SecretHandle(name="KW_GATEWAY_WORKER_TOKEN", _resolver=lambda: worker_token),
                dry_run=False,
                ssl_context=client_ctx,
            )
            claim_a = worker_a.claim(capabilities={"mode": "demo_noop"}, idempotency_key="claim-a-001")
            lease_a_raw = claim_a["lease"]
            identity_a = LeaseIdentity(
                task_id=str(lease_a_raw["task_id"]),
                workflow_id=str(lease_a_raw["workflow_id"]),
                idempotency_key=str(lease_a_raw["idempotency_key"]),
                attempt=int(lease_a_raw["attempt"]),
                lease_id=str(lease_a_raw["lease_id"]),
                lease_generation=int(lease_a_raw["lease_generation"]),
            )
            ckpt_res = worker_a.checkpoint(identity_a, checkpoint_payload={"step_index": 1, "note": "pre_interrupt"})
            timeline.append(
                {
                    "step": "worker_a_claim_and_checkpoint",
                    "attempt": identity_a.attempt,
                    "lease_generation": identity_a.lease_generation,
                    "checkpoint_sha256": ckpt_res.get("payload_sha256"),
                }
            )
        finally:
            stop1()

        timeline.append({"step": "gateway_stopped_and_lease_expiring", "wait_seconds": 1.15})
        time.sleep(1.15)

        # Instância #2: reinício no mesmo SQLite -> recupera lease expirada -> rejeita Worker A -> Worker B conclui
        url2, st2, stop2 = _start_gw(db_file)
        try:
            oc2 = OpenCodeGatewayClient(
                base_url=url2,
                token_handle=SecretHandle(name="OPENCODE_GATEWAY_TOKEN", _resolver=lambda: opencode_token),
                ssl_context=client_ctx,
            )
            after_restart = oc2.get_task_status(task_id)["task"]
            timeline.append(
                {
                    "step": "gateway_restarted_lease_requeued",
                    "status": after_restart["status"],
                    "reason": after_restart["reason"],
                    "checkpoint_count": after_restart["checkpoint_count"],
                }
            )

            stale_worker_a = GatewayClient(
                GatewayConfig(
                    base_url=url2,
                    worker_id="worker-a-interrupted",
                    endpoints=dict(OFFICIAL_GATEWAY_ENDPOINTS),
                    request_timeout_seconds=10,
                    max_retries=0,
                ),
                token_handle=SecretHandle(name="KW_GATEWAY_WORKER_TOKEN", _resolver=lambda: worker_token),
                dry_run=False,
                ssl_context=client_ctx,
            )
            stale_rejected = False
            try:
                stale_worker_a.heartbeat(identity_a, step_index=1)
            except StaleLeaseError:
                stale_rejected = True
            timeline.append({"step": "stale_worker_a_rejected", "rejected_with_409": stale_rejected})

            outcome_b = run_single_demo_cycle(
                gateway_base_url=url2,
                worker_id="worker-b-resumed",
                worker_token_handle=SecretHandle(
                    name="KW_GATEWAY_WORKER_TOKEN", _resolver=lambda: worker_token
                ),
                checkpoint_dir=tmp_path / "ckpt_b",
                claim_idempotency_key="claim-b-002",
                ssl_context=client_ctx,
            )
            final_task = oc2.get_task_status(task_id)["task"]
            ckpts_verified = st2.get_checkpoints(task_id)
            timeline.append(
                {
                    "step": "worker_b_resumed_and_completed",
                    "attempt": outcome_b.identity.attempt if outcome_b else None,
                    "lease_generation": outcome_b.identity.lease_generation if outcome_b else None,
                    "status": final_task["status"],
                    "verified_checkpoints": len(ckpts_verified),
                }
            )
            ok = (
                after_restart["status"] == "queued"
                and stale_rejected
                and outcome_b is not None
                and outcome_b.identity.attempt == 2
                and outcome_b.identity.lease_generation == 2
                and final_task["status"] == "completed"
            )
            print(
                json.dumps(
                    {
                        "ok": ok,
                        "task_id": task_id,
                        "storage_backend": type(st2).__name__,
                        "timeline": timeline,
                        "audit_event_count": len(st2.get_audit_events()),
                    },
                    indent=2,
                    ensure_ascii=True,
                )
            )
            return 0 if ok else 1
        finally:
            stop2()


def _cmd_inspect_env(_args: argparse.Namespace) -> int:
    """Executa preflight real + checagem do adaptador Agent S3 + autoteste AST seguro."""
    from kaggle_worker.agent_s3_adapter import (
        AgentS3InvalidResponseError,
        check_agent_s3_imports,
        parse_agent_s3_response,
    )
    from kaggle_worker.preflight import run_preflight

    preflight = run_preflight()
    s3_check = check_agent_s3_imports(
        expected_version="0.3.2",
        enable_local_env=False,
        execute_model_code=False,
    )

    ast_checks: list[dict[str, object]] = []
    # Casos permitidos
    for label, action in (
        ("sentinel_done", ["DONE"]),
        ("sentinel_wait", ["WAIT"]),
        ("sentinel_fail", ["FAIL"]),
        ("safe_click_ast", ["import pyautogui\npyautogui.click(120, 240)"]),
        ("safe_sleep_ast", ["import time\ntime.sleep(0.5)"]),
    ):
        dec = parse_agent_s3_response({"reason": label}, action)
        ast_checks.append(
            {
                "case": label,
                "accepted": True,
                "kind": dec.kind,
                "source_format": dec.source_format,
            }
        )

    # Casos proibidos (devem sempre ser rejeitados sem exec/eval)
    blocked_cases = (
        ("block_os_system", ["import os\nos.system('id')"]),
        ("block_right_click", ["pyautogui.rightClick(10, 20)"]),
        ("block_eval_dict", [{"action": "click", "code": "print(1)"}]),
        ("block_multi_actions", ["pyautogui.click(10, 20)", "DONE"]),
    )
    for label, action in blocked_cases:
        blocked = False
        err_msg = ""
        try:
            parse_agent_s3_response({}, action)
        except AgentS3InvalidResponseError as exc:
            blocked = True
            err_msg = str(exc)
        ast_checks.append(
            {
                "case": label,
                "accepted": False,
                "blocked": blocked,
                "reason": err_msg[:120],
            }
        )

    all_ast_ok = all(
        c["accepted"] is True or c.get("blocked") is True for c in ast_checks
    )
    print(
        json.dumps(
            {
                "preflight": preflight.to_dict(),
                "agent_s3_imports": {
                    "package_installed": s3_check.package_installed,
                    "installed_version": s3_check.installed_version,
                    "expected_version": s3_check.expected_version,
                    "version_matches": s3_check.version_matches,
                    "classes_found": s3_check.classes_found,
                    "sdk_signature_verified": s3_check.sdk_signature_verified,
                    "enable_local_env": s3_check.enable_local_env,
                    "execute_model_code": s3_check.execute_model_code,
                    "notes": s3_check.notes,
                },
                "agent_s3_ast_self_test": {
                    "all_passed": all_ast_ok,
                    "cases": ast_checks,
                },
            },
            indent=2,
            ensure_ascii=True,
        )
    )
    return 0 if all_ast_ok else 1


def _cmd_probe_gateway(args: argparse.Namespace) -> int:
    base_url = args.base_url or _require_env("KW_GATEWAY_BASE_URL")
    ca_file = args.ca_file or os.environ.get("GATEWAY_TLS_CA") or None
    res = probe_gateway_healthz(
        base_url,
        ssl_context=_build_ssl_context(ca_file),
        timeout_seconds=int(args.timeout_seconds),
    )
    print(json.dumps(res, indent=2, ensure_ascii=True))
    return 0 if res.get("ok") else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Gateway HTTPS mínimo (OpenCode <-> Kaggle Worker).")
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="Inicia o Gateway HTTPS em loopback.")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8443)
    p_serve.add_argument("--db-path", default="")
    p_serve.set_defaults(func=_cmd_serve)

    p_probe = sub.add_parser("probe-gateway", help="Testa HTTPS/TLS e /healthz do Gateway sem enviar tokens.")
    p_probe.add_argument("--base-url", default="")
    p_probe.add_argument("--ca-file", default="")
    p_probe.add_argument("--timeout-seconds", type=int, default=10)
    p_probe.set_defaults(func=_cmd_probe_gateway)

    p_demo = sub.add_parser("demo-e2e", help="Executa o fluxo demonstrativo ponta a ponta via HTTPS.")
    p_demo.add_argument("--cert", default="")
    p_demo.add_argument("--key", default="")
    p_demo.add_argument("--db-path", default="")
    p_demo.set_defaults(func=_cmd_demo_e2e)

    p_submit = sub.add_parser("submit-demo", help="Submete uma tarefa demo_noop via OpenCode -> Gateway HTTPS.")
    p_submit.add_argument("--base-url", default="")
    p_submit.add_argument("--ca-file", default="")
    p_submit.add_argument("--workflow-id", default="")
    p_submit.add_argument("--idempotency-key", default="")
    p_submit.add_argument("--instruction", default="Validar comunicacao OpenCode -> Gateway -> Worker sem acoes externas.")
    p_submit.add_argument("--max-steps", type=int, default=2)
    p_submit.add_argument("--max-duration-seconds", type=int, default=30)
    p_submit.set_defaults(func=_cmd_submit_demo)

    p_worker = sub.add_parser("run-worker-once", help="Executa 1 ciclo demo_noop do Worker contra o Gateway HTTPS.")
    p_worker.add_argument("--base-url", default="")
    p_worker.add_argument("--ca-file", default="")
    p_worker.add_argument("--worker-id", default="")
    p_worker.add_argument("--checkpoint-dir", default="")
    p_worker.add_argument("--claim-idempotency-key", default="")
    p_worker.add_argument("--timeout-seconds", type=int, default=15)
    p_worker.set_defaults(func=_cmd_run_worker_once)

    p_rec = sub.add_parser("demo-recovery", help="Executa drill de interrupcao, reinicio e recuperacao de lease.")
    p_rec.add_argument("--cert", default="")
    p_rec.add_argument("--key", default="")
    p_rec.set_defaults(func=_cmd_demo_recovery)

    p_insp = sub.add_parser("inspect-env", help="Inspeciona preflight, Agent S3 e autoteste AST seguro.")
    p_insp.set_defaults(func=_cmd_inspect_env)

    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
