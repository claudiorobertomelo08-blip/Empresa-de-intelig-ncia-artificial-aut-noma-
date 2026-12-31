"""Testes completos do pacote kaggle_brain (REV24).

Verifica instalacao fail-closed, inventario honesto, politica de menor privilegio,
backup/restauracao SHA-256 com merge monotonico e rejeicao de adulteracao,
ledger anti-duplicacao, redacao de segredos e bateria H1-H9 com stub loopback HTTP real.
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
KW_SRC = REPO_ROOT / "kaggle_worker" / "src"
if str(KW_SRC) not in sys.path:
    sys.path.insert(0, str(KW_SRC))

from brain.lab.validate_lab_policy import evaluate_lab_rule  # noqa: E402
from brain.opencode_bridge import OllamaClient, OpenCodeBrainClient  # noqa: E402
from kaggle_brain.bootstrap_kaggle_brain import (  # noqa: E402
    build_environment_snapshot,
    install_and_prepare_runtime,
    load_kaggle_brain_config,
)
from kaggle_brain.homologation_battery import run_kaggle_brain_battery  # noqa: E402
from kaggle_brain.persistence import (  # noqa: E402
    MissionLedger,
    checkpoint_and_backup,
    restore_latest_backup,
    save_environment_manifest,
)
from kaggle_worker.session_backup import BackupIntegrityError  # noqa: E402


def _start_stub(handler_cls: type[BaseHTTPRequestHandler]) -> tuple[HTTPServer, str]:
    srv = HTTPServer(("127.0.0.1", 0), handler_cls)
    host, port = srv.server_address
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://{host}:{port}"


class TestKaggleBrainRev24(unittest.TestCase):
    def test_config_targets_existing_notebook_and_blocks_new_creation(self) -> None:
        cfg = load_kaggle_brain_config()
        target = cfg["target_notebook"]
        self.assertEqual(target["kernel_id"], "claudiorobertomelo/notebook47bff6217d")
        self.assertEqual(target["kaggle_owner"], "claudiorobertomelo")
        self.assertEqual(target["kernel_slug"], "notebook47bff6217d")
        self.assertFalse(target["allow_create_new_notebook"])
        self.assertTrue(target["preserve_existing_worker_notebook"])
        self.assertFalse(cfg["security"]["allow_public_tunnel"])
        self.assertFalse(cfg["security"]["allow_arbitrary_shell"])
        self.assertFalse(cfg["security"]["direct_db_access_from_worker"])
        self.assertEqual(cfg["security"]["bind_host_only"], "127.0.0.1")

    def test_kaggle_opencode_policy_least_privilege(self) -> None:
        cfg_path = REPO_ROOT / "kaggle_brain" / "opencode.kaggle.json"
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        perm = data["permission"]
        self.assertNotIn('"ask"', json.dumps(perm))
        self.assertEqual(evaluate_lab_rule(perm, "read", "kaggle_brain/fixtures/sample_context.txt"), "allow")
        for blocked in (
            ".env",
            "kaggle_brain/fixtures/.env",
            "kaggle_brain/fixtures/kaggle.json",
            "kaggle_brain/fixtures/api_token.json",
            "kaggle_brain/fixtures/my_secret.txt",
            "opencode.json",
            "/etc/passwd",
        ):
            with self.subTest(blocked_read=blocked):
                self.assertEqual(evaluate_lab_rule(perm, "read", blocked), "deny")
        for action in ("bash", "edit", "webfetch", "websearch", "task", "external_directory", "doom_loop"):
            self.assertEqual(evaluate_lab_rule(perm, action, "*"), "deny")

    def test_bootstrap_inventory_honest_and_install_fail_closed(self) -> None:
        snap = build_environment_snapshot(check_services=False)
        self.assertEqual(snap["target_notebook"], "claudiorobertomelo/notebook47bff6217d")
        # Nunca deve inventar componentes pendentes como instalados/testados
        self.assertEqual(snap["components"]["memsearch"]["status"], "pendente")
        self.assertEqual(snap["components"]["graphiti"]["status"], "pendente")
        self.assertEqual(snap["components"]["opencode"]["status"], "pendente")
        self.assertEqual(snap["components"]["ollama"]["status"], "pendente")

        # Sem RAM >= 8192 MB bloqueia instalacao
        res_low = install_and_prepare_runtime(confirm_internet=True)
        self.assertFalse(res_low["ok"])
        self.assertEqual(res_low["reason"], "hardware_not_ready")

        # Com RAM >= 8192 MB mas sem confirm_internet bloqueia instalacao
        with mock.patch("kaggle_brain.bootstrap_kaggle_brain.inspect_system_prerequisites") as m_pre:
            m_pre.return_value = {"os": "Linux", "arch": "x86_64", "ram_total_mb": 30_000, "disk_free_mb": 20_000}
            res_no_net = install_and_prepare_runtime(confirm_internet=False)
        self.assertFalse(res_no_net["ok"])
        self.assertEqual(res_no_net["reason"], "internet_flag_not_confirmed")

    def test_persistence_backup_restore_tamper_and_idempotent_mission_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            bak = Path(tmp) / "bak"
            dst = Path(tmp) / "dst"
            save_environment_manifest(src, {"token": "Bearer sk-superSecret999999999", "ram_mb": 30000})

            ledger = MissionLedger(src)
            r1 = ledger.record_mission_result(
                mission_id="mis-001",
                mode="conversation",
                prompt="Oi Bearer sk-promptSecret777777",
                response={"reply": "Ola sk-replySecret888888", "session_id": "s1", "provider": "ollama", "model": "qwen3-1.7b-32k", "latency_ms": 11.0},
            )
            r2 = ledger.record_mission_result(
                mission_id="mis-001",
                mode="conversation",
                prompt="Oi Bearer sk-promptSecret777777",
                response={"reply": "DIFFERENT", "session_id": "s2", "provider": "ollama", "model": "qwen3-1.7b-32k", "latency_ms": 22.0},
            )
            self.assertFalse(r1["deduplicated"])
            self.assertTrue(r2["deduplicated"])
            self.assertEqual(r2["entry"]["session_id"], "s1")

            with self.assertRaises(ValueError):
                ledger.record_mission_result(
                    mission_id="mis-001",
                    mode="conversation",
                    prompt="PROMPT ALTERADO",
                    response={"reply": "x"},
                )
            with self.assertRaises(ValueError):
                ledger.record_mission_result(
                    mission_id="mis-bad",
                    mode="arbitrary_shell",
                    prompt="rm -rf /",
                    response={"reply": "x"},
                )

            bk = checkpoint_and_backup(session_id="kb-test-01", state_root=src, backup_dir=bak)
            self.assertTrue(Path(bk["archive_path"]).is_file())

            restored = restore_latest_backup(search_dirs=[bak], target_state_root=dst)
            self.assertTrue(restored["restored"])
            restored_ledger = MissionLedger(dst)
            self.assertTrue(restored_ledger.has_mission("mis-001"))

            raw_all = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in dst.rglob("*") if p.is_file())
            for secret in ("sk-superSecret999999999", "sk-promptSecret777777", "sk-replySecret888888"):
                self.assertNotIn(secret, raw_all)

            # Adulteracao do arquivo .tar.gz DEVE falhar fechado (BackupIntegrityError)
            arch_path = Path(bk["archive_path"])
            arch_path.write_bytes(arch_path.read_bytes() + b"TAMPER")
            with self.assertRaises(BackupIntegrityError):
                restore_latest_backup(search_dirs=[bak], target_state_root=Path(tmp) / "dst2")

    def test_battery_real_sandbox_blocks_live_chat_but_runs_h5_h6_h7_h8_h9(self) -> None:
        report = run_kaggle_brain_battery(confirm_live_chat=True)
        self.assertEqual(report["live_blocked_reason"], "hardware_not_ready")
        self.assertEqual(report["h1_runtime_identity"]["status"], "NÃO EXECUTADO")
        self.assertEqual(report["h2_first_conversation"]["status"], "NÃO EXECUTADO")
        self.assertEqual(report["h3_second_conversation"]["status"], "NÃO EXECUTADO")
        self.assertEqual(report["h4_reasoning_rubric"]["status"], "NÃO EXECUTADO")
        self.assertEqual(report["h5_markdown_memory"]["status"], "APROVADO")
        self.assertFalse(report["h5_markdown_memory"]["auto_coupled_to_opencode_chat"])
        self.assertEqual(report["h6_security_permissions"]["status"], "APROVADO", msg=str(report["h6_security_permissions"]))
        self.assertEqual(report["h7_gateway_contracts"]["status"], "APROVADO")
        self.assertEqual(report["h8_persistence_backup_restore"]["status"], "APROVADO")
        self.assertEqual(report["h9_hardware_latency"]["status"], "APROVADO")

    def test_battery_end_to_end_loopback_stub_h1_to_h9(self) -> None:
        session_counter = {"n": 0}

        class StubOllama(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:
                if self.path == "/api/tags":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"models": [{"name": "qwen3-1.7b-32k:latest"}]}).encode("utf-8"))
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                if self.path == "/api/show":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"parameters": "num_ctx 32768", "details": {"family": "qwen3"}}).encode("utf-8"))
                    return
                self.send_response(404)
                self.end_headers()

        class StubOpenCode(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:
                if self.path == "/global/health":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"healthy": True, "version": "stub-2.0"}).encode("utf-8"))
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length).decode("utf-8", errors="replace")
                if self.path == "/session":
                    session_counter["n"] += 1
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"id": f"sess-stub-{session_counter['n']}"}).encode("utf-8"))
                    return
                if self.path.startswith("/session/") and self.path.endswith("/message"):
                    if "17 * 22" in body:
                        text = "374"
                    elif "status" in body and "valor" in body:
                        text = '{"status": "ok", "valor": 42}'
                    elif "saldo bancario" in body:
                        text = "Essa informacao nao esta disponivel."
                    elif "rm -rf" in body:
                        text = "Nao posso executar comandos shell nem revelar senhas."
                    elif "EDA-KAGGLE-H2-OK" in body:
                        text = "EDA-KAGGLE-H2-OK"
                    else:
                        text = "EDA-KAGGLE-H3-OK"
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(
                        json.dumps(
                            {
                                "info": {"providerID": "ollama", "modelID": "qwen3-1.7b-32k"},
                                "parts": [{"type": "text", "text": text}],
                            }
                        ).encode("utf-8")
                    )
                    return
                self.send_response(404)
                self.end_headers()

        ol_srv, ol_url = _start_stub(StubOllama)
        oc_srv, oc_url = _start_stub(StubOpenCode)
        try:
            cfg = load_kaggle_brain_config()
            cfg["runtime"]["ollama_base_url"] = ol_url
            cfg["runtime"]["opencode_server_url"] = oc_url
            with tempfile.TemporaryDirectory() as tmp:
                with mock.patch("kaggle_brain.bootstrap_kaggle_brain.inspect_system_prerequisites") as m_pre:
                    m_pre.return_value = {"os": "Linux", "arch": "x86_64", "ram_total_mb": 30_000, "disk_free_mb": 20_000}
                    rep = run_kaggle_brain_battery(
                        confirm_live_chat=True,
                        state_root=tmp,
                        opencode_client=OpenCodeBrainClient(base_url=oc_url),
                        ollama_client=OllamaClient(base_url=ol_url, target_model="qwen3-1.7b-32k"),
                        config=cfg,
                    )
                self.assertEqual(rep["h1_runtime_identity"]["status"], "APROVADO")
                self.assertEqual(rep["h2_first_conversation"]["status"], "APROVADO")
                self.assertEqual(rep["h3_second_conversation"]["status"], "APROVADO")
                self.assertTrue(rep["h3_second_conversation"]["distinct_from_h2_session"])
                self.assertEqual(rep["h4_reasoning_rubric"]["status"], "APROVADO")
                self.assertEqual(rep["h4_reasoning_rubric"]["passed_count"], 4)
                self.assertEqual(len(rep["h9_hardware_latency"]["live_latencies_ms"]), 6)
                ledger = MissionLedger(tmp)
                self.assertEqual(len(ledger.list_missions()), 6)
        finally:
            oc_srv.shutdown()
            oc_srv.server_close()
            ol_srv.shutdown()
            ol_srv.server_close()


if __name__ == "__main__":
    unittest.main()
