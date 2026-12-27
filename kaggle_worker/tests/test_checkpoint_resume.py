"""Testes de checkpoint, contrato de retomada (6 campos), leases antigas, idempotência e needs_reconciliation."""

from __future__ import annotations

import json
import struct
import sys
import tempfile
import time
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kaggle_worker.agent_s3_adapter import (  # noqa: E402
    AgentS3AdapterError,
    AgentS3SessionAdapter,
    build_agent_s3_engine_params,
)
from kaggle_worker.checkpoint import (  # noqa: E402
    ArtifactBudget,
    CheckpointError,
    CheckpointStore,
    StaleCheckpointError,
    TaskCheckpoint,
)
from kaggle_worker.gateway_client import (  # noqa: E402
    GatewayClient,
    GatewayConfig,
    LeaseIdentity,
    StaleLeaseError,
)
from kaggle_worker.worker_runner import (  # noqa: E402
    NEEDS_RECONCILIATION,
    SCREENSHOT_CAPTURE_INVALID,
    EpisodicWorkerRunner,
    TaskLease,
)


def _make_valid_png_bytes(width: int = 1, height: int = 1) -> bytes:
    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"\x00" + b"\x00\x00\x00" * width
    idat = zlib.compress(raw * height)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


class _FakeBackend:
    def __init__(self, *, fail_click: Exception | None = None) -> None:
        self.clicks = 0
        self._fail_click = fail_click

    def click(self, x: int, y: int, clicks: int = 1) -> None:
        if self._fail_click is not None:
            raise self._fail_click
        self.clicks += 1

    def scroll(self, x: int, y: int, delta_x: int, delta_y: int) -> None: ...
    def type_text(self, text: str, field_id: str) -> None: ...
    def press_key(self, key: str) -> None: ...
    def wait(self, seconds: float) -> None: ...

    def screenshot(self) -> str:
        return "noop.png"


class _ScriptedSDK:
    def __init__(self, outputs: list) -> None:
        self.outputs = list(outputs)
        self.reset_calls = 0
        self.predict_calls = 0
        self.received_screenshots: list = []

    def reset(self) -> None:
        self.reset_calls += 1

    def predict(self, instruction: str, observation: dict) -> tuple[dict, list]:
        self.predict_calls += 1
        self.received_screenshots.append(observation.get("screenshot"))
        return self.outputs.pop(0)


def _make_identity(attempt: int = 1, lease_id: str = "lease-1", lease_generation: int = 1) -> LeaseIdentity:
    return LeaseIdentity(
        task_id="task-001",
        workflow_id="wf-001",
        idempotency_key="idem-001",
        attempt=attempt,
        lease_id=lease_id,
        lease_generation=lease_generation,
    )


def _make_adapter(outputs: list) -> AgentS3SessionAdapter:
    params = build_agent_s3_engine_params(
        main_model_id="CONFIGURE_MAIN_MODEL_ID",
        main_endpoint_url="CONFIGURE_MAIN_MODEL_HTTPS_ENDPOINT",
        grounding_model_id="UI-TARS-1.5-7B",
        grounding_endpoint_url="CONFIGURE_GROUNDING_HTTPS_ENDPOINT",
    )
    return AgentS3SessionAdapter(_ScriptedSDK(outputs), engine_params=params)


class TestCheckpointAndResume(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = json.loads((ROOT / "config" / "allowlist.policy.json").read_text(encoding="utf-8"))
        self.cfg = json.loads((ROOT / "config" / "worker.config.json").read_text(encoding="utf-8"))

    def _make_gateway(self) -> GatewayClient:
        return GatewayClient(
            GatewayConfig(
                base_url=self.cfg["gateway"]["base_url"],
                worker_id="test-worker",
                endpoints=self.cfg["gateway"]["endpoints"],
            ),
            dry_run=True,
        )

    def test_atomic_save_load_tamper_and_stale_attempt_overwrite_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            store = CheckpointStore(base / "ckpts", base / "arts", retention_count=3)
            now = time.time()
            ckpt_v2 = TaskCheckpoint(
                schema_version="1.0",
                task_id="task-001",
                workflow_id="wf-001",
                idempotency_key="idem-001",
                attempt=2,
                lease_id="lease-2",
                lease_generation=3,
                step_index=4,
                max_steps=10,
                status="paused",
                current_url="https://example.com/view?token=must_be_redacted",
                last_action="scroll",
                classification="step_limit_reached",
                reason="pausa controlada",
                started_at_epoch=now - 5,
                updated_at_epoch=now,
                elapsed_seconds=5.0,
                executed_action_keys=["idem-001:step:3"],
                metadata={"authorization": "Bearer secret-val"},
            )
            latest = store.save(ckpt_v2)
            loaded = store.load_latest("task-001")
            self.assertEqual(loaded.attempt, 2)
            self.assertEqual(loaded.lease_generation, 3)
            self.assertNotIn("must_be_redacted", loaded.current_url)
            self.assertEqual(loaded.metadata["authorization"], "[REDACTED]")

            # Tentativa antiga NÃO pode sobrescrever a tentativa atual
            stale_attempt = TaskCheckpoint(
                **{**ckpt_v2.__dict__, "attempt": 1, "lease_id": "lease-1", "lease_generation": 1}
            )
            with self.assertRaises(StaleCheckpointError):
                store.save(stale_attempt)

            # Geração antiga na mesma tentativa NÃO pode sobrescrever
            stale_gen = TaskCheckpoint(
                **{**ckpt_v2.__dict__, "lease_generation": 2}
            )
            with self.assertRaises(StaleCheckpointError):
                store.save(stale_gen)

            # Adultera payload e espera falha de integridade SHA-256
            data = json.loads(latest.read_text(encoding="utf-8"))
            data["checkpoint"]["step_index"] = 99
            latest.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(CheckpointError):
                store.load_latest("task-001")

    def test_stale_lease_rejected_by_identity_and_runner(self) -> None:
        old_lease = _make_identity(attempt=1, lease_id="lease-old", lease_generation=1)
        active_lease = _make_identity(attempt=1, lease_id="lease-new", lease_generation=2)
        with self.assertRaises(StaleLeaseError):
            old_lease.assert_matches_active(active_lease)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            runner = EpisodicWorkerRunner(
                policy=self.policy,
                checkpoint_store=CheckpointStore(base / "ckpts", base / "arts"),
                gateway=self._make_gateway(),
            )
            task = TaskLease(
                identity=old_lease,
                instruction="executar",
                allowed_domains=["example.com"],
                allowed_field_ids=[],
                allow_double_click=False,
                max_steps=5,
                max_duration_seconds=30,
            )
            with self.assertRaises(StaleLeaseError):
                runner.run_task(
                    task,
                    backend=_FakeBackend(),
                    snapshot_provider=lambda: {"url": "https://example.com/", "title": "Example"},
                    agent_adapter=_make_adapter([({}, ["DONE"])]),
                    screenshot_bytes_provider=_make_valid_png_bytes,
                    active_lease_provider=lambda: active_lease,
                )

    def test_uncertain_mutating_effect_classified_as_needs_reconciliation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            store = CheckpointStore(base / "ckpts", base / "arts")
            runner = EpisodicWorkerRunner(
                policy=self.policy,
                checkpoint_store=store,
                gateway=self._make_gateway(),
            )
            identity = _make_identity()
            task = TaskLease(
                identity=identity,
                instruction="clicar",
                allowed_domains=["example.com"],
                allowed_field_ids=[],
                allow_double_click=False,
                max_steps=5,
                max_duration_seconds=30,
            )
            outcome = runner.run_task(
                task,
                backend=_FakeBackend(fail_click=TimeoutError("uncertain post-dispatch")),
                snapshot_provider=lambda: {"url": "https://example.com/", "title": "Example"},
                agent_adapter=_make_adapter([({}, [{"action": "click", "params": {"x": 20, "y": 30}}])]),
                screenshot_bytes_provider=_make_valid_png_bytes,
            )
            self.assertEqual(outcome.status, "blocked")
            self.assertEqual(outcome.classification, NEEDS_RECONCILIATION)
            self.assertFalse(outcome.reused_live_session)

            # Nova sessão reconstruída a partir do checkpoint deve detectar necessidade de reconciliação
            resume_ctx = store.build_resume_context(identity.task_id)
            self.assertTrue(resume_ctx.requires_reconciliation)
            self.assertFalse(resume_ctx.reused_live_session)

    def test_idempotency_skips_already_executed_step_on_resume(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            store = CheckpointStore(base / "ckpts", base / "arts")
            now = time.time()
            store.save(
                TaskCheckpoint(
                    schema_version="1.0",
                    task_id="task-001",
                    workflow_id="wf-001",
                    idempotency_key="idem-001",
                    attempt=1,
                    lease_id="lease-1",
                    lease_generation=1,
                    step_index=0,
                    max_steps=5,
                    status="paused",
                    current_url="https://example.com/",
                    last_action="click",
                    classification="step_limit_reached",
                    reason="pausa",
                    started_at_epoch=now,
                    updated_at_epoch=now,
                    elapsed_seconds=1.0,
                    executed_action_keys=["idem-001:step:0"],
                )
            )
            resume_ctx = store.build_resume_context("task-001")
            backend = _FakeBackend()
            runner = EpisodicWorkerRunner(
                policy=self.policy,
                checkpoint_store=store,
                gateway=self._make_gateway(),
            )
            new_lease = TaskLease(
                identity=_make_identity(attempt=2, lease_id="lease-2", lease_generation=1),
                instruction="continuar",
                allowed_domains=["example.com"],
                allowed_field_ids=[],
                allow_double_click=False,
                max_steps=5,
                max_duration_seconds=30,
                resume_from_step=0,
            )
            sdk = _ScriptedSDK([({}, ["DONE"])])
            params = build_agent_s3_engine_params(
                main_model_id="CONFIGURE_MAIN_MODEL_ID",
                main_endpoint_url="CONFIGURE_MAIN_MODEL_HTTPS_ENDPOINT",
                grounding_model_id="UI-TARS-1.5-7B",
                grounding_endpoint_url="CONFIGURE_GROUNDING_HTTPS_ENDPOINT",
            )
            outcome = runner.run_task(
                new_lease,
                backend=backend,
                snapshot_provider=lambda: {"url": "https://example.com/", "title": "Example"},
                agent_adapter=AgentS3SessionAdapter(sdk, engine_params=params),
                screenshot_bytes_provider=_make_valid_png_bytes,
                resume_context=resume_ctx,
            )
            # Passo 0 já constava na chave de idempotência -> não clicou novamente
            self.assertEqual(backend.clicks, 0)
            self.assertEqual(outcome.status, "completed")
            self.assertFalse(outcome.reused_live_session)
            self.assertIsInstance(sdk.received_screenshots[0], bytes)

    def test_artifact_budget_limits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            arts = base / "arts"
            arts.mkdir()
            store = CheckpointStore(
                base / "ckpts",
                arts,
                budget=ArtifactBudget(max_screenshots=1, max_screenshot_bytes=100, max_total_artifacts_mb=1),
            )
            shot1 = arts / "s1.png"
            shot1.write_bytes(b"x" * 50)
            shot2 = arts / "s2.png"
            shot2.write_bytes(b"x" * 50)
            now = time.time()
            ckpt = TaskCheckpoint(
                schema_version="1.0",
                task_id="task-budget",
                workflow_id="wf-001",
                idempotency_key="idem-b",
                attempt=1,
                lease_id="l1",
                lease_generation=1,
                step_index=0,
                max_steps=5,
                status="running",
                current_url="https://example.com",
                last_action=None,
                classification=None,
                reason=None,
                started_at_epoch=now,
                updated_at_epoch=now,
                elapsed_seconds=0.0,
            )
            store.register_artifact(ckpt, shot1, "screenshot")
            with self.assertRaises(CheckpointError):
                store.register_artifact(ckpt, shot2, "screenshot")

    def test_runner_stops_on_blocked_authorization_with_full_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            store = CheckpointStore(base / "ckpts", base / "arts")
            runner = EpisodicWorkerRunner(
                policy=self.policy,
                checkpoint_store=store,
                gateway=self._make_gateway(),
            )
            identity = _make_identity(attempt=1, lease_id="lease-auth", lease_generation=2)
            task = TaskLease(
                identity=identity,
                instruction="abrir",
                allowed_domains=["example.com"],
                allowed_field_ids=[],
                allow_double_click=False,
                max_steps=10,
                max_duration_seconds=60,
                resume_from_step=2,
            )
            outcome = runner.run_task(
                task,
                backend=_FakeBackend(),
                snapshot_provider=lambda: {
                    "url": "https://example.com/login",
                    "title": "Login",
                    "visible_text_sample": "Sign in to continue",
                    "has_password_input": True,
                },
                agent_adapter=_make_adapter([]),
                screenshot_bytes_provider=_make_valid_png_bytes,
            )
            self.assertEqual(outcome.status, "blocked")
            self.assertEqual(outcome.classification, "blocked_authorization")
            loaded = store.load_latest(identity.task_id)
            self.assertEqual(loaded.lease_id, "lease-auth")
            self.assertEqual(loaded.lease_generation, 2)
            self.assertEqual(loaded.step_index, 2)

    def test_cancel_requested_releases_saves_checkpoint_and_closes_adapter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            store = CheckpointStore(base / "ckpts", base / "arts")
            runner = EpisodicWorkerRunner(
                policy=self.policy,
                checkpoint_store=store,
                gateway=self._make_gateway(),
            )
            adapter = _make_adapter([({}, ["import pyautogui; pyautogui.click(10, 10)"])])
            task = TaskLease(
                identity=_make_identity(attempt=1, lease_id="lease-cancel", lease_generation=1),
                instruction="cancelar",
                allowed_domains=["example.com"],
                allowed_field_ids=[],
                allow_double_click=False,
                max_steps=5,
                max_duration_seconds=30,
            )
            outcome = runner.run_task(
                task,
                backend=_FakeBackend(),
                snapshot_provider=lambda: {"url": "https://example.com/", "title": "Example"},
                agent_adapter=adapter,
                screenshot_bytes_provider=_make_valid_png_bytes,
                cancel_requested=lambda: True,
            )
            self.assertEqual(outcome.status, "released")
            self.assertEqual(outcome.classification, "cancelled")
            self.assertTrue(adapter.closed)
            with self.assertRaises(AgentS3AdapterError):
                adapter.request_next_decision(
                    instruction="pos-close",
                    observation=None,  # type: ignore[arg-type]
                )

    def test_missing_or_invalid_screenshot_stops_task_without_calling_predict(self) -> None:
        bad_providers = [
            ("none", lambda: None),
            ("string_ref", lambda: "shot_0.png"),
            ("corrupt_bytes", lambda: b"not-a-valid-png"),
            ("provider_error", lambda: (_ for _ in ()).throw(RuntimeError("display lost"))),
        ]
        params = build_agent_s3_engine_params(
            main_model_id="CONFIGURE_MAIN_MODEL_ID",
            main_endpoint_url="CONFIGURE_MAIN_MODEL_HTTPS_ENDPOINT",
            grounding_model_id="UI-TARS-1.5-7B",
            grounding_endpoint_url="CONFIGURE_GROUNDING_HTTPS_ENDPOINT",
        )
        for label, bad_provider in bad_providers:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmp:
                    base = Path(tmp)
                    store = CheckpointStore(base / "ckpts", base / "arts")
                    runner = EpisodicWorkerRunner(
                        policy=self.policy,
                        checkpoint_store=store,
                        gateway=self._make_gateway(),
                    )
                    sdk = _ScriptedSDK([({}, ["DONE"])])
                    adapter = AgentS3SessionAdapter(sdk, engine_params=params)
                    task = TaskLease(
                        identity=_make_identity(attempt=1, lease_id=f"lease-{label}", lease_generation=1),
                        instruction="capturar tela",
                        allowed_domains=["example.com"],
                        allowed_field_ids=[],
                        allow_double_click=False,
                        max_steps=5,
                        max_duration_seconds=30,
                    )
                    outcome = runner.run_task(
                        task,
                        backend=_FakeBackend(),
                        snapshot_provider=lambda: {"url": "https://example.com/", "title": "Example"},
                        agent_adapter=adapter,
                        screenshot_bytes_provider=bad_provider,  # type: ignore[arg-type]
                    )
                    self.assertEqual(outcome.status, "failed")
                    self.assertEqual(outcome.classification, SCREENSHOT_CAPTURE_INVALID)
                    self.assertEqual(sdk.predict_calls, 0)
                    self.assertTrue(adapter.closed)

    def test_full_orchestration_structural_wiring_simulated_done_only(self) -> None:
        """TESTE SIMULADO DE INTEGRAÇÃO ESTRUTURAL (não valida SDK real nem Chromium/Xvfb reais).

        Conecta todos os componentes reais de orquestração sobre uma única instância
        `HeadedChromiumSession` com página em memória e SDK fake retornando apenas `DONE`.
        """
        import os
        from kaggle_worker.browser import (
            BrowserError,
            BrowserRuntimeConfig,
            HeadedChromiumSession,
            PlaywrightActionBackend,
        )

        class _FakeLocator:
            def __init__(self, count: int = 0, text: str = "", input_type: str = "text") -> None:
                self._count = count
                self._text = text
                self._input_type = input_type
                self.filled: list[str] = []

            def count(self) -> int:
                return self._count

            def inner_text(self, timeout: int = 3000) -> str:
                return self._text

            def get_attribute(self, name: str) -> str:
                return self._input_type if name == "type" else ""

            def fill(self, value: str) -> None:
                self.filled.append(value)

        class _FakeMouse:
            def __init__(self) -> None:
                self.clicks: list[tuple] = []
                self.moves: list[tuple] = []
                self.wheels: list[tuple] = []

            def click(self, x: int, y: int, click_count: int = 1) -> None:
                self.clicks.append((x, y, click_count))

            def move(self, x: int, y: int) -> None:
                self.moves.append((x, y))

            def wheel(self, dx: int, dy: int) -> None:
                self.wheels.append((dx, dy))

        class _FakeKeyboard:
            def __init__(self) -> None:
                self.presses: list[str] = []

            def press(self, key: str) -> None:
                self.presses.append(key)

        class _FakePage:
            def __init__(self) -> None:
                self.url = "https://example.com/"
                self.mouse = _FakeMouse()
                self.keyboard = _FakeKeyboard()
                self.screenshot_calls = 0
                self.pw_locator = _FakeLocator(count=1, input_type="password")

            def title(self) -> str:
                return "Example Domain"

            def screenshot(self, *, type: str = "png") -> bytes:
                self.screenshot_calls += 1
                assert type == "png"
                return _make_valid_png_bytes(4, 4)

            def locator(self, selector: str) -> _FakeLocator:
                if selector == 'input[type="password"]':
                    return _FakeLocator(count=0)
                if selector == "body":
                    return _FakeLocator(count=1, text="Example Domain content")
                if "secret_pw" in selector:
                    return self.pw_locator
                return _FakeLocator(count=0)

        class _FakeBrowser:
            def __init__(self) -> None:
                self.closed = False

            def close(self) -> None:
                self.closed = True

        class _FakeContext:
            def __init__(self) -> None:
                self.browser = _FakeBrowser()
                self.closed = False

            def close(self) -> None:
                self.closed = True

        prev_display = os.environ.get("DISPLAY")
        os.environ["DISPLAY"] = ":99"
        try:
            session = HeadedChromiumSession(
                BrowserRuntimeConfig(width=1920, height=1080, headless=False),
                expected_display=":99",
            )
            fake_page = _FakePage()
            fake_ctx = _FakeContext()
            session._context = fake_ctx
            session.page = fake_page

            backend = PlaywrightActionBackend(session, max_screenshot_bytes=1024 * 1024)
            self.assertIs(backend.session, session)
            self.assertIs(backend.session.page, fake_page)

            # Proteções do backend: seletor inseguro e campo password bloqueados.
            with self.assertRaises(BrowserError):
                backend.type_text("x", "bad\"]")
            with self.assertRaises(BrowserError):
                backend.type_text("x", "secret_pw")

            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                store = CheckpointStore(base / "ckpts", base / "arts")
                runner = EpisodicWorkerRunner(
                    policy=self.policy,
                    checkpoint_store=store,
                    gateway=self._make_gateway(),
                )
                sdk = _ScriptedSDK([({"reason": "pagina valida, sem acao mutavel"}, ["DONE"])])
                params = build_agent_s3_engine_params(
                    main_model_id="CONFIGURE_MAIN_MODEL_ID",
                    main_endpoint_url="CONFIGURE_MAIN_MODEL_HTTPS_ENDPOINT",
                    grounding_model_id="UI-TARS-1.5-7B",
                    grounding_endpoint_url="CONFIGURE_GROUNDING_HTTPS_ENDPOINT",
                )
                adapter = AgentS3SessionAdapter(sdk, engine_params=params)
                task = TaskLease(
                    identity=_make_identity(attempt=1, lease_id="lease-orch", lease_generation=1),
                    instruction="Observar pagina publica e concluir sem acoes mutaveis.",
                    allowed_domains=["example.com"],
                    allowed_field_ids=[],
                    allow_double_click=False,
                    max_steps=3,
                    max_duration_seconds=30,
                )
                try:
                    outcome = runner.run_task(
                        task,
                        backend=backend,
                        snapshot_provider=session.read_page_snapshot,
                        agent_adapter=adapter,
                        screenshot_bytes_provider=lambda: session.capture_screenshot_png_bytes(
                            max_bytes=1024 * 1024
                        ),
                    )
                    self.assertEqual(outcome.status, "completed")
                    self.assertEqual(outcome.classification, "ok")
                    self.assertFalse(outcome.reused_live_session)
                    self.assertEqual(sdk.predict_calls, 1)
                    self.assertIsInstance(sdk.received_screenshots[0], bytes)
                    self.assertTrue(sdk.received_screenshots[0].startswith(b"\x89PNG\r\n\x1a\n"))
                    # Nenhuma ação mutável disparada no navegador durante run_task().
                    self.assertEqual(fake_page.mouse.clicks, [])
                    self.assertEqual(fake_page.mouse.wheels, [])
                    self.assertEqual(fake_page.keyboard.presses, [])
                    # Mesma sessão utilizada e adaptador encerrado corretamente.
                    self.assertGreaterEqual(fake_page.screenshot_calls, 1)
                    self.assertTrue(adapter.closed)

                    # Validações diretas do contrato de PlaywrightActionBackend (antes do close).
                    with self.assertRaises(BrowserError):
                        backend.click(10, 20, clicks=3)
                    with self.assertRaises(BrowserError):
                        backend.click(10, 20, clicks=True)
                    with self.assertRaises(BrowserError):
                        backend.press_key("ctrl+c")
                    os.environ["DISPLAY"] = ":42"
                    try:
                        with self.assertRaises(BrowserError):
                            backend.click(10, 20)
                    finally:
                        os.environ["DISPLAY"] = ":99"
                    shot_ref = backend.screenshot()
                    self.assertTrue(shot_ref.startswith("playwright_session_step_"))
                    backend.scroll(10, 20, 0, 120)
                    backend.press_key("enter")
                    self.assertEqual(fake_page.mouse.wheels, [(0, 120)])
                    self.assertEqual(fake_page.keyboard.presses, ["Enter"])
                finally:
                    session.close()

                self.assertTrue(fake_ctx.closed)
                self.assertTrue(fake_ctx.browser.closed)
                self.assertIsNone(session.page)
        finally:
            if prev_display is None:
                os.environ.pop("DISPLAY", None)
            else:
                os.environ["DISPLAY"] = prev_display


if __name__ == "__main__":
    unittest.main()
