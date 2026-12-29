"""Testes de prontidão para execução real no Kaggle: probe HTTPS/TLS, notebook e Agent S3 seguro."""

from __future__ import annotations

import json
import secrets
import ssl
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from gateway_bridge.demo_worker import DEMO_PNG_1X1_BYTES, probe_gateway_healthz
from gateway_bridge.server import GatewayServerConfig, create_gateway_server
from kaggle_worker.agent_s3_adapter import (
    AgentS3InvalidResponseError,
    parse_agent_s3_response,
    validate_png_screenshot_bytes,
)
from kaggle_worker.allowlist_executor import ActionRejectedError, AllowlistExecutor
from kaggle_worker.config import load_allowlist_policy

REPO_ROOT = Path(__file__).resolve().parents[2]


def _generate_self_signed(cert_path: Path, key_path: Path) -> None:
    subprocess.run(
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
            "2",
            "-subj",
            "/CN=127.0.0.1",
            "-addext",
            "subjectAltName=IP:127.0.0.1,DNS:localhost",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


class TestLiveKaggleReadiness(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory(prefix="eda_live_ready_")
        cls.tmp_path = Path(cls._tmpdir.name)
        cls.cert_path = cls.tmp_path / "cert.pem"
        cls.key_path = cls.tmp_path / "key.pem"
        _generate_self_signed(cls.cert_path, cls.key_path)
        cls.client_ctx = ssl.create_default_context(cafile=str(cls.cert_path))

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmpdir.cleanup()

    def test_probe_gateway_healthz_succeeds_with_verified_tls(self) -> None:
        cfg = GatewayServerConfig(
            host="127.0.0.1",
            port=0,
            opencode_token=f"oc-{secrets.token_urlsafe(18)}",
            worker_token=f"wk-{secrets.token_urlsafe(18)}",
            certfile=str(self.cert_path),
            keyfile=str(self.key_path),
            db_path=str(self.tmp_path / "probe_ok.sqlite3"),
        )
        server, store = create_gateway_server(cfg)
        _, port = server.server_address[:2]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            res = probe_gateway_healthz(
                f"https://127.0.0.1:{port}/",
                ssl_context=self.client_ctx,
                timeout_seconds=5,
            )
            self.assertTrue(res["ok"])
            self.assertTrue(res["verify_tls"])
            self.assertEqual(res["status_code"], 200)
            self.assertEqual(res["service"], "eda-gateway-minimal")
            self.assertIsNone(res["error_code"])

            # Without trusting our self-signed CA, verification MUST fail closed.
            untrusted_res = probe_gateway_healthz(
                f"https://127.0.0.1:{port}",
                ssl_context=ssl.create_default_context(),
                timeout_seconds=5,
            )
            self.assertFalse(untrusted_res["ok"])
            self.assertEqual(untrusted_res["error_code"], "tls_verification_failed")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2.0)
            if hasattr(store, "close"):
                store.close()

    def test_probe_gateway_healthz_rejects_bad_urls_and_unverified_ctx(self) -> None:
        for bad_url in (
            "",
            "http://example.trycloudflare.com",
            "https://user:pass@example.trycloudflare.com",
            "https://example.trycloudflare.com?token=abc",
            "https://example.trycloudflare.com#frag",
            "postgresql://user:pass@db/main",
        ):
            res = probe_gateway_healthz(bad_url)
            self.assertFalse(res["ok"], f"Deveria rejeitar URL: {bad_url!r}")
            self.assertEqual(res["error_code"], "invalid_url")

        insecure_ctx = ssl.create_default_context()
        insecure_ctx.check_hostname = False
        insecure_ctx.verify_mode = ssl.CERT_NONE
        with self.assertRaises(ValueError):
            probe_gateway_healthz("https://127.0.0.1:8443", ssl_context=insecure_ctx)

    def test_probe_gateway_healthz_blocks_redirects_and_wrong_service(self) -> None:
        class _RedirectHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return None

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/healthz":
                    self.send_response(302)
                    self.send_header("Location", "https://evil.example.net/healthz")
                    self.end_headers()
                    return
                self.send_response(404)
                self.end_headers()

        class _WrongServiceHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return None

            def do_GET(self) -> None:  # noqa: N802
                body = json.dumps({"status": "ok", "service": "unrelated-app"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        for handler_cls, expected_code in (
            (_RedirectHandler, "redirect_blocked"),
            (_WrongServiceHandler, "unexpected_response"),
        ):
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(certfile=str(self.cert_path), keyfile=str(self.key_path))
            httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
            _, port = httpd.server_address[:2]
            thr = threading.Thread(target=httpd.serve_forever, daemon=True)
            thr.start()
            try:
                res = probe_gateway_healthz(
                    f"https://127.0.0.1:{port}",
                    ssl_context=self.client_ctx,
                    timeout_seconds=5,
                )
                self.assertFalse(res["ok"])
                self.assertEqual(res["error_code"], expected_code)
            finally:
                httpd.shutdown()
                httpd.server_close()
                thr.join(timeout=2.0)

    def test_kaggle_live_demo_notebook_parses_and_enforces_safeguards(self) -> None:
        nb_path = REPO_ROOT / "kaggle_worker" / "notebooks" / "kaggle_worker_live_demo.ipynb"
        raw = nb_path.read_text(encoding="utf-8")
        nb = json.loads(raw)
        self.assertEqual(nb["nbformat"], 4)
        for idx, cell in enumerate(nb["cells"]):
            if cell["cell_type"] == "code":
                compile("".join(cell["source"]), f"{nb_path.name}#cell-{idx}", "exec")

        for required in (
            "probe_gateway_healthz",
            "build_secret_handle",
            "run_single_demo_cycle",
            "validate_png_screenshot_bytes",
            "AllowlistExecutor",
            "check_agent_s3_imports",
            "installed_versions",
            "WAIT",
            "DONE",
            "FAIL",
            "lease_id",
            "PINNED_COMMIT_SHA = 'cfa75ee87f51c372f178d43b9b1b5d5933a3b9dc'",
            "RUN_SYSTEM_INSTALL = False",
            "RUN_PYTHON_INSTALL = False",
            "ALLOW_UNLOCKED_REQUIREMENTS_INSTALL = False",
            "RUN_DISPLAY_CHECK = False",
            "RUN_GATEWAY_PROBE = False",
            "RUN_LIVE_WORKER = False",
            "ALLOW_LIVE_EXECUTION = False",
        ):
            self.assertIn(required, raw)

        # Ensure notebook never disables TLS verification.
        self.assertNotIn("verify=False", raw)
        self.assertNotIn("--no-tls-verify", raw)
        self.assertNotIn("CERT_NONE", raw)

    def test_agent_s3_non_destructive_checks_and_allowlist(self) -> None:
        self.assertEqual(len(validate_png_screenshot_bytes(DEMO_PNG_1X1_BYTES)), len(DEMO_PNG_1X1_BYTES))
        self.assertEqual(parse_agent_s3_response({}, ["DONE"]).kind, "done")
        self.assertEqual(parse_agent_s3_response({}, ["FAIL"]).kind, "fail")
        wait_dec = parse_agent_s3_response({}, ["WAIT"])
        self.assertEqual(wait_dec.kind, "action")
        self.assertEqual(wait_dec.action_payload["action"], "wait")  # type: ignore[index]

        for bad in (
            ["import os\nos.system('id')"],
            ["import subprocess\nsubprocess.run(['id'])"],
            [{"action": "click", "command": "ls"}],
        ):
            with self.assertRaises(AgentS3InvalidResponseError):
                parse_agent_s3_response({}, bad)

        policy = load_allowlist_policy(REPO_ROOT / "kaggle_worker" / "config" / "allowlist.policy.json")
        executor = AllowlistExecutor(policy, allowed_domains_override=["example.com"])
        for cmd in (
            {"action": "right_click", "params": {"x": 10, "y": 10}},
            {"action": "double_click", "params": {"x": 10, "y": 10}},
            {"action": "navigate", "params": {"url": "https://example.com"}},
        ):
            with self.assertRaises(ActionRejectedError):
                executor.validate(cmd)


if __name__ == "__main__":
    unittest.main()
