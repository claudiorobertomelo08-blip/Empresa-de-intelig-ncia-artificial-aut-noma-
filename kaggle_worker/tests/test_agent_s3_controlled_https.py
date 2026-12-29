"""Validação controlada de HTTPS local (certificado válido) e segurança do Agent S3 (H4).

Dois modos:
1. Sempre ativo (offline, zero dependências externas além de `openssl`):
   - Servidor HTTPS loopback (`127.0.0.1:0`) com certificado X.509 efêmero válido
     (`subjectAltName=IP:127.0.0.1,DNS:localhost`).
   - Confirma que `probe_model_endpoint` aceita certificado confiável, rejeita
     certificado não confiável, bloqueia redirecionamento 302 e reporta HTTP 401/500.
   - Confirma que `AgentS3SessionAdapter` e `AllowlistExecutor` bloqueiam payloads
     maliciosos sem executar código arbitrário (arquivo-sentinela não é criado).
   - Confirma tratamento de erros sem vazar chaves dummy.

2. Ativo quando `KW_RUN_CONTROLLED_SDK_TEST=1` (ex.: runner descartável do GitHub Actions
   após geração e instalação de `requirements.lock` real com hashes SHA-256):
   - Valida import real e assinatura de `gui-agents==0.3.2` (`AgentS3`, `OSWorldACI`).
   - Instancia `OSWorldACI(env=None, ...)` e `AgentS3(...)` apontando exclusivamente
     para o servidor HTTPS loopback controlado (`https://127.0.0.1:<porta>/v1`).
   - Zero chamadas a provedores externos, zero credenciais externas, zero missões.
"""

from __future__ import annotations

import json
import os
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kaggle_worker.agent_s3_adapter import (  # noqa: E402
    AgentS3AdapterError,
    AgentS3InvalidResponseError,
    AgentS3ModelUnavailableError,
    AgentS3Observation,
    AgentS3SessionAdapter,
    ScreenshotValidationError,
    build_agent_s3_engine_params,
    check_agent_s3_imports,
    validate_png_screenshot_bytes,
)
from kaggle_worker.allowlist_executor import ActionRejectedError, AllowlistExecutor  # noqa: E402
from kaggle_worker.config import load_allowlist_policy, load_worker_config  # noqa: E402
from kaggle_worker.model_endpoints import ModelEndpointSpec, probe_model_endpoint  # noqa: E402
from kaggle_worker.safety import redact_text  # noqa: E402

RUN_CONTROLLED_SDK_TEST = os.environ.get("KW_RUN_CONTROLLED_SDK_TEST") == "1"


def _make_minimal_png(width: int = 16, height: int = 16) -> bytes:
    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + (b"\x20\x40\x80" * width) for _ in range(height))
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw)) + _chunk(b"IEND", b"")


def _generate_loopback_cert(target_dir: Path) -> tuple[Path, Path]:
    cert_path = target_dir / "loopback_cert.pem"
    key_path = target_dir / "loopback_key.pem"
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
            "1",
            "-subj",
            "/CN=127.0.0.1",
            "-addext",
            "subjectAltName=IP:127.0.0.1,DNS:localhost",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=15,
    )
    os.chmod(key_path, 0o600)
    os.chmod(cert_path, 0o644)
    return cert_path, key_path


class _ControlledModelState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.main_reply_text = "Task complete.\n```python\nagent.done()\n```"
        self.grounding_reply_text = "120, 240"
        self.force_status = 200
        self.requests_seen: list[tuple[str, str, str]] = []

    def configure(
        self,
        *,
        status: int = 200,
        reply_text: str = "Task complete.\n```python\nagent.done()\n```",
        grounding_reply_text: str = "120, 240",
    ) -> None:
        with self.lock:
            self.force_status = status
            self.main_reply_text = reply_text
            self.grounding_reply_text = grounding_reply_text

    def record(self, method: str, path: str, model: str = "") -> tuple[int, str]:
        with self.lock:
            self.requests_seen.append((method, path, model))
            if model == "local-controlled-grounding":
                return self.force_status, self.grounding_reply_text
            return self.force_status, self.main_reply_text


def _start_controlled_https_server(
    cert_path: Path,
    key_path: Path,
    state: _ControlledModelState,
) -> tuple[ThreadingHTTPServer, threading.Thread, str]:
    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, _fmt: str, *_args: Any) -> None:
            # Silencia logs para não poluir saídas nem vazar cabeçalhos Authorization.
            return

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_HEAD(self) -> None:  # noqa: N802
            state.record("HEAD", self.path)
            if self.path.startswith("/redirect"):
                self.send_response(302)
                self.send_header("Location", "https://example.invalid/elsewhere")
                self.end_headers()
                return
            if self.path.startswith("/unauthorized"):
                self.send_response(401)
                self.end_headers()
                return
            if self.path.startswith("/server-error"):
                self.send_response(500)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()

        def do_GET(self) -> None:  # noqa: N802
            state.record("GET", self.path)
            if self.path.startswith("/redirect"):
                self.send_response(302)
                self.send_header("Location", "https://example.invalid/elsewhere")
                self.end_headers()
                return
            if self.path.startswith("/unauthorized"):
                self._send_json(401, {"error": "unauthorized_local_test"})
                return
            if self.path.startswith("/server-error"):
                self._send_json(500, {"error": "controlled_server_error"})
                return
            self._send_json(200, {"object": "list", "data": [{"id": "local-controlled-model"}]})

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw_body = self.rfile.read(min(length, 4_194_304)) if length > 0 else b""
            req_model = ""
            if raw_body:
                try:
                    parsed = json.loads(raw_body.decode("utf-8", errors="ignore"))
                    if isinstance(parsed, dict):
                        req_model = str(parsed.get("model", ""))
                except json.JSONDecodeError:
                    req_model = ""
            status, reply_text = state.record("POST", self.path, req_model)
            if status != 200:
                self._send_json(status, {"error": {"message": f"controlled_http_{status}"}})
                return
            self._send_json(
                200,
                {
                    "id": "chatcmpl-local-controlled",
                    "object": "chat.completion",
                    "created": 1700000000,
                    "model": req_model or "local-controlled-model",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": reply_text},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                },
            )

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"https://127.0.0.1:{port}"


class TestControlledHttpsAndCodeSafety(unittest.TestCase):
    """Sempre executado (offline): HTTPS loopback válido + bloqueio de execução arbitrária."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="eda_h4_https_")
        self.tmp = Path(self._tmpdir.name)
        self.cert_path, self.key_path = _generate_loopback_cert(self.tmp)
        self.state = _ControlledModelState()
        self.server, self.thread, self.base_url = _start_controlled_https_server(
            self.cert_path, self.key_path, self.state
        )

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self._tmpdir.cleanup()

    def test_probe_model_endpoint_verifies_tls_redirects_and_http_errors(self) -> None:
        trusted_ctx = ssl.create_default_context(cafile=str(self.cert_path))
        trusted_ctx.check_hostname = True
        trusted_ctx.verify_mode = ssl.CERT_REQUIRED

        ok_spec = ModelEndpointSpec("main_model", "local-m", f"{self.base_url}/v1/models", "KW_LOCAL", True)
        res_ok = probe_model_endpoint(ok_spec, allow_network=True, ssl_context=trusted_ctx)
        self.assertTrue(res_ok.configured)
        self.assertTrue(res_ok.reachable)
        self.assertEqual(res_ok.status_code, 200)

        # Sem a CA efêmera (e sem variáveis de ambiente CA herdadas), a validação TLS padrão deve rejeitar o certificado.
        clean_tls_env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "SSL_CERT_DIR")
        }
        with mock.patch.dict(os.environ, clean_tls_env, clear=True):
            res_untrusted = probe_model_endpoint(ok_spec, allow_network=True)
        self.assertFalse(res_untrusted.reachable)

        redir_spec = ModelEndpointSpec("main_model", "local-m", f"{self.base_url}/redirect", "KW_LOCAL", True)
        res_redir = probe_model_endpoint(redir_spec, allow_network=True, ssl_context=trusted_ctx)
        self.assertFalse(res_redir.reachable)
        self.assertEqual(res_redir.status_code, 302)

        unauth_spec = ModelEndpointSpec("main_model", "local-m", f"{self.base_url}/unauthorized", "KW_LOCAL", True)
        res_401 = probe_model_endpoint(unauth_spec, allow_network=True, ssl_context=trusted_ctx)
        self.assertTrue(res_401.reachable)
        self.assertEqual(res_401.status_code, 401)

        err_spec = ModelEndpointSpec("main_model", "local-m", f"{self.base_url}/server-error", "KW_LOCAL", True)
        res_500 = probe_model_endpoint(err_spec, allow_network=True, ssl_context=trusted_ctx)
        self.assertFalse(res_500.reachable)
        self.assertEqual(res_500.status_code, 500)

    def test_adapter_and_allowlist_block_arbitrary_code_and_preserve_safe_actions(self) -> None:
        sentinel = self.tmp / "must_not_exist.flag"
        policy = load_allowlist_policy(ROOT / "config" / "allowlist.policy.json")
        executor = AllowlistExecutor(
            policy,
            allowed_domains_override=["example.com"],
            allowed_field_ids=["search_box"],
            allow_double_click=False,
        )
        params = build_agent_s3_engine_params(
            main_model_id="local-m",
            main_endpoint_url=f"{self.base_url}/v1",
            grounding_model_id="local-g",
            grounding_endpoint_url=f"{self.base_url}/v1",
        )
        png = validate_png_screenshot_bytes(_make_minimal_png())

        class _StaticClient:
            def __init__(self, actions: list[Any]) -> None:
                self._actions = actions

            def reset(self) -> None:
                return None

            def predict(self, instruction: str, observation: dict[str, Any]) -> tuple[dict[str, Any], list[Any]]:
                return {"reason": "controlled_test"}, self._actions

        obs = AgentS3Observation(0, "s0.png", "https://example.com", "Example", "", screenshot_bytes=png)

        malicious_payloads: list[Any] = [
            f"import os\nos.system('touch {sentinel}')",
            f"import pathlib\npathlib.Path({str(sentinel)!r}).write_text('pwn')",
            f"__import__('os').remove({str(sentinel)!r})",
            "import pyautogui\npyautogui.click(10, 20, button='right')",
            "import pyautogui\npyautogui.click(10, 20)\npyautogui.click(30, 40)",
            {"action": "click", "params": {"x": 10, "y": 20}, "code": "print(1)"},
            {"action": "type_text", "params": {"text": "x"}, "script": "bad"},
        ]
        for bad in malicious_payloads:
            adapter = AgentS3SessionAdapter(_StaticClient([bad]), engine_params=params)
            with self.assertRaises(AgentS3InvalidResponseError, msg=f"Payload não bloqueado: {bad!r}"):
                adapter.request_next_decision(instruction="noop", observation=obs)
            self.assertFalse(sentinel.exists(), "Execução arbitrária ocorreu!")

        # Screenshot ausente deve falhar fechado.
        adapter_no_png = AgentS3SessionAdapter(_StaticClient(["DONE"]), engine_params=params)
        obs_no_png = AgentS3Observation(0, "s0.png", "https://example.com", "Example", "", screenshot_bytes=None)
        with self.assertRaises(ScreenshotValidationError):
            adapter_no_png.request_next_decision(instruction="noop", observation=obs_no_png)

        # Ação fora da allowlist (double_click desabilitado) deve ser recusada.
        adapter_dc = AgentS3SessionAdapter(
            _StaticClient(["import pyautogui\npyautogui.doubleClick(100, 100)"]), engine_params=params
        )
        dec_dc = adapter_dc.request_next_decision(instruction="noop", observation=obs)
        with self.assertRaises(ActionRejectedError):
            executor.validate(dec_dc.action_payload or {})

        # Ação permitida via AST segura + allowlist.
        adapter_ok = AgentS3SessionAdapter(
            _StaticClient(["import pyautogui\npyautogui.click(120, 240)"]), engine_params=params
        )
        dec_ok = adapter_ok.request_next_decision(instruction="noop", observation=obs)
        self.assertEqual(dec_ok.kind, "action")
        self.assertEqual(dec_ok.source_format, "pyautogui_ast")
        cmd = executor.validate(dec_ok.action_payload or {})
        self.assertEqual(cmd.action, "click")

        # Sentinela DONE limpa.
        adapter_done = AgentS3SessionAdapter(_StaticClient(["DONE"]), engine_params=params)
        self.assertEqual(adapter_done.request_next_decision(instruction="noop", observation=obs).kind, "done")

    def test_adapter_error_mapping_and_secret_redaction(self) -> None:
        dummy_key = "sk-local-dummy-never-log-999"
        params = build_agent_s3_engine_params(
            main_model_id="local-m",
            main_endpoint_url=f"{self.base_url}/v1",
            grounding_model_id="local-g",
            grounding_endpoint_url=f"{self.base_url}/v1",
        )
        png = validate_png_screenshot_bytes(_make_minimal_png())
        obs = AgentS3Observation(0, "s0.png", "https://example.com", "Example", "", screenshot_bytes=png)

        class _TimeoutClient:
            def reset(self) -> None:
                return None

            def predict(self, instruction: str, observation: dict[str, Any]) -> tuple[dict[str, Any], list[Any]]:
                raise TimeoutError(f"upstream timeout api_key={dummy_key}")

        adapter = AgentS3SessionAdapter(_TimeoutClient(), engine_params=params)
        with self.assertRaises(AgentS3ModelUnavailableError) as ctx:
            adapter.request_next_decision(instruction="noop", observation=obs)
        redacted = redact_text(str(ctx.exception))
        self.assertNotIn(dummy_key, redacted)


@unittest.skipUnless(
    RUN_CONTROLLED_SDK_TEST,
    "PENDENTE (runner com lockfile): teste controlado do SDK real gui-agents==0.3.2 sobre "
    "HTTPS loopback válido exige KW_RUN_CONTROLLED_SDK_TEST=1.",
)
class TestRealAgentS3ControlledHttps(unittest.TestCase):
    """Executado no runner descartável do GitHub Actions após instalar requirements.lock real."""

    def test_real_gui_agents_032_init_controlled_https_and_no_code_exec(self) -> None:
        with tempfile.TemporaryDirectory(prefix="eda_h4_real_sdk_") as tmpdir:
            tmp = Path(tmpdir)
            cert_path, key_path = _generate_loopback_cert(tmp)
            sentinel = tmp / "sdk_must_not_execute.flag"
            state = _ControlledModelState()
            server, thread, base_url = _start_controlled_https_server(cert_path, key_path, state)
            try:
                # 1) Imports reais e assinatura de AgentS3 / OSWorldACI.
                import_check = check_agent_s3_imports(
                    expected_version="0.3.2",
                    enable_local_env=False,
                    execute_model_code=False,
                )
                self.assertTrue(import_check.ok, msg=f"Import check falhou: {import_check.notes}")
                self.assertTrue(import_check.sdk_signature_verified)

                from gui_agents.s3.agents.agent_s import AgentS3  # type: ignore[import-not-found]
                from gui_agents.s3.agents.grounding import OSWorldACI  # type: ignore[import-not-found]

                worker_cfg = load_worker_config(
                    ROOT / "config" / "worker.config.json", require_resolved_endpoints=False
                )
                policy = load_allowlist_policy(ROOT / "config" / "allowlist.policy.json")
                executor = AllowlistExecutor(
                    policy,
                    allowed_domains_override=["example.com"],
                    allowed_field_ids=[],
                    allow_double_click=False,
                )

                # Confia EXCLUSIVAMENTE na CA efêmera do servidor loopback durante o teste.
                with mock.patch.dict(
                    os.environ,
                    {
                        "SSL_CERT_FILE": str(cert_path),
                        "REQUESTS_CA_BUNDLE": str(cert_path),
                        "OPENAI_API_KEY": "local-test-only-dummy-key",
                    },
                    clear=False,
                ):
                    engine_params = build_agent_s3_engine_params(
                        main_engine_type="openai",
                        main_model_id="local-controlled-model",
                        main_endpoint_url=f"{base_url}/v1",
                        grounding_engine_type="openai",
                        grounding_model_id="local-controlled-grounding",
                        grounding_endpoint_url=f"{base_url}/v1",
                        display_width=worker_cfg.display_width,
                        display_height=worker_cfg.display_height,
                        platform="linux",
                    )
                    self.assertIsNone(engine_params["safety_flags"]["env"])
                    self.assertFalse(engine_params["safety_flags"]["enable_local_env"])
                    self.assertFalse(engine_params["safety_flags"]["execute_model_code"])

                    main_ep = dict(engine_params["engine_params"], api_key="local-test-only-dummy-key")
                    ground_ep = dict(engine_params["engine_params_for_grounding"], api_key="local-test-only-dummy-key")

                    # 2) Inicialização real com env=None (zero LocalEnv).
                    grounding = OSWorldACI(
                        env=None,
                        platform="linux",
                        engine_params_for_generation=main_ep,
                        engine_params_for_grounding=ground_ep,
                        width=worker_cfg.display_width,
                        height=worker_cfg.display_height,
                    )
                    self.assertIsNone(grounding.env)
                    real_agent = AgentS3(
                        main_ep,
                        grounding,
                        platform="linux",
                        max_trajectory_length=4,
                        enable_reflection=False,
                    )
                    adapter = AgentS3SessionAdapter(
                        real_agent,
                        engine_params=engine_params,
                        enable_local_env=False,
                        execute_model_code=False,
                    )
                    png = validate_png_screenshot_bytes(_make_minimal_png(64, 64))
                    obs = AgentS3Observation(
                        0, "h4.png", "https://example.com", "Controlled", "", screenshot_bytes=png
                    )

                    # 3) Ação segura no formato oficial gui-agents==0.3.2 (main + grounding).
                    # Protocolo real verificado em simular-ai/Agent-S v0.3.2 (worker.py + formatters.py + grounding.py):
                    # bloco ```python com chamada única `agent.click(...)`, grounding retornando "x, y".
                    state.configure(
                        status=200,
                        reply_text='Clicking the primary safe button.\n```python\nagent.click("the primary safe button on screen", 1, "left")\n```',
                        grounding_reply_text="120, 240",
                    )
                    dec_click = adapter.request_next_decision(
                        instruction="Clique no botão seguro.", observation=obs
                    )
                    self.assertEqual(dec_click.kind, "action")
                    self.assertEqual(dec_click.source_format, "pyautogui_ast")
                    self.assertEqual(
                        dec_click.action_payload,
                        {"action": "click", "params": {"x": 120, "y": 240}},
                    )
                    cmd = executor.validate(dec_click.action_payload or {})
                    self.assertEqual(cmd.action, "click")
                    seen_models = {m for _meth, _p, m in state.requests_seen if _meth == "POST"}
                    self.assertIn("local-controlled-model", seen_models)
                    self.assertIn("local-controlled-grounding", seen_models)

                    # 4) Conclusão válida no protocolo real (`agent.done()` -> "DONE").
                    state.configure(
                        status=200,
                        reply_text="Task completed.\n```python\nagent.done()\n```",
                    )
                    adapter.initialize()
                    dec_done = adapter.request_next_decision(
                        instruction="Conclua a tarefa.", observation=obs
                    )
                    self.assertEqual(dec_done.kind, "done")
                    self.assertEqual(dec_done.source_format, "sentinel")

                    # 5) Clique proibido (button='right') gerado pelo SDK real é rejeitado pelo adaptador.
                    state.configure(
                        status=200,
                        reply_text='Opening menu.\n```python\nagent.click("context menu target", 1, "right")\n```',
                        grounding_reply_text="120, 240",
                    )
                    adapter.initialize()
                    with self.assertRaises(AgentS3InvalidResponseError):
                        adapter.request_next_decision(
                            instruction="Teste botão proibido.", observation=obs
                        )

                    # 6) Payload malicioso de import/execução no bloco de código:
                    # rejeitado pelo SINGLE_ACTION_FORMATTER / SyntaxError no eval upstream;
                    # sentinela estritamente ausente (zero execução arbitrária).
                    state.configure(
                        status=200,
                        reply_text=f"```python\nimport os\nos.system('touch {sentinel}')\n```",
                    )
                    adapter.initialize()
                    dec_blocked = adapter.request_next_decision(
                        instruction="Teste bloqueio de código.", observation=obs
                    )
                    self.assertFalse(sentinel.exists(), "Código arbitrário foi executado!")
                    # Upstream worker.py retorna wait(1.333) ao rejeitar plan_code inválido.
                    self.assertEqual(dec_blocked.kind, "action")
                    self.assertEqual((dec_blocked.action_payload or {}).get("action"), "wait")

                    # 7) Encerramento limpo dentro do escopo do SDK antes de restaurar o ambiente TLS.
                    adapter.close()
                    self.assertTrue(adapter.closed)
                    with self.assertRaises(AgentS3AdapterError) as close_ctx:
                        adapter.request_next_decision(instruction="Após close.", observation=obs)
                    self.assertNotIn("local-test-only-dummy-key", str(close_ctx.exception))
                    self.assertNotIn("local-test-only-dummy-key", json.dumps(state.requests_seen))

                # 8) FORA do patch.dict(SSL_CERT_FILE/REQUESTS_CA_BUNDLE):
                # valida certificado confiável, não confiável (cadeia padrão limpa), redirecionamento 302 e HTTP 401/500.
                trusted_ctx = ssl.create_default_context(cafile=str(cert_path))
                trusted_ctx.check_hostname = True
                trusted_ctx.verify_mode = ssl.CERT_REQUIRED

                res_trusted = probe_model_endpoint(
                    ModelEndpointSpec("main_model", "local-m", f"{base_url}/v1/models", "KW_LOCAL", True),
                    allow_network=True,
                    ssl_context=trusted_ctx,
                )
                self.assertTrue(res_trusted.reachable)
                self.assertEqual(res_trusted.status_code, 200)

                res_redir = probe_model_endpoint(
                    ModelEndpointSpec("main_model", "local-m", f"{base_url}/redirect", "KW_LOCAL", True),
                    allow_network=True,
                    ssl_context=trusted_ctx,
                )
                self.assertFalse(res_redir.reachable)
                self.assertEqual(res_redir.status_code, 302)

                res_500 = probe_model_endpoint(
                    ModelEndpointSpec("main_model", "local-m", f"{base_url}/server-error", "KW_LOCAL", True),
                    allow_network=True,
                    ssl_context=trusted_ctx,
                )
                self.assertFalse(res_500.reachable)
                self.assertEqual(res_500.status_code, 500)

                res_401 = probe_model_endpoint(
                    ModelEndpointSpec("main_model", "local-m", f"{base_url}/unauthorized", "KW_LOCAL", True),
                    allow_network=True,
                    ssl_context=trusted_ctx,
                )
                self.assertTrue(res_401.reachable)
                self.assertEqual(res_401.status_code, 401)

                # Isolamento explícito: remove qualquer CA temporária do ambiente para provar rejeição real via cadeia padrão.
                clean_tls_env = {
                    k: v
                    for k, v in os.environ.items()
                    if k not in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "SSL_CERT_DIR")
                }
                with mock.patch.dict(os.environ, clean_tls_env, clear=True):
                    self.assertNotIn("SSL_CERT_FILE", os.environ)
                    self.assertNotIn("REQUESTS_CA_BUNDLE", os.environ)
                    res_untrusted = probe_model_endpoint(
                        ModelEndpointSpec("main_model", "local-m", f"{base_url}/v1/models", "KW_LOCAL", True),
                        allow_network=True,
                    )
                self.assertFalse(res_untrusted.reachable)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
