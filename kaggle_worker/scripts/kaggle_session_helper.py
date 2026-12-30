#!/usr/bin/env python3
"""Utilitário seguro de ciclo de sessão Kaggle (status, backup 7h, verificação, retomada e sonda Gateway).

Garantias:
- Padrão somente leitura / sem chamadas externas de rede (exceto subcomando `probe-gateway` explícito).
- Nunca acessa banco de dados diretamente.
- Nunca exibe segredos/tokens.
- Não executa o notebook remotamente e não altera `enable_internet`/`enable_gpu`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKER_SRC = REPO_ROOT / "kaggle_worker" / "src"
for _p in (str(WORKER_SRC), str(REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from kaggle_worker.checkpoint import CheckpointStore  # noqa: E402
from kaggle_worker.session_backup import (  # noqa: E402
    BackupIntegrityError,
    SessionBackupError,
    SessionBudgetConfig,
    SessionBudgetTracker,
    build_session_ledger,
    create_verified_session_backup,
    evaluate_task_resume_eligibility,
    load_session_lifecycle_config,
    restore_session_backup,
    verify_session_backup,
)

DEFAULT_LIFECYCLE_CFG = REPO_ROOT / "kaggle_worker" / "config" / "session_lifecycle.config.json"


def _cmd_status(args: argparse.Namespace) -> int:
    cfg = load_session_lifecycle_config(args.config)
    budget = cfg["session_budget"]
    root = Path(args.session_root).resolve()
    tracker = SessionBudgetTracker(
        args.session_id,
        SessionBudgetConfig(
            max_session_seconds=int(budget["max_session_seconds"]),
            preventive_checkpoint_seconds=int(budget["preventive_checkpoint_seconds"]),
            graceful_shutdown_margin_seconds=int(budget["graceful_shutdown_margin_seconds"]),
        ),
    )
    snap = tracker.evaluate(now_monotonic=tracker.started_monotonic + max(0.0, float(args.elapsed_seconds)))
    paths = cfg.get("storage_paths", {})
    ckpt_store = CheckpointStore(
        root / paths.get("checkpoints_subdir", "checkpoints"),
        root / paths.get("artifacts_subdir", "artifacts"),
    )
    ledger = build_session_ledger(ckpt_store)
    out = {
        "ok": True,
        "target_notebook": cfg["target_notebook"],
        "budget_snapshot": snap.to_dict(),
        "kaggle_platform_limitations": cfg["kaggle_platform_limitations"],
        "ledger_summary": {
            "task_count": ledger["task_count"],
            "completed_task_keys": ledger["completed_task_keys"],
            "needs_reconciliation_tasks": ledger["needs_reconciliation_tasks"],
            "blocked_authorization_tasks": ledger["blocked_authorization_tasks"],
            "executed_action_keys_count": len(ledger["executed_action_keys"]),
            "integrity_errors_count": len(ledger["integrity_errors"]),
        },
        "direct_db_access_allowed": False,
    }
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def _cmd_backup(args: argparse.Namespace) -> int:
    cfg = load_session_lifecycle_config(args.config)
    budget = cfg["session_budget"]
    backup_cfg = cfg["backup"]
    paths = cfg.get("storage_paths", {})
    categories = {
        "checkpoints": paths.get("checkpoints_subdir", "checkpoints"),
        "artifacts": paths.get("artifacts_subdir", "artifacts"),
        "episodic_memory": paths.get("episodic_memory_subdir", "memory"),
        "logs": paths.get("logs_subdir", "logs"),
        "session_state": paths.get("session_state_subdir", "session_state"),
    }
    tracker = SessionBudgetTracker(
        args.session_id,
        SessionBudgetConfig(
            max_session_seconds=int(budget["max_session_seconds"]),
            preventive_checkpoint_seconds=int(budget["preventive_checkpoint_seconds"]),
            graceful_shutdown_margin_seconds=int(budget["graceful_shutdown_margin_seconds"]),
        ),
    )
    snap = tracker.evaluate(now_monotonic=tracker.started_monotonic + max(0.0, float(args.elapsed_seconds)))
    res = create_verified_session_backup(
        session_id=args.session_id,
        source_root=args.session_root,
        backup_dir=args.backup_dir,
        category_subdirs=categories,
        budget_snapshot=snap,
        excluded_patterns=tuple(backup_cfg.get("excluded_patterns", ())),
        redact_extensions=frozenset(backup_cfg.get("redact_text_extensions", ())),
        max_single_file_bytes=int(backup_cfg["max_single_file_bytes"]),
        max_total_uncompressed_bytes=int(backup_cfg["max_total_uncompressed_bytes"]),
        max_files=int(backup_cfg["max_files"]),
        notes=args.notes,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    res = verify_session_backup(args.archive, args.manifest or None)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("valid") else 1


def _cmd_restore(args: argparse.Namespace) -> int:
    res = restore_session_backup(args.archive, args.target_root, args.manifest or None)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


def _cmd_check_resume(args: argparse.Namespace) -> int:
    cfg = load_session_lifecycle_config(args.config)
    paths = cfg.get("storage_paths", {})
    root = Path(args.session_root).resolve()
    ckpt_store = CheckpointStore(
        root / paths.get("checkpoints_subdir", "checkpoints"),
        root / paths.get("artifacts_subdir", "artifacts"),
    )
    ledger = build_session_ledger(ckpt_store)
    decision = evaluate_task_resume_eligibility(
        ledger,
        task_id=args.task_id,
        idempotency_key=args.idempotency_key,
    )
    print(json.dumps(decision, indent=2, ensure_ascii=False))
    return 0 if decision["allow_execution"] else 2


def _cmd_probe_gateway(args: argparse.Namespace) -> int:
    from gateway_bridge.demo_worker import probe_gateway_healthz

    base_url = (args.base_url or os.environ.get("KW_GATEWAY_BASE_URL", "")).strip()
    if not base_url:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error_code": "gateway_url_missing",
                    "reason": "Defina KW_GATEWAY_BASE_URL (URL HTTPS do Gateway) ou passe --base-url.",
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 1
    res = probe_gateway_healthz(base_url, timeout_seconds=int(args.timeout_seconds))
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Helper seguro de sessao temporaria, backup e retomada no Kaggle.")
    parser.add_argument("--config", type=Path, default=DEFAULT_LIFECYCLE_CFG)
    sub = parser.add_subparsers(dest="command", required=True)

    p_st = sub.add_parser("status", help="Exibe estado do orcamento 9h/7h e ledger local (somente leitura).")
    p_st.add_argument("--session-id", required=True)
    p_st.add_argument("--session-root", required=True)
    p_st.add_argument("--elapsed-seconds", type=float, default=0.0)
    p_st.set_defaults(func=_cmd_status)

    p_bk = sub.add_parser("backup", help="Cria backup .tar.gz verificavel com manifesto SHA-256.")
    p_bk.add_argument("--session-id", required=True)
    p_bk.add_argument("--session-root", required=True)
    p_bk.add_argument("--backup-dir", required=True)
    p_bk.add_argument("--elapsed-seconds", type=float, default=0.0)
    p_bk.add_argument("--notes", default="")
    p_bk.set_defaults(func=_cmd_backup)

    p_vr = sub.add_parser("verify", help="Verifica integridade SHA-256 e seguranca de um backup.")
    p_vr.add_argument("--archive", required=True)
    p_vr.add_argument("--manifest", default="")
    p_vr.set_defaults(func=_cmd_verify)

    p_rs = sub.add_parser("restore", help="Verifica e restaura backup em nova sessao com merge monotonico.")
    p_rs.add_argument("--archive", required=True)
    p_rs.add_argument("--manifest", default="")
    p_rs.add_argument("--target-root", required=True)
    p_rs.set_defaults(func=_cmd_restore)

    p_cr = sub.add_parser("check-resume", help="Verifica elegibilidade de retomada/deduplicacao de tarefa.")
    p_cr.add_argument("--session-root", required=True)
    p_cr.add_argument("--task-id", required=True)
    p_cr.add_argument("--idempotency-key", required=True)
    p_cr.set_defaults(func=_cmd_check_resume)

    p_pg = sub.add_parser("probe-gateway", help="Testa HTTPS/TLS em GET /healthz do Gateway (sem tokens).")
    p_pg.add_argument("--base-url", default="")
    p_pg.add_argument("--timeout-seconds", type=int, default=10)
    p_pg.set_defaults(func=_cmd_probe_gateway)

    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (BackupIntegrityError, SessionBackupError, ValueError, FileNotFoundError) as exc:
        print(json.dumps({"ok": False, "error": type(exc).__name__, "reason": str(exc)}, indent=2, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
