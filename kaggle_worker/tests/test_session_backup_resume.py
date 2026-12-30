"""Testes locais do ciclo de sessão Kaggle (9h/7h), backup verificável, segurança tar, retomada e integração HTTPS Gateway."""

from __future__ import annotations

import hashlib
import io
import json
import os
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
SRC = ROOT / "src"
for _p in (str(SRC), str(REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from kaggle_worker.checkpoint import CheckpointStore, TaskCheckpoint  # noqa: E402
from kaggle_worker.config import OFFICIAL_GATEWAY_ENDPOINTS  # noqa: E402
from kaggle_worker.gateway_client import GatewayClient, GatewayConfig, LeaseIdentity  # noqa: E402
from kaggle_worker.secrets_loader import SecretHandle  # noqa: E402
from kaggle_worker.session_backup import (  # noqa: E402
    BackupIntegrityError,
    SessionBackupError,
    SessionBudgetConfig,
    SessionBudgetTracker,
    build_session_ledger,
    create_verified_session_backup,
    evaluate_task_resume_eligibility,
    is_forbidden_backup_path,
    load_session_lifecycle_config,
    restore_session_backup,
    verify_session_backup,
)

from gateway_bridge.demo_worker import probe_gateway_healthz, run_single_demo_cycle  # noqa: E402
from gateway_bridge.opencode_client import OpenCodeGatewayClient  # noqa: E402
from gateway_bridge.server import GatewayServerConfig, create_gateway_server  # noqa: E402


def _make_ckpt(
    *,
    task_id: str,
    idem_key: str,
    attempt: int = 1,
    lease_id: str = "lease-1",
    lease_gen: int = 1,
    step_index: int = 0,
    max_steps: int = 5,
    status: str = "paused",
    classification: str | None = "time_limit_reached",
    executed_keys: list[str] | None = None,
) -> TaskCheckpoint:
    now = time.time()
    return TaskCheckpoint(
        schema_version="1.0",
        task_id=task_id,
        workflow_id=f"wf-{task_id}",
        idempotency_key=idem_key,
        attempt=attempt,
        lease_id=lease_id,
        lease_generation=lease_gen,
        step_index=step_index,
        max_steps=max_steps,
        status=status,
        current_url="https://example.com/step?token=must_be_redacted",
        last_action="wait",
        classification=classification,
        reason="checkpoint preventivo",
        started_at_epoch=now - 10,
        updated_at_epoch=now,
        elapsed_seconds=10.0,
        executed_action_keys=list(executed_keys or []),
        metadata={"api_key": "secret-should-redact"},
    )


def _generate_self_signed_cert(cert_path: Path, key_path: Path) -> bool:
    proc = subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key_path),
            "-out",
            str(cert_path),
            "-days",
            "1",
            "-subj",
            "/CN=127.0.0.1",
            "-addext",
            "subjectAltName=IP:127.0.0.1,DNS:localhost",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode == 0


class TestSessionLifecycleConfigAndBudget(unittest.TestCase):
    def test_lifecycle_config_preserves_kaggle_safety_locks(self) -> None:
        cfg_path = ROOT / "config" / "session_lifecycle.config.json"
        cfg = load_session_lifecycle_config(cfg_path)
        self.assertFalse(cfg["target_notebook"]["enable_internet"])
        self.assertFalse(cfg["target_notebook"]["enable_gpu"])
        self.assertFalse(cfg["target_notebook"]["allow_create_new_notebook"])
        self.assertFalse(cfg["kaggle_platform_limitations"]["background_cron_guaranteed"])
        self.assertFalse(cfg["kaggle_platform_limitations"]["direct_database_access_allowed"])
        self.assertEqual(cfg["session_budget"]["max_session_seconds"], 32400)
        self.assertEqual(cfg["session_budget"]["preventive_checkpoint_seconds"], 25200)

    def test_budget_tracker_9h_7h_transitions(self) -> None:
        tracker = SessionBudgetTracker("sess-01", SessionBudgetConfig(), started_monotonic=1000.0)
        s_active = tracker.evaluate(now_monotonic=1000.0 + 3600.0)
        self.assertEqual(s_active.state, "active")
        self.assertFalse(s_active.checkpoint_due)
        self.assertFalse(s_active.shutdown_imminent)
        self.assertFalse(s_active.expired)

        s_7h = tracker.evaluate(now_monotonic=1000.0 + 25200.0)
        self.assertEqual(s_7h.state, "checkpoint_due")
        self.assertTrue(s_7h.checkpoint_due)
        self.assertFalse(s_7h.shutdown_imminent)

        s_margin = tracker.evaluate(now_monotonic=1000.0 + 31500.0)
        self.assertEqual(s_margin.state, "shutdown_imminent")
        self.assertTrue(s_margin.checkpoint_due)
        self.assertTrue(s_margin.shutdown_imminent)
        self.assertFalse(s_margin.expired)

        s_exp = tracker.evaluate(now_monotonic=1000.0 + 32400.0)
        self.assertEqual(s_exp.state, "expired")
        self.assertTrue(s_exp.expired)

        with self.assertRaises(ValueError):
            SessionBudgetConfig(max_session_seconds=100, preventive_checkpoint_seconds=100)


class TestSessionBackupSecurityAndRestore(unittest.TestCase):
    def _populate_session(self, root: Path) -> CheckpointStore:
        store = CheckpointStore(root / "checkpoints", root / "artifacts")
        store.save(
            _make_ckpt(
                task_id="task-done",
                idem_key="idem-done",
                attempt=1,
                lease_id="l-done",
                step_index=2,
                status="completed",
                classification="ok",
                executed_keys=["idem-done:step:0", "idem-done:step:1"],
            )
        )
        store.save(
            _make_ckpt(
                task_id="task-paused",
                idem_key="idem-paused",
                attempt=2,
                lease_id="l-paused",
                lease_gen=2,
                step_index=3,
                status="paused",
                classification="time_limit_reached",
                executed_keys=["idem-paused:step:0", "idem-paused:step:1", "idem-paused:step:2"],
            )
        )
        store.save(
            _make_ckpt(
                task_id="task-recon",
                idem_key="idem-recon",
                status="blocked",
                classification="needs_reconciliation",
            )
        )
        store.save(
            _make_ckpt(
                task_id="task-auth",
                idem_key="idem-auth",
                status="blocked",
                classification="blocked_authorization",
            )
        )
        # Artefato, memória episódica e logs (com segredo que deve ser redigido)
        (root / "artifacts").mkdir(parents=True, exist_ok=True)
        (root / "artifacts" / "evidence.txt").write_text("ok artifact\n", encoding="utf-8")
        (root / "memory").mkdir(parents=True, exist_ok=True)
        (root / "memory" / "2026-12-30-episodio.md").write_text(
            "# Episodio\nManter token=segredo_em_texto_plano fora do backup.\n", encoding="utf-8"
        )
        (root / "logs").mkdir(parents=True, exist_ok=True)
        (root / "logs" / "worker.log").write_text(
            "INFO start\nDEBUG header Authorization: Bearer super_secret_token_value\n", encoding="utf-8"
        )
        # Arquivos proibidos que JAMAIS podem entrar no backup
        (root / "logs" / ".env").write_text("KW_GATEWAY_WORKER_TOKEN=should_never_backup\n", encoding="utf-8")
        (root / "logs" / "kaggle.json").write_text('{"username":"x","key":"y"}', encoding="utf-8")
        (root / "artifacts" / "private.key").write_text("PRIVATE KEY DATA", encoding="utf-8")
        (root / "artifacts" / "session_cookies.json").write_text('{"cookie":"abc"}', encoding="utf-8")
        prof = root / "artifacts" / "chromium_profile"
        prof.mkdir(parents=True, exist_ok=True)
        (prof / "History").write_text("browser history", encoding="utf-8")
        return store

    def test_backup_excludes_secrets_redacts_logs_and_restores_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "session_1"
            backups = base / "backups"
            dst = base / "session_2"
            self._populate_session(src)

            tracker = SessionBudgetTracker("sess-1", SessionBudgetConfig(), started_monotonic=0.0)
            snap = tracker.evaluate(now_monotonic=25200.0)
            created = create_verified_session_backup(
                session_id="sess-1",
                source_root=src,
                backup_dir=backups,
                budget_snapshot=snap,
                notes="checkpoint 7h Authorization: Bearer note_secret_xyz",
            )
            self.assertTrue(created["ok"])
            self.assertGreaterEqual(created["skipped_forbidden_count"], 5)

            verified = verify_session_backup(created["archive_path"], created["manifest_path"])
            self.assertTrue(verified["valid"])
            self.assertEqual(verified["ledger_summary"]["completed_task_keys"], ["idem-done"])
            self.assertEqual(verified["ledger_summary"]["needs_reconciliation_tasks"], ["task-recon"])
            self.assertEqual(verified["ledger_summary"]["blocked_authorization_tasks"], ["task-auth"])

            manifest_text = Path(created["manifest_path"]).read_text(encoding="utf-8")
            self.assertNotIn("note_secret_xyz", manifest_text)
            self.assertNotIn("should_never_backup", manifest_text)

            restored = restore_session_backup(created["archive_path"], dst, created["manifest_path"])
            self.assertTrue(restored["ok"])
            self.assertFalse(restored["reused_live_session"])
            self.assertEqual(restored["checkpoints_merged"], 4)

            # Arquivos proibidos ausentes no destino
            self.assertFalse((dst / "logs" / ".env").exists())
            self.assertFalse((dst / "logs" / "kaggle.json").exists())
            self.assertFalse((dst / "artifacts" / "private.key").exists())
            self.assertFalse((dst / "artifacts" / "session_cookies.json").exists())
            self.assertFalse((dst / "artifacts" / "chromium_profile").exists())

            # Segredos em logs e memória foram redigidos
            log_text = (dst / "logs" / "worker.log").read_text(encoding="utf-8")
            self.assertNotIn("super_secret_token_value", log_text)
            self.assertIn("Bearer [REDACTED]", log_text)
            mem_text = (dst / "memory" / "2026-12-30-episodio.md").read_text(encoding="utf-8")
            self.assertNotIn("segredo_em_texto_plano", mem_text)

            # Ledger de retomada protege contra duplicação e bloqueios
            ledger = restored["ledger"]
            d_done = evaluate_task_resume_eligibility(ledger, task_id="task-done", idempotency_key="idem-done")
            self.assertEqual(d_done["decision"], "skip_already_completed")
            self.assertFalse(d_done["allow_execution"])

            d_recon = evaluate_task_resume_eligibility(ledger, task_id="task-recon", idempotency_key="idem-recon")
            self.assertEqual(d_recon["decision"], "block_needs_reconciliation")
            self.assertFalse(d_recon["allow_execution"])

            d_auth = evaluate_task_resume_eligibility(ledger, task_id="task-auth", idempotency_key="idem-auth")
            self.assertEqual(d_auth["decision"], "block_authorization_required")
            self.assertFalse(d_auth["allow_execution"])

            d_paused = evaluate_task_resume_eligibility(ledger, task_id="task-paused", idempotency_key="idem-paused")
            self.assertEqual(d_paused["decision"], "allow_resume_from_checkpoint")
            self.assertTrue(d_paused["allow_execution"])
            self.assertEqual(d_paused["previous_step_index"], 3)

            d_new = evaluate_task_resume_eligibility(ledger, task_id="task-new", idempotency_key="idem-new")
            self.assertEqual(d_new["decision"], "allow_new_task")
            self.assertTrue(d_new["allow_execution"])

    def test_restore_never_overwrites_newer_checkpoint_monotonic_merge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src_old = base / "old"
            backups = base / "backups"
            dst_newer = base / "newer"

            old_store = CheckpointStore(src_old / "checkpoints", src_old / "artifacts")
            old_store.save(_make_ckpt(task_id="task-x", idem_key="idem-x", attempt=1, lease_id="l1", step_index=1))
            created = create_verified_session_backup(session_id="old", source_root=src_old, backup_dir=backups)

            new_store = CheckpointStore(dst_newer / "checkpoints", dst_newer / "artifacts")
            new_store.save(_make_ckpt(task_id="task-x", idem_key="idem-x", attempt=2, lease_id="l2", lease_gen=2, step_index=4))

            restored = restore_session_backup(created["archive_path"], dst_newer, created["manifest_path"])
            self.assertEqual(restored["checkpoints_skipped_stale"], 1)
            self.assertEqual(restored["checkpoints_merged"], 0)
            after = new_store.load_latest("task-x")
            self.assertEqual(after.attempt, 2)
            self.assertEqual(after.step_index, 4)

    def test_verify_rejects_tamper_traversal_and_symlinks(self) -> None:
        self.assertTrue(is_forbidden_backup_path("logs/.env"))
        self.assertTrue(is_forbidden_backup_path("artifacts/chromium_profile/Default/Login Data"))
        self.assertFalse(is_forbidden_backup_path("memory/2026-12-30-note.md"))

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bad_tar = base / "evil.tar.gz"
            bad_manifest = base / "evil.manifest.json"
            payload = b"hello"
            sha = hashlib.sha256(payload).hexdigest()
            with tarfile.open(bad_tar, "w:gz") as tar:
                ti = tarfile.TarInfo(name="../escape.txt")
                ti.size = len(payload)
                tar.addfile(ti, io.BytesIO(payload))
            arch_sha = hashlib.sha256(bad_tar.read_bytes()).hexdigest()
            bad_manifest.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "session_id": "evil",
                        "archive_sha256": arch_sha,
                        "files": [{"archive_path": "../escape.txt", "category": "logs", "size_bytes": 5, "sha256": sha}],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(BackupIntegrityError):
                verify_session_backup(bad_tar, bad_manifest)

            # Adulteração de 1 byte no arquivo
            src = base / "s1"
            (src / "logs").mkdir(parents=True)
            (src / "logs" / "a.log").write_text("ok", encoding="utf-8")
            created = create_verified_session_backup(session_id="s1", source_root=src, backup_dir=base / "bk")
            arch_path = Path(created["archive_path"])
            arch_path.write_bytes(arch_path.read_bytes() + b"\x00")
            with self.assertRaises(BackupIntegrityError):
                verify_session_backup(arch_path, created["manifest_path"])

            # Symlink membro bloqueado
            sym_tar = base / "sym.tar.gz"
            sym_manifest = base / "sym.manifest.json"
            with tarfile.open(sym_tar, "w:gz") as tar:
                ti = tarfile.TarInfo(name="logs/link.txt")
                ti.type = tarfile.SYMTYPE
                ti.linkname = "/etc/passwd"
                tar.addfile(ti)
            sym_manifest.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "session_id": "sym",
                        "archive_sha256": hashlib.sha256(sym_tar.read_bytes()).hexdigest(),
                        "files": [],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(BackupIntegrityError):
                verify_session_backup(sym_tar, sym_manifest)

    def test_end_to_end_gateway_session_interrupt_backup_and_resume_no_duplication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cert = base / "cert.pem"
            key = base / "key.pem"
            if not _generate_self_signed_cert(cert, key):
                self.skipTest("openssl indisponível para certificado TLS de teste.")

            opencode_tok = "opencode-session-test-token-1234"
            worker_tok = "worker-session-test-token-56789"
            db_path = str(base / "gw.sqlite3")
            ctx = ssl.create_default_context(cafile=str(cert))

            def _start_gw():
                srv, store = create_gateway_server(
                    GatewayServerConfig(
                        host="127.0.0.1",
                        port=0,
                        opencode_token=opencode_tok,
                        worker_token=worker_tok,
                        certfile=str(cert),
                        keyfile=str(key),
                        db_path=db_path,
                        lease_ttl_seconds=1.0,
                    )
                )
                _, port = srv.server_address[:2]
                thr = threading.Thread(target=srv.serve_forever, daemon=True)
                thr.start()
                return f"https://127.0.0.1:{port}", srv, store, thr

            def _stop_gw(srv, store, thr):
                srv.shutdown()
                srv.server_close()
                thr.join(timeout=2.0)
                if hasattr(store, "close"):
                    store.close()

            s1_root = base / "kaggle_sess_1"
            s2_root = base / "kaggle_sess_2"
            bk_dir = base / "kaggle_backups"

            # Sessão 1: OpenCode envia 2 tarefas; Worker conclui task_1, inicia task_2, gera backup 7h e sai.
            url1, srv1, st1, thr1 = _start_gw()
            try:
                probe_ok = probe_gateway_healthz(url1, ssl_context=ctx, timeout_seconds=5)
                self.assertTrue(probe_ok["ok"])

                oc1 = OpenCodeGatewayClient(
                    base_url=url1,
                    token_handle=SecretHandle("OPENCODE_GATEWAY_TOKEN", lambda: opencode_tok),
                    ssl_context=ctx,
                )
                _, sub1 = oc1.submit_demo_task(
                    {
                        "workflow_id": "wf-k1",
                        "idempotency_key": "idem-k1",
                        "task_kind": "demo_noop",
                        "instruction": "Validar sessao Kaggle 1.",
                        "allowed_domains": ["example.com"],
                        "max_steps": 2,
                        "max_duration_seconds": 30,
                        "requested_by": "opencode",
                    }
                )
                task1_id = sub1["task"]["task_id"]
                outcome1 = run_single_demo_cycle(
                    gateway_base_url=url1,
                    worker_id="kaggle-sess-1",
                    worker_token_handle=SecretHandle("KW_GATEWAY_WORKER_TOKEN", lambda: worker_tok),
                    checkpoint_dir=s1_root / "checkpoints",
                    claim_idempotency_key="claim-k1",
                    ssl_context=ctx,
                )
                self.assertIsNotNone(outcome1)
                self.assertEqual(outcome1.status, "completed")

                # Garante layout esperado pelo backup (checkpoints/<task_id>/latest.json)
                (s1_root / "memory").mkdir(parents=True, exist_ok=True)
                (s1_root / "memory" / "episodio_s1.md").write_text("# Sessao 1 concluida\n", encoding="utf-8")

                # Simula checkpoint preventivo de 7h
                tracker = SessionBudgetTracker("sess-1", SessionBudgetConfig(), started_monotonic=0.0)
                snap7h = tracker.evaluate(now_monotonic=25200.0)
                self.assertTrue(snap7h.checkpoint_due)
                backup = create_verified_session_backup(
                    session_id="sess-1",
                    source_root=s1_root,
                    backup_dir=bk_dir,
                    budget_snapshot=snap7h,
                )
                self.assertTrue(backup["ok"])
            finally:
                _stop_gw(srv1, st1, thr1)

            # Diagnóstico claro quando Gateway está indisponível
            probe_down = probe_gateway_healthz(url1, ssl_context=ctx, timeout_seconds=2)
            self.assertFalse(probe_down["ok"])
            self.assertEqual(probe_down["error_code"], "tunnel_unreachable_or_url_changed")

            # Sessão 2 limpa restaura o backup verificado e verifica deduplicação da task_1
            restored = restore_session_backup(backup["archive_path"], s2_root, backup["manifest_path"])
            self.assertTrue(restored["ok"])
            self.assertTrue((s2_root / "memory" / "episodio_s1.md").is_file())
            dedup = evaluate_task_resume_eligibility(restored["ledger"], task_id=task1_id, idempotency_key="idem-k1")
            self.assertEqual(dedup["decision"], "skip_already_completed")
            self.assertFalse(dedup["allow_execution"])

            # Gateway reiniciado preserva status completed e recusa reexecução duplicada
            url2, srv2, st2, thr2 = _start_gw()
            try:
                oc2 = OpenCodeGatewayClient(
                    base_url=url2,
                    token_handle=SecretHandle("OPENCODE_GATEWAY_TOKEN", lambda: opencode_tok),
                    ssl_context=ctx,
                )
                status1 = oc2.get_task_status(task1_id)["task"]
                self.assertEqual(status1["status"], "completed")
                outcome_none = run_single_demo_cycle(
                    gateway_base_url=url2,
                    worker_id="kaggle-sess-2",
                    worker_token_handle=SecretHandle("KW_GATEWAY_WORKER_TOKEN", lambda: worker_tok),
                    checkpoint_dir=s2_root / "checkpoints",
                    claim_idempotency_key="claim-k2",
                    ssl_context=ctx,
                )
                self.assertIsNone(outcome_none)
            finally:
                _stop_gw(srv2, st2, thr2)

    def test_helper_cli_lifecycle_and_probe_missing_url(self) -> None:
        helper = ROOT / "scripts" / "kaggle_session_helper.py"
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "s1"
            bk = base / "bk"
            dst = base / "s2"
            self._populate_session(src)

            p_st = subprocess.run(
                [sys.executable, str(helper), "status", "--session-id", "s1", "--session-root", str(src), "--elapsed-seconds", "25200"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_st.returncode, 0, p_st.stderr)
            st_json = json.loads(p_st.stdout)
            self.assertEqual(st_json["budget_snapshot"]["state"], "checkpoint_due")

            p_bk = subprocess.run(
                [sys.executable, str(helper), "backup", "--session-id", "s1", "--session-root", str(src), "--backup-dir", str(bk)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_bk.returncode, 0, p_bk.stderr)
            bk_json = json.loads(p_bk.stdout)

            p_vr = subprocess.run(
                [sys.executable, str(helper), "verify", "--archive", bk_json["archive_path"]],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_vr.returncode, 0, p_vr.stderr)

            p_rs = subprocess.run(
                [sys.executable, str(helper), "restore", "--archive", bk_json["archive_path"], "--target-root", str(dst)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_rs.returncode, 0, p_rs.stderr)

            p_cr = subprocess.run(
                [sys.executable, str(helper), "check-resume", "--session-root", str(dst), "--task-id", "task-done", "--idempotency-key", "idem-done"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_cr.returncode, 2)
            self.assertEqual(json.loads(p_cr.stdout)["decision"], "skip_already_completed")

            env_clean = {k: v for k, v in os.environ.items() if k != "KW_GATEWAY_BASE_URL"}
            p_pg = subprocess.run(
                [sys.executable, str(helper), "probe-gateway"],
                env=env_clean,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_pg.returncode, 1)
            self.assertEqual(json.loads(p_pg.stdout)["error_code"], "gateway_url_missing")

    def test_start_session_idempotent_maybe_backup_clock_archive_and_forged_wrapper_redaction(self) -> None:
        helper = ROOT / "scripts" / "kaggle_session_helper.py"
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "s1"
            bk = base / "bk"
            dst = base / "s2"
            self._populate_session(src)

            # JSON forjado com payload_sha256 invalido e segredo embutido deve ser redigido no backup.
            (src / "logs" / "forged.json").write_text(
                json.dumps(
                    {
                        "payload_sha256": "deadbeef",
                        "checkpoint": {"note": "token=forged_secret_12345"},
                    }
                ),
                encoding="utf-8",
            )

            # start-session grava relogio local e confirma owner oficial
            p_init = subprocess.run(
                [sys.executable, str(helper), "start-session", "--session-id", "sess-audit", "--session-root", str(src)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_init.returncode, 0, p_init.stderr)
            self.assertFalse(json.loads(p_init.stdout)["already_started"])

            # start-session repetido eh idempotente
            p_init2 = subprocess.run(
                [sys.executable, str(helper), "start-session", "--session-id", "sess-audit", "--session-root", str(src)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_init2.returncode, 0, p_init2.stderr)
            self.assertTrue(json.loads(p_init2.stdout)["already_started"])

            # status sem --elapsed-seconds usa relogio persistido e confirma claudiorobertomelo
            p_st = subprocess.run(
                [sys.executable, str(helper), "status", "--session-id", "sess-audit", "--session-root", str(src)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_st.returncode, 0, p_st.stderr)
            st_data = json.loads(p_st.stdout)
            self.assertEqual(st_data["elapsed_source"], "persisted_session_clock")
            self.assertEqual(st_data["target_notebook"]["manifest_kernel_id"], "claudiorobertomelo/notebook47bff6217d")
            self.assertEqual(st_data["target_notebook"]["owner_confirmation_status"], "confirmed_by_founder")

            # maybe-backup antes de 7h nao dispara
            p_mb_early = subprocess.run(
                [sys.executable, str(helper), "maybe-backup", "--session-id", "sess-audit", "--session-root", str(src), "--backup-dir", str(bk)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_mb_early.returncode, 0, p_mb_early.stderr)
            self.assertFalse(json.loads(p_mb_early.stdout)["triggered"])

            # maybe-backup em >= 7h dispara e verifica backup
            p_mb_due = subprocess.run(
                [
                    sys.executable,
                    str(helper),
                    "maybe-backup",
                    "--session-id",
                    "sess-audit",
                    "--session-root",
                    str(src),
                    "--backup-dir",
                    str(bk),
                    "--elapsed-seconds",
                    "25200",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_mb_due.returncode, 0, p_mb_due.stderr)
            mb_due_json = json.loads(p_mb_due.stdout)
            self.assertTrue(mb_due_json["triggered"])
            self.assertTrue(mb_due_json["verified"])

            # maybe-backup repetido em >= 7h nao duplica backup sem --force
            p_mb_dup = subprocess.run(
                [
                    sys.executable,
                    str(helper),
                    "maybe-backup",
                    "--session-id",
                    "sess-audit",
                    "--session-root",
                    str(src),
                    "--backup-dir",
                    str(bk),
                    "--elapsed-seconds",
                    "25500",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_mb_dup.returncode, 0, p_mb_dup.stderr)
            dup_json = json.loads(p_mb_dup.stdout)
            self.assertFalse(dup_json["triggered"])
            self.assertEqual(dup_json["reason"], "preventive_backup_already_completed")

            # restore arquiva o relogio antigo em previous_session_clock.json e redige JSON forjado
            p_rs = subprocess.run(
                [
                    sys.executable,
                    str(helper),
                    "restore",
                    "--archive",
                    mb_due_json["backup"]["archive_path"],
                    "--target-root",
                    str(dst),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_rs.returncode, 0, p_rs.stderr)
            self.assertFalse((dst / "session_state" / "session_clock.json").exists())
            self.assertTrue((dst / "session_state" / "previous_session_clock.json").is_file())
            forged_restored = (dst / "logs" / "forged.json").read_text(encoding="utf-8")
            self.assertNotIn("forged_secret_12345", forged_restored)

    def test_session_clock_identity_fail_closed_guards_rev17(self) -> None:
        helper = ROOT / "scripts" / "kaggle_session_helper.py"
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "s1"
            bk = base / "bk"
            dst = base / "s2"
            self._populate_session(src)
            clock_path = src / "session_state" / "session_clock.json"

            def _snapshot_tree(root_dir: Path) -> dict[str, str]:
                if not root_dir.exists():
                    return {}
                return {
                    str(p.relative_to(root_dir)): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in sorted(root_dir.rglob("*"))
                    if p.is_file()
                }

            # 1. Inicio normal da sessao A.
            p_start_a = subprocess.run(
                [sys.executable, str(helper), "start-session", "--session-id", "sess-A", "--session-root", str(src)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_start_a.returncode, 0, p_start_a.stderr)
            start_a_json = json.loads(p_start_a.stdout)
            self.assertTrue(start_a_json["ok"])
            self.assertFalse(start_a_json["already_started"])
            self.assertFalse(start_a_json["reset_performed"])
            self.assertEqual(start_a_json["clock"]["session_id"], "sess-A")

            # Snapshot completo de relogio, checkpoints, memoria, logs e backups.
            snap_src_before = _snapshot_tree(src)
            snap_bk_before = _snapshot_tree(bk)
            clock_bytes_before = clock_path.read_bytes()

            # 2 & 3. Tentativa de iniciar sessao B sem --reset eh rejeitada em modo fail-closed.
            p_start_b_fail = subprocess.run(
                [sys.executable, str(helper), "start-session", "--session-id", "sess-B", "--session-root", str(src)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_start_b_fail.returncode, 1)
            err_start_b = json.loads(p_start_b_fail.stdout)
            self.assertFalse(err_start_b["ok"])
            self.assertEqual(err_start_b["error_code"], "session_clock_identity_mismatch")
            self.assertEqual(err_start_b["clock_session_id"], "sess-A")
            self.assertEqual(err_start_b["requested_session_id"], "sess-B")

            # 5. Rejeicao de status com identidade divergente (mesmo com --elapsed-seconds).
            p_st_b = subprocess.run(
                [
                    sys.executable,
                    str(helper),
                    "status",
                    "--session-id",
                    "sess-B",
                    "--session-root",
                    str(src),
                    "--elapsed-seconds",
                    "25200",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_st_b.returncode, 1)
            err_st_b = json.loads(p_st_b.stdout)
            self.assertFalse(err_st_b["ok"])
            self.assertEqual(err_st_b["error_code"], "session_clock_identity_mismatch")

            # 6. Rejeicao de maybe-backup (e backup direto) com identidade divergente.
            p_mb_b = subprocess.run(
                [
                    sys.executable,
                    str(helper),
                    "maybe-backup",
                    "--session-id",
                    "sess-B",
                    "--session-root",
                    str(src),
                    "--backup-dir",
                    str(bk),
                    "--elapsed-seconds",
                    "25200",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_mb_b.returncode, 1)
            err_mb_b = json.loads(p_mb_b.stdout)
            self.assertFalse(err_mb_b["ok"])
            self.assertEqual(err_mb_b["error_code"], "session_clock_identity_mismatch")

            p_bk_b = subprocess.run(
                [
                    sys.executable,
                    str(helper),
                    "backup",
                    "--session-id",
                    "sess-B",
                    "--session-root",
                    str(src),
                    "--backup-dir",
                    str(bk),
                    "--elapsed-seconds",
                    "25200",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_bk_b.returncode, 1)
            err_bk_b = json.loads(p_bk_b.stdout)
            self.assertFalse(err_bk_b["ok"])
            self.assertEqual(err_bk_b["error_code"], "session_clock_identity_mismatch")

            # 7. Nenhuma operacao rejeitada modificou relogio, checkpoints, ledger ou backups.
            self.assertEqual(clock_path.read_bytes(), clock_bytes_before)
            self.assertEqual(_snapshot_tree(src), snap_src_before)
            self.assertEqual(_snapshot_tree(bk), snap_bk_before)

            # 8. Continuidade normal quando o identificador coincide com sess-A.
            p_st_a = subprocess.run(
                [sys.executable, str(helper), "status", "--session-id", "sess-A", "--session-root", str(src)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_st_a.returncode, 0, p_st_a.stderr)
            self.assertEqual(json.loads(p_st_a.stdout)["elapsed_source"], "persisted_session_clock")

            p_mb_a = subprocess.run(
                [
                    sys.executable,
                    str(helper),
                    "maybe-backup",
                    "--session-id",
                    "sess-A",
                    "--session-root",
                    str(src),
                    "--backup-dir",
                    str(bk),
                    "--elapsed-seconds",
                    "25200",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_mb_a.returncode, 0, p_mb_a.stderr)
            mb_a_json = json.loads(p_mb_a.stdout)
            self.assertTrue(mb_a_json["triggered"])
            self.assertTrue(mb_a_json["verified"])

            # 9 & 10. Restauracao, checkpoints e protecao contra duplicacao preservados.
            p_rs = subprocess.run(
                [
                    sys.executable,
                    str(helper),
                    "restore",
                    "--archive",
                    mb_a_json["backup"]["archive_path"],
                    "--target-root",
                    str(dst),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_rs.returncode, 0, p_rs.stderr)
            rs_json = json.loads(p_rs.stdout)
            self.assertEqual(rs_json["checkpoints_merged"], 4)
            self.assertFalse((dst / "session_state" / "session_clock.json").exists())
            self.assertTrue((dst / "session_state" / "previous_session_clock.json").is_file())

            p_cr_done = subprocess.run(
                [
                    sys.executable,
                    str(helper),
                    "check-resume",
                    "--session-root",
                    str(dst),
                    "--task-id",
                    "task-done",
                    "--idempotency-key",
                    "idem-done",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_cr_done.returncode, 2)
            self.assertEqual(json.loads(p_cr_done.stdout)["decision"], "skip_already_completed")

            # 4. Reinicializacao para sess-B somente com --reset explicito (preservando checkpoints e backups).
            snap_ckpt_before_reset = _snapshot_tree(src / "checkpoints")
            snap_bk_before_reset = _snapshot_tree(bk)
            p_reset_b = subprocess.run(
                [
                    sys.executable,
                    str(helper),
                    "start-session",
                    "--session-id",
                    "sess-B",
                    "--session-root",
                    str(src),
                    "--reset",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_reset_b.returncode, 0, p_reset_b.stderr)
            reset_json = json.loads(p_reset_b.stdout)
            self.assertTrue(reset_json["ok"])
            self.assertFalse(reset_json["already_started"])
            self.assertTrue(reset_json["reset_performed"])
            self.assertEqual(reset_json["previous_session_id"], "sess-A")
            self.assertEqual(reset_json["clock"]["session_id"], "sess-B")
            self.assertEqual(_snapshot_tree(src / "checkpoints"), snap_ckpt_before_reset)
            self.assertEqual(_snapshot_tree(bk), snap_bk_before_reset)

            # Apos reset explicito, sess-A passa a ser rejeitada e sess-B funciona.
            p_st_a_old = subprocess.run(
                [sys.executable, str(helper), "status", "--session-id", "sess-A", "--session-root", str(src)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_st_a_old.returncode, 1)
            self.assertEqual(json.loads(p_st_a_old.stdout)["error_code"], "session_clock_identity_mismatch")

            p_st_b_ok = subprocess.run(
                [sys.executable, str(helper), "status", "--session-id", "sess-B", "--session-root", str(src)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_st_b_ok.returncode, 0, p_st_b_ok.stderr)
            self.assertEqual(json.loads(p_st_b_ok.stdout)["budget_snapshot"]["session_id"], "sess-B")

    def test_corrupt_session_clock_fails_closed_until_explicit_reset(self) -> None:
        helper = ROOT / "scripts" / "kaggle_session_helper.py"
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "s_corrupt"
            bk = base / "bk"
            clock_path = src / "session_state" / "session_clock.json"
            clock_path.parent.mkdir(parents=True, exist_ok=True)
            clock_path.write_text("{invalid json", encoding="utf-8")

            for cmd in (
                ["start-session", "--session-id", "s1", "--session-root", str(src)],
                ["status", "--session-id", "s1", "--session-root", str(src)],
                ["maybe-backup", "--session-id", "s1", "--session-root", str(src), "--backup-dir", str(bk)],
                ["backup", "--session-id", "s1", "--session-root", str(src), "--backup-dir", str(bk)],
            ):
                proc = subprocess.run([sys.executable, str(helper), *cmd], capture_output=True, text=True, check=False)
                self.assertEqual(proc.returncode, 1, cmd)
                self.assertFalse(json.loads(proc.stdout)["ok"])
                self.assertEqual(clock_path.read_text(encoding="utf-8"), "{invalid json")
            self.assertFalse(bk.exists())

            p_reset = subprocess.run(
                [sys.executable, str(helper), "start-session", "--session-id", "s1", "--session-root", str(src), "--reset"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_reset.returncode, 0, p_reset.stderr)
            self.assertTrue(json.loads(p_reset.stdout)["reset_performed"])
            self.assertEqual(json.loads(clock_path.read_text(encoding="utf-8"))["session_id"], "s1")


if __name__ == "__main__":
    unittest.main()
