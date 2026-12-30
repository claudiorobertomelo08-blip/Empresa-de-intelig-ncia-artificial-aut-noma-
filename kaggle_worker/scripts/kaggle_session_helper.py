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
from typing import Any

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


def _clock_path(session_root: Path, cfg: dict[str, Any]) -> Path:
    paths = cfg.get("storage_paths", {})
    return session_root / paths.get("session_state_subdir", "session_state") / "session_clock.json"


def _load_clock(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _save_clock(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    raw = (json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    with tmp.open("wb") as fh:
        fh.write(raw)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _resolve_elapsed_seconds(
    args_elapsed: float | None,
    clock_data: dict[str, Any] | None,
) -> tuple[float, str]:
    import time

    if args_elapsed is not None:
        return max(0.0, float(args_elapsed)), "explicit_override"
    if clock_data and isinstance(clock_data.get("started_at_epoch"), (int, float)):
        return max(0.0, time.time() - float(clock_data["started_at_epoch"])), "persisted_session_clock"
    return 0.0, "default_zero_no_clock"


def _cmd_start_session(args: argparse.Namespace) -> int:
    import time

    cfg = load_session_lifecycle_config(args.config)
    budget = cfg["session_budget"]
    root = Path(args.session_root).resolve()
    c_path = _clock_path(root, cfg)
    existing = _load_clock(c_path)
    if existing and existing.get("session_id") == args.session_id and not args.reset:
        print(json.dumps({"ok": True, "already_started": True, "clock_path": str(c_path), "clock": existing}, indent=2, ensure_ascii=False))
        return 0
    now = time.time()
    clock_data = {
        "schema_version": 1,
        "session_id": args.session_id,
        "started_at_epoch": now,
        "max_session_seconds": int(budget["max_session_seconds"]),
        "preventive_checkpoint_seconds": int(budget["preventive_checkpoint_seconds"]),
        "graceful_shutdown_margin_seconds": int(budget["graceful_shutdown_margin_seconds"]),
        "last_preventive_backup_utc": None,
        "last_preventive_backup_sha256": None,
        "last_preventive_backup_archive": None,
        "note": "Relogio local da sessao Kaggle (nao constitui agendamento em segundo plano).",
    }
    _save_clock(c_path, clock_data)
    print(json.dumps({"ok": True, "already_started": False, "clock_path": str(c_path), "clock": clock_data}, indent=2, ensure_ascii=False))
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    cfg = load_session_lifecycle_config(args.config)
    budget = cfg["session_budget"]
    root = Path(args.session_root).resolve()
    clock_data = _load_clock(_clock_path(root, cfg))
    elapsed_seconds, elapsed_source = _resolve_elapsed_seconds(args.elapsed_seconds, clock_data)
    tracker = SessionBudgetTracker(
        args.session_id,
        SessionBudgetConfig(
            max_session_seconds=int(budget["max_session_seconds"]),
            preventive_checkpoint_seconds=int(budget["preventive_checkpoint_seconds"]),
            graceful_shutdown_margin_seconds=int(budget["graceful_shutdown_margin_seconds"]),
        ),
    )
    snap = tracker.evaluate(now_monotonic=tracker.started_monotonic + elapsed_seconds)
    paths = cfg.get("storage_paths", {})
    ckpt_store = CheckpointStore(
        root / paths.get("checkpoints_subdir", "checkpoints"),
        root / paths.get("artifacts_subdir", "artifacts"),
    )
    ledger = build_session_ledger(ckpt_store)
    out = {
        "ok": True,
        "target_notebook": cfg["target_notebook"],
        "elapsed_source": elapsed_source,
        "preventive_backup_already_recorded": bool(clock_data and clock_data.get("last_preventive_backup_sha256")),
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


def _run_backup(args: argparse.Namespace, cfg: dict[str, Any], snap) -> dict[str, Any]:
    backup_cfg = cfg["backup"]
    paths = cfg.get("storage_paths", {})
    categories = {
        "checkpoints": paths.get("checkpoints_subdir", "checkpoints"),
        "artifacts": paths.get("artifacts_subdir", "artifacts"),
        "episodic_memory": paths.get("episodic_memory_subdir", "memory"),
        "logs": paths.get("logs_subdir", "logs"),
        "session_state": paths.get("session_state_subdir", "session_state"),
    }
    return create_verified_session_backup(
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


def _cmd_backup(args: argparse.Namespace) -> int:
    cfg = load_session_lifecycle_config(args.config)
    budget = cfg["session_budget"]
    root = Path(args.session_root).resolve()
    c_path = _clock_path(root, cfg)
    clock_data = _load_clock(c_path)
    elapsed_seconds, _src = _resolve_elapsed_seconds(args.elapsed_seconds, clock_data)
    tracker = SessionBudgetTracker(
        args.session_id,
        SessionBudgetConfig(
            max_session_seconds=int(budget["max_session_seconds"]),
            preventive_checkpoint_seconds=int(budget["preventive_checkpoint_seconds"]),
            graceful_shutdown_margin_seconds=int(budget["graceful_shutdown_margin_seconds"]),
        ),
    )
    snap = tracker.evaluate(now_monotonic=tracker.started_monotonic + elapsed_seconds)
    res = _run_backup(args, cfg, snap)
    if clock_data is not None and snap.checkpoint_due:
        import time

        clock_data["last_preventive_backup_utc"] = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        clock_data["last_preventive_backup_sha256"] = res["archive_sha256"]
        clock_data["last_preventive_backup_archive"] = Path(res["archive_path"]).name
        _save_clock(c_path, clock_data)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


def _cmd_maybe_backup(args: argparse.Namespace) -> int:
    """Acionamento idempotente para loops de sessao ativa: so gera backup quando >= 7h."""
    cfg = load_session_lifecycle_config(args.config)
    budget = cfg["session_budget"]
    root = Path(args.session_root).resolve()
    c_path = _clock_path(root, cfg)
    clock_data = _load_clock(c_path)
    elapsed_seconds, elapsed_source = _resolve_elapsed_seconds(args.elapsed_seconds, clock_data)
    tracker = SessionBudgetTracker(
        args.session_id,
        SessionBudgetConfig(
            max_session_seconds=int(budget["max_session_seconds"]),
            preventive_checkpoint_seconds=int(budget["preventive_checkpoint_seconds"]),
            graceful_shutdown_margin_seconds=int(budget["graceful_shutdown_margin_seconds"]),
        ),
    )
    snap = tracker.evaluate(now_monotonic=tracker.started_monotonic + elapsed_seconds)
    if not snap.checkpoint_due:
        print(
            json.dumps(
                {
                    "ok": True,
                    "triggered": False,
                    "reason": "checkpoint_not_due_yet",
                    "elapsed_source": elapsed_source,
                    "budget_snapshot": snap.to_dict(),
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0
    if clock_data and clock_data.get("last_preventive_backup_sha256") and not args.force:
        print(
            json.dumps(
                {
                    "ok": True,
                    "triggered": False,
                    "reason": "preventive_backup_already_completed",
                    "elapsed_source": elapsed_source,
                    "last_preventive_backup_sha256": clock_data["last_preventive_backup_sha256"],
                    "last_preventive_backup_archive": clock_data.get("last_preventive_backup_archive"),
                    "budget_snapshot": snap.to_dict(),
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0
    res = _run_backup(args, cfg, snap)
    verified = verify_session_backup(res["archive_path"], res["manifest_path"])
    if clock_data is not None:
        import time

        clock_data["last_preventive_backup_utc"] = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        clock_data["last_preventive_backup_sha256"] = verified["archive_sha256"]
        clock_data["last_preventive_backup_archive"] = Path(res["archive_path"]).name
        _save_clock(c_path, clock_data)
    print(
        json.dumps(
            {
                "ok": True,
                "triggered": True,
                "verified": bool(verified["valid"]),
                "elapsed_source": elapsed_source,
                "budget_snapshot": snap.to_dict(),
                "backup": res,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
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

    p_init = sub.add_parser("start-session", help="Inicializa relogio persistido local da sessao (sem agendamento em background).")
    p_init.add_argument("--session-id", required=True)
    p_init.add_argument("--session-root", required=True)
    p_init.add_argument("--reset", action="store_true", default=False)
    p_init.set_defaults(func=_cmd_start_session)

    p_st = sub.add_parser("status", help="Exibe estado do orcamento 9h/7h e ledger local (somente leitura).")
    p_st.add_argument("--session-id", required=True)
    p_st.add_argument("--session-root", required=True)
    p_st.add_argument("--elapsed-seconds", type=float, default=None)
    p_st.set_defaults(func=_cmd_status)

    p_bk = sub.add_parser("backup", help="Cria backup .tar.gz verificavel com manifesto SHA-256.")
    p_bk.add_argument("--session-id", required=True)
    p_bk.add_argument("--session-root", required=True)
    p_bk.add_argument("--backup-dir", required=True)
    p_bk.add_argument("--elapsed-seconds", type=float, default=None)
    p_bk.add_argument("--notes", default="")
    p_bk.set_defaults(func=_cmd_backup)

    p_mb = sub.add_parser("maybe-backup", help="Aciona e verifica backup preventivo idempotente somente quando >= 7h.")
    p_mb.add_argument("--session-id", required=True)
    p_mb.add_argument("--session-root", required=True)
    p_mb.add_argument("--backup-dir", required=True)
    p_mb.add_argument("--elapsed-seconds", type=float, default=None)
    p_mb.add_argument("--notes", default="checkpoint preventivo automatico em loop ativo")
    p_mb.add_argument("--force", action="store_true", default=False)
    p_mb.set_defaults(func=_cmd_maybe_backup)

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
