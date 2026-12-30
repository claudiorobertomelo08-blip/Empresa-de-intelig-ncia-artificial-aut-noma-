"""Testes unitarios e de integracao (HTTP loopback) para brain/opencode_bridge.py, memory.py e cli.py."""

from __future__ import annotations

import base64
import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from brain import cli
from brain.memory import (
    GRAPH_BACKEND_COMPARISON,
    EpisodicMarkdownStore,
    build_memory_overview,
)
from brain.opencode_bridge import (
    OllamaClient,
    OpenCodeBrainClient,
    OpenCodeBrainError,
    build_brain_status,
    validate_service_url,
)


def _start_stub_server(handler_cls: type[BaseHTTPRequestHandler]) -> tuple[ThreadingHTTPServer, str]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}"


class TestUrlValidationAndSecurity(unittest.TestCase):
    def test_blocks_metadata_and_non_loopback_and_credentials(self) -> None:
        with self.assertRaises(OpenCodeBrainError):
            validate_service_url("http://169.254.169.254/latest/meta-data", service_name="OpenCode")
        with self.assertRaises(OpenCodeBrainError):
            validate_service_url("http://metadata.google.internal", service_name="OpenCode")
        with self.assertRaises(OpenCodeBrainError):
            validate_service_url("http://user:pass@127.0.0.1:4096", service_name="OpenCode")
        with self.assertRaises(OpenCodeBrainError):
            validate_service_url("https://example.com:4096", service_name="OpenCode", allow_non_loopback=False)
        with self.assertRaises(OpenCodeBrainError):
            validate_service_url("postgresql://127.0.0.1:5432/db", service_name="OpenCode")
        with self.assertRaises(OpenCodeBrainError):
            validate_service_url("file:///etc/passwd", service_name="OpenCode")

    def test_blocks_remote_http_even_when_allowed_and_accepts_remote_https(self) -> None:
        with self.assertRaises(OpenCodeBrainError) as ctx:
            validate_service_url("http://opencode.internal:4096", service_name="OpenCode", allow_non_loopback=True)
        self.assertEqual(ctx.exception.error_code, "insecure_remote_scheme")

        with mock.patch.dict(os.environ, {"OPENCODE_ALLOW_REMOTE": "1", "OPENCODE_SERVER_URL": "http://remote.example:4096"}, clear=False):
            with self.assertRaises(OpenCodeBrainError) as oc_ctx:
                OpenCodeBrainClient()
            self.assertEqual(oc_ctx.exception.error_code, "insecure_remote_scheme")

        with mock.patch.dict(os.environ, {"OLLAMA_ALLOW_REMOTE": "1", "OLLAMA_BASE_URL": "http://remote.example:11434"}, clear=False):
            with self.assertRaises(OpenCodeBrainError) as ol_ctx:
                OllamaClient()
            self.assertEqual(ol_ctx.exception.error_code, "insecure_remote_scheme")

        with mock.patch.dict(os.environ, {"OPENCODE_ALLOW_REMOTE": "1", "OPENCODE_SERVER_URL": "https://opencode.internal:4096"}, clear=False):
            client = OpenCodeBrainClient()
            self.assertEqual(client.base_url, "https://opencode.internal:4096")

    def test_allows_loopback_and_explicit_remote(self) -> None:
        self.assertEqual(
            validate_service_url("http://127.0.0.1:4096/", service_name="OpenCode"),
            "http://127.0.0.1:4096",
        )
        self.assertEqual(
            validate_service_url("https://opencode.internal:4096/", service_name="OpenCode", allow_non_loopback=True),
            "https://opencode.internal:4096",
        )


class TestOpenCodeAndOllamaIntegration(unittest.TestCase):
    def test_real_wire_protocol_and_modes_and_auth(self) -> None:
        recorded: dict[str, object] = {}
        expected_basic = base64.b64encode(b"opencode:test-secret-pw").decode("ascii")

        class StubOpenCode(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:
                if self.path == "/global/health":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"healthy": True, "version": "1.2.3"}).encode("utf-8"))
                    return
                if self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "http://169.254.169.254/")
                    self.end_headers()
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self) -> None:
                auth = self.headers.get("Authorization")
                if auth != f"Basic {expected_basic}":
                    self.send_response(401)
                    self.end_headers()
                    return
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                if self.path == "/session":
                    recorded["session_title"] = body.get("title")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"id": "sess-001"}).encode("utf-8"))
                    return
                if self.path == "/session/sess-001/message":
                    recorded["message_payload"] = body
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(
                        json.dumps(
                            {
                                "parts": [
                                    {
                                        "type": "text",
                                        "text": "Plano elaborado. Bearer sk-1234567890abcdef1234567890",
                                    }
                                ]
                            }
                        ).encode("utf-8")
                    )
                    return
                self.send_response(404)
                self.end_headers()

        class StubOllama(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:
                if self.path == "/api/tags":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(
                        json.dumps({"models": [{"name": "qwen3-1.7b-32k:latest"}]}).encode("utf-8")
                    )
                    return
                self.send_response(404)
                self.end_headers()

        oc_srv, oc_url = _start_stub_server(StubOpenCode)
        ol_srv, ol_url = _start_stub_server(StubOllama)
        try:
            oc = OpenCodeBrainClient(base_url=oc_url, password="test-secret-pw")
            ol = OllamaClient(base_url=ol_url, target_model="qwen3-1.7b-32k")

            status = build_brain_status(opencode_client=oc, ollama_client=ol)
            # Servicos acessiveis separadamente NAO comprovam OpenCode -> Ollama -> Qwen.
            self.assertFalse(status["real_connection"])
            self.assertFalse(status["end_to_end_verified"])
            self.assertFalse(status["model_verified"])
            self.assertEqual(status["connection_state"], "services_available_unverified")
            self.assertFalse(status["simulated_replies_enabled"])
            self.assertTrue(status["ollama"]["model_available"])

            reply = oc.send_message(message="Estruture campanha inicial", mode="planning")
            self.assertTrue(reply["ok"])
            self.assertEqual(reply["source"], "opencode_live")
            self.assertEqual(reply["session_id"], "sess-001")
            self.assertTrue(reply["opencode_reply_verified"])
            self.assertFalse(reply["model_verified"])
            self.assertEqual(reply["verification_status"], "opencode_responded_model_unverified")
            self.assertFalse(reply["executed_actions"])
            self.assertNotIn("sk-1234567890abcdef1234567890", reply["reply"])
            sent_text = recorded["message_payload"]["parts"][0]["text"]  # type: ignore[index]
            self.assertIn("[MODO: PLANEJAMENTO]", sent_text)

            bad_auth_client = OpenCodeBrainClient(base_url=oc_url, password="wrong")
            with self.assertRaises(OpenCodeBrainError) as ctx:
                bad_auth_client.send_message(message="oi", mode="conversation")
            self.assertEqual(ctx.exception.error_code, "unauthorized")
            self.assertEqual(ctx.exception.status_code, 401)

            with self.assertRaises(OpenCodeBrainError) as mode_ctx:
                oc.send_message(message="oi", mode="shell_exec")
            self.assertEqual(mode_ctx.exception.error_code, "invalid_mode")
        finally:
            oc_srv.shutdown()
            oc_srv.server_close()
            ol_srv.shutdown()
            ol_srv.server_close()

    def test_model_verification_requires_matching_ollama_qwen_metadata(self) -> None:
        responses: list[dict[str, object]] = [
            {
                "info": {"providerID": "ollama", "modelID": "qwen3-1.7b-32k"},
                "parts": [{"type": "text", "text": "Resposta confirmada com Qwen."}],
            },
            {
                "info": {"providerID": "openai", "modelID": "gpt-4o"},
                "parts": [{"type": "text", "text": "Resposta com outro provedor."}],
            },
        ]

        class StubMetaOpenCode(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                if self.path == "/session":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"id": "sess-meta"}).encode("utf-8"))
                    return
                if self.path == "/session/sess-meta/message":
                    payload = responses.pop(0)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps(payload).encode("utf-8"))
                    return
                self.send_response(404)
                self.end_headers()

        srv, url = _start_stub_server(StubMetaOpenCode)
        try:
            oc = OpenCodeBrainClient(base_url=url)
            verified = oc.send_message(message="Teste Qwen", mode="conversation")
            self.assertTrue(verified["opencode_reply_verified"])
            self.assertTrue(verified["model_verified"])
            self.assertEqual(verified["verification_status"], "verified_end_to_end_qwen")
            self.assertEqual(verified["provider_reported"], "ollama")
            self.assertEqual(verified["model_reported"], "qwen3-1.7b-32k")

            mismatch = oc.send_message(message="Teste outro modelo", mode="conversation")
            self.assertTrue(mismatch["opencode_reply_verified"])
            self.assertFalse(mismatch["model_verified"])
            self.assertEqual(mismatch["verification_status"], "opencode_responded_model_unverified")
            self.assertEqual(mismatch["provider_reported"], "openai")
            self.assertEqual(mismatch["model_reported"], "gpt-4o")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_redirect_and_invalid_json_and_offline(self) -> None:
        class StubBad(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:
                if self.path == "/global/health":
                    self.send_response(302)
                    self.send_header("Location", "http://127.0.0.1:9999/evil")
                    self.end_headers()
                    return
                if self.path == "/api/tags":
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"not-json{{{")
                    return
                self.send_response(404)
                self.end_headers()

        srv, url = _start_stub_server(StubBad)
        try:
            oc = OpenCodeBrainClient(base_url=url)
            h = oc.check_health()
            self.assertFalse(h["healthy"])
            self.assertEqual(h["error_code"], "redirect_blocked")

            ol = OllamaClient(base_url=url)
            s = ol.check_availability()
            self.assertFalse(s["reachable"])
            self.assertEqual(s["error_code"], "invalid_response")
        finally:
            srv.shutdown()
            srv.server_close()

        offline_oc = OpenCodeBrainClient(base_url="http://127.0.0.1:1")
        with self.assertRaises(OpenCodeBrainError) as ctx:
            offline_oc.send_message(message="teste offline", mode="conversation")
        self.assertEqual(ctx.exception.error_code, "opencode_offline")


class TestMemoryContractsAndStore(unittest.TestCase):
    def test_episodic_markdown_store_dedup_search_and_confinement(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = EpisodicMarkdownStore(tmp)
            first = store.append_episode(
                title="Decisao inicial",
                content="Manter Bearer sk-secret12345678901234567890 fora de logs.",
                tags=["Governanca", "Seguranca!"],
                mode="planning",
            )
            self.assertFalse(first["deduplicated"])
            self.assertEqual(first["index_mode"], "markdown_only_no_vector_index")

            second = store.append_episode(
                title="Decisao inicial",
                content="Manter Bearer sk-secret12345678901234567890 fora de logs.",
                tags=["Governanca", "Seguranca!"],
                mode="planning",
            )
            self.assertTrue(second["deduplicated"])
            self.assertEqual(first["sha256"], second["sha256"])

            saved_text = (Path(tmp) / first["filename"]).read_text(encoding="utf-8")
            self.assertNotIn("sk-secret12345678901234567890", saved_text)

            found = store.search_episodes("governanca")
            self.assertEqual(len(found), 1)

            with self.assertRaises(ValueError):
                store._safe_target("../escape.md")

            overview = build_memory_overview(tmp)
            self.assertFalse(overview["persistent_memory_operational"])
            self.assertFalse(overview["durable_production_backend_ready"])
            self.assertEqual(overview["markdown_episodes_count"], 1)
            self.assertEqual(GRAPH_BACKEND_COMPARISON["decision_status"], "awaiting_founder_approval")
            option_ids = {opt["id"] for opt in overview["graph_backend_comparison"]["options"]}
            self.assertEqual(option_ids, {"falkordb", "neo4j"})
            self.assertEqual(overview["graph_backend_comparison"]["recommendation"]["preferred_backend"], "falkordb")

    def test_cli_add_and_list_episodes_and_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "EDA_EPISODES_DIR": tmp,
                "OPENCODE_SERVER_URL": "http://127.0.0.1:1",
                "OLLAMA_BASE_URL": "http://127.0.0.1:1",
            }
            with mock.patch.dict(os.environ, env, clear=False):
                buf = io.StringIO()
                payload = json.dumps({"title": "Nota CLI", "content": "Conteudo validado", "tags": ["cli"]})
                with mock.patch("sys.stdin", io.StringIO(payload)), redirect_stdout(buf):
                    rc = cli.main(["add-episode"])
                self.assertEqual(rc, 0)
                added = json.loads(buf.getvalue())
                self.assertTrue(added["ok"])

                buf2 = io.StringIO()
                with mock.patch("sys.stdin", io.StringIO("{}")), redirect_stdout(buf2):
                    rc2 = cli.main(["list-episodes"])
                self.assertEqual(rc2, 0)
                listed = json.loads(buf2.getvalue())
                self.assertEqual(len(listed["episodes"]), 1)
                self.assertFalse(listed["overview"]["persistent_memory_operational"])


if __name__ == "__main__":
    unittest.main()
