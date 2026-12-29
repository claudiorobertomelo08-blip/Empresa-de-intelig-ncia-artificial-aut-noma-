"""Testes de integração de ambiente (executar apenas no runtime Kaggle/Linux preparado).

Neste ambiente isolado de preparação, os testes que exigem Xvfb, PyAutoGUI, Chromium
ou gui-agents==0.3.2 são pulados explicitamente via `skipTest` (nunca falsificados).
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kaggle_worker.agent_s3_adapter import (  # noqa: E402
    AgentS3Observation,
    AgentS3SessionAdapter,
    build_agent_s3_engine_params,
    check_agent_s3_imports,
)
from kaggle_worker.allowlist_executor import AllowlistExecutor  # noqa: E402
from kaggle_worker.browser import BrowserRuntimeConfig, HeadedChromiumSession  # noqa: E402
from kaggle_worker.config import load_allowlist_policy, load_worker_config  # noqa: E402
from kaggle_worker.display import VirtualDisplaySession  # noqa: E402
from kaggle_worker.model_endpoints import load_model_specs, probe_model_endpoint  # noqa: E402
from kaggle_worker.preflight import run_preflight  # noqa: E402
from kaggle_worker.secrets_loader import build_secret_handle  # noqa: E402

RUN_ENV_TESTS = os.environ.get("KW_RUN_INTEGRATION_TESTS") == "1"
RUN_REAL_SDK_TEST = os.environ.get("KW_RUN_REAL_SDK_TEST") == "1"


class TestEnvironmentIntegration(unittest.TestCase):
    def test_preflight_runs_without_error(self) -> None:
        report = run_preflight(ROOT)
        self.assertTrue(report.python_version)
        self.assertIsInstance(report.python_accepted, bool)
        self.assertIsInstance(report.python_preferred, bool)
        self.assertIsInstance(report.blocking_issues, list)
        for binary in ("Xvfb", "scrot", "gnome-screenshot", "xauth"):
            self.assertIn(binary, report.binaries)
        install_script = (ROOT / "scripts" / "install_system_deps.sh").read_text(encoding="utf-8")
        self.assertIn('"gnome-screenshot"', install_script)
        self.assertIn('DRY_RUN="${DRY_RUN:-1}"', install_script)

    @unittest.skipUnless(RUN_ENV_TESTS, "Execução real de Xvfb/PyAutoGUI desabilitada (KW_RUN_INTEGRATION_TESTS!=1).")
    def test_xvfb_resolution_and_pyautogui_capture(self) -> None:
        import stat

        prev_display = os.environ.get("DISPLAY")
        prev_xauth = os.environ.get("XAUTHORITY")
        prev_authfile = os.environ.get("AUTHFILE")
        created_xauth: Path | None = None

        with VirtualDisplaySession(width=1920, height=1080, color_depth=24) as session:
            self.assertTrue(session.is_alive)
            self.assertIsNotNone(session.display_env)
            self.assertTrue((session.display_env or "").startswith(":"))
            self.assertIsNotNone(session.xauthority_path)
            created_xauth = Path(session.xauthority_path or "")
            self.assertTrue(created_xauth.is_file())
            self.assertGreater(created_xauth.stat().st_size, 0)
            self.assertEqual(stat.S_IMODE(created_xauth.stat().st_mode), 0o600)
            self.assertEqual(os.environ.get("XAUTHORITY"), str(created_xauth))
            self.assertEqual(os.environ.get("AUTHFILE"), str(created_xauth))

            status = session.verify_pyautogui_capture()
            self.assertTrue(status.capture_ok)
            self.assertEqual(status.captured_size, (1920, 1080))
            self.assertEqual(status.xauthority_path, str(created_xauth))

        self.assertFalse(session.is_alive)
        self.assertIsNotNone(created_xauth)
        self.assertFalse(created_xauth.exists())
        self.assertEqual(os.environ.get("DISPLAY"), prev_display)
        self.assertEqual(os.environ.get("XAUTHORITY"), prev_xauth)
        self.assertEqual(os.environ.get("AUTHFILE"), prev_authfile)

    @unittest.skipUnless(RUN_ENV_TESTS, "Execução real do Chromium desabilitada (KW_RUN_INTEGRATION_TESTS!=1).")
    def test_chromium_headed_shares_same_display(self) -> None:
        with VirtualDisplaySession(width=1920, height=1080, color_depth=24) as disp:
            cfg = BrowserRuntimeConfig(width=1920, height=1080, headless=False)
            with HeadedChromiumSession(
                cfg,
                expected_display=disp.display_env or "",
                expected_xauthority=disp.xauthority_path,
            ) as browser:
                self.assertIsNotNone(browser.page)
                snap = browser.read_page_snapshot()
                self.assertIn("url", snap)
                png_bytes = browser.capture_screenshot_png_bytes()
                self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

    @unittest.skipUnless(
        RUN_ENV_TESTS,
        "PENDENTE (ambiente Linux): orquestração real com Xvfb + Chromium + PlaywrightActionBackend "
        "(resposta DONE simulada, zero ações mutáveis) exige KW_RUN_INTEGRATION_TESTS=1.",
    )
    def test_real_browser_orchestration_without_mutating_actions(self) -> None:
        """Valida ambiente Linux + navegador real com SDK SIMULADO retornando apenas DONE.

        NÃO comprova integração real com `gui-agents==0.3.2` (use `test_real_agent_s3_sdk_end_to_end_pipeline`).
        """
        import tempfile
        from kaggle_worker.browser import PlaywrightActionBackend
        from kaggle_worker.checkpoint import CheckpointStore
        from kaggle_worker.gateway_client import GatewayClient, GatewayConfig, LeaseIdentity
        from kaggle_worker.worker_runner import EpisodicWorkerRunner, TaskLease

        class _DoneOnlySimulatedSDK:
            def __init__(self) -> None:
                self.received_png: bytes | None = None

            def reset(self) -> None:
                pass

            def predict(self, instruction: str, observation: dict) -> tuple[dict, list]:
                self.received_png = observation.get("screenshot")
                return {"reason": "teste estrutural sem acoes mutaveis"}, ["DONE"]

        worker_cfg = load_worker_config(ROOT / "config" / "worker.config.json", require_resolved_endpoints=False)
        policy = load_allowlist_policy(ROOT / "config" / "allowlist.policy.json")
        fake_sdk = _DoneOnlySimulatedSDK()
        params = build_agent_s3_engine_params(
            main_model_id="CONFIGURE_MAIN_MODEL_ID",
            main_endpoint_url="CONFIGURE_MAIN_MODEL_HTTPS_ENDPOINT",
            grounding_model_id="UI-TARS-1.5-7B",
            grounding_endpoint_url="CONFIGURE_GROUNDING_HTTPS_ENDPOINT",
            display_width=worker_cfg.display_width,
            display_height=worker_cfg.display_height,
            platform=str(worker_cfg.raw["agent_s3"]["platform"]),
        )
        adapter = AgentS3SessionAdapter(fake_sdk, engine_params=params)
        max_png = int(worker_cfg.raw["artifacts_and_logs"]["max_screenshot_bytes"])

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            gw = GatewayClient(
                GatewayConfig(
                    base_url=worker_cfg.raw["gateway"]["base_url"],
                    worker_id="env-orch-test",
                    endpoints=worker_cfg.raw["gateway"]["endpoints"],
                ),
                dry_run=True,
            )
            runner = EpisodicWorkerRunner(
                policy=policy,
                checkpoint_store=CheckpointStore(base / "ckpts", base / "arts"),
                gateway=gw,
                max_screenshot_bytes=max_png,
            )
            task = TaskLease(
                identity=LeaseIdentity(
                    task_id="env-orch-001",
                    workflow_id="wf-env-orch",
                    idempotency_key="idem-env-orch-001",
                    attempt=1,
                    lease_id="lease-env-orch-1",
                    lease_generation=1,
                ),
                instruction="Ler estado da pagina atual e retornar DONE sem acoes mutaveis.",
                allowed_domains=list(policy["navigation"]["smoke_test_public_domains"]),
                allowed_field_ids=[],
                allow_double_click=False,
                max_steps=2,
                max_duration_seconds=30,
            )
            with VirtualDisplaySession(
                width=worker_cfg.display_width,
                height=worker_cfg.display_height,
                color_depth=24,
            ) as disp:
                bcfg = BrowserRuntimeConfig(
                    width=worker_cfg.display_width,
                    height=worker_cfg.display_height,
                    headless=False,
                )
                with HeadedChromiumSession(
                    bcfg,
                    expected_display=disp.display_env or "",
                    expected_xauthority=disp.xauthority_path,
                ) as browser:
                    backend = PlaywrightActionBackend(browser, max_screenshot_bytes=max_png)
                    outcome = runner.run_task(
                        task,
                        backend=backend,
                        snapshot_provider=browser.read_page_snapshot,
                        agent_adapter=adapter,
                        screenshot_bytes_provider=lambda: browser.capture_screenshot_png_bytes(
                            max_bytes=max_png
                        ),
                    )
                    self.assertEqual(outcome.status, "completed")
                    self.assertIsInstance(fake_sdk.received_png, bytes)
                    self.assertTrue(fake_sdk.received_png.startswith(b"\x89PNG\r\n\x1a\n"))
                    self.assertTrue(adapter.closed)

    @unittest.skipUnless(RUN_ENV_TESTS, "Import check real do Agent S3 aguarda instalação do lockfile no Kaggle.")
    def test_agent_s3_imports_and_version(self) -> None:
        result = check_agent_s3_imports(
            expected_version="0.3.2",
            enable_local_env=False,
            execute_model_code=False,
        )
        self.assertTrue(result.ok, msg=f"Agent S3 import check falhou: {result.notes}")

    @unittest.skipUnless(
        RUN_REAL_SDK_TEST,
        "PENDENTE: integração real com gui-agents==0.3.2 (sem mocks) exige KW_RUN_REAL_SDK_TEST=1 "
        "em ambiente Linux/Kaggle com SDK instalado, Xvfb/Chromium, endpoints HTTPS, credenciais e GPU.",
    )
    def test_real_agent_s3_sdk_end_to_end_pipeline(self) -> None:
        """Validação REAL (ZERO mocks) dos 8 passos do ciclo completo do Agent S3.

        Não executa ações mutáveis externas: apenas valida a decisão pela allowlist.
        Classifica explicitamente como pendente (`skipTest`) se endpoint, credencial ou GPU
        estiverem ausentes, sem nunca simular sucesso com objetos fake.
        """
        worker_cfg = load_worker_config(ROOT / "config" / "worker.config.json", require_resolved_endpoints=False)
        policy = load_allowlist_policy(ROOT / "config" / "allowlist.policy.json")

        # 1 e 2) Versão exata gui-agents==0.3.2 + import real de AgentS3 e OSWorldACI.
        import_check = check_agent_s3_imports(
            expected_version="0.3.2",
            enable_local_env=False,
            execute_model_code=False,
        )
        self.assertTrue(import_check.ok, msg=f"SDK real incompatível/ausente: {import_check.notes}")

        main_spec, grounding_spec = load_model_specs(worker_cfg.raw)
        main_status = probe_model_endpoint(main_spec, allow_network=True)
        ground_status = probe_model_endpoint(grounding_spec, allow_network=True)
        if not main_status.configured or not main_status.reachable:
            self.skipTest(f"PENDENTE (endpoint principal): {main_status.reason}")
        if not ground_status.configured or not ground_status.reachable:
            self.skipTest(f"PENDENTE (endpoint grounding): {ground_status.reason}")

        preflight = run_preflight(ROOT)
        if not preflight.nvidia_device_present and not grounding_spec.kaggle_gpu_validated:
            self.skipTest("PENDENTE: GPU não detectada e grounding local não validado.")

        main_key = build_secret_handle(main_spec.api_key_secret_name, allow_env_fallback=True)
        ground_key = build_secret_handle(grounding_spec.api_key_secret_name, allow_env_fallback=True)
        try:
            main_api_key = main_key.resolve()
            ground_api_key = ground_key.resolve()
        except Exception as exc:
            self.skipTest(f"PENDENTE (credencial ausente): {exc}")

        from gui_agents.s3.agents.agent_s import AgentS3  # type: ignore[import-not-found]
        from gui_agents.s3.agents.grounding import OSWorldACI  # type: ignore[import-not-found]

        # 4) Endpoints separados explicitamente configurados e flags de segurança preservadas.
        engine_params = build_agent_s3_engine_params(
            main_model_id=main_spec.model_id,
            main_endpoint_url=main_spec.endpoint_url,
            grounding_model_id=grounding_spec.model_id,
            grounding_endpoint_url=grounding_spec.endpoint_url,
            display_width=worker_cfg.display_width,
            display_height=worker_cfg.display_height,
            platform=str(worker_cfg.raw["agent_s3"]["platform"]),
        )
        self.assertIsNone(engine_params["safety_flags"]["env"])
        self.assertFalse(engine_params["safety_flags"]["enable_local_env"])
        self.assertFalse(engine_params["safety_flags"]["execute_model_code"])
        self.assertEqual(engine_params["engine_params"]["base_url"], main_spec.endpoint_url)
        self.assertEqual(engine_params["engine_params_for_grounding"]["base_url"], grounding_spec.endpoint_url)
        main_ep = dict(engine_params["engine_params"], api_key=main_api_key)
        ground_ep = dict(engine_params["engine_params_for_grounding"], api_key=ground_api_key)

        # 3) Construção real do OSWorldACI com env=None.
        grounding_agent = OSWorldACI(
            env=None,
            platform=str(worker_cfg.raw["agent_s3"]["platform"]),
            engine_params_for_generation=main_ep,
            engine_params_for_grounding=ground_ep,
            width=worker_cfg.display_width,
            height=worker_cfg.display_height,
        )
        real_agent = AgentS3(
            main_ep,
            grounding_agent,
            platform=str(worker_cfg.raw["agent_s3"]["platform"]),
            max_trajectory_length=8,
            enable_reflection=True,
        )
        adapter = AgentS3SessionAdapter(
            real_agent,
            engine_params=engine_params,
            enable_local_env=False,
            execute_model_code=False,
            max_screenshot_bytes=int(worker_cfg.raw["artifacts_and_logs"]["max_screenshot_bytes"]),
            max_raw_action_chars=int(worker_cfg.raw["agent_s3"]["max_raw_action_chars"]),
            max_x=worker_cfg.display_width - 1,
            max_y=worker_cfg.display_height - 1,
        )
        executor = AllowlistExecutor(
            policy,
            allowed_domains_override=policy["navigation"]["smoke_test_public_domains"],
            allowed_field_ids=[],
            allow_double_click=False,
        )

        # 5, 6, 7 e 8) Screenshot PNG real -> predict() real -> tradução AST segura -> allowlist (sem executar ação mutável).
        with VirtualDisplaySession(
            width=worker_cfg.display_width,
            height=worker_cfg.display_height,
            color_depth=24,
        ) as disp:
            bcfg = BrowserRuntimeConfig(
                width=worker_cfg.display_width,
                height=worker_cfg.display_height,
                headless=False,
            )
            with HeadedChromiumSession(
                bcfg,
                expected_display=disp.display_env or "",
                expected_xauthority=disp.xauthority_path,
            ) as browser:
                png_bytes = browser.capture_screenshot_png_bytes(
                    max_bytes=int(worker_cfg.raw["artifacts_and_logs"]["max_screenshot_bytes"])
                )
                obs = AgentS3Observation(
                    step_index=0,
                    screenshot_ref="real_integration_0.png",
                    screenshot_bytes=png_bytes,
                    url=str(browser.page.url or "about:blank"),
                    title=str(browser.page.title() or ""),
                    untrusted_text_sample="",
                )
                try:
                    decision = adapter.request_next_decision(
                        instruction="Analise a tela atual e retorne DONE se nenhuma ação for necessária.",
                        observation=obs,
                    )
                finally:
                    adapter.close()
                self.assertIn(decision.kind, ("action", "done", "fail"))
                self.assertIn(decision.source_format, ("pyautogui_ast", "sentinel", "structured_dict"))
                if decision.kind == "action":
                    cmd = executor.validate(decision.action_payload or {})
                    self.assertIn(cmd.action, executor.allowed_actions)


class TestVirtualDisplayXauthUnit(unittest.TestCase):
    """Testes unitários simulados (sem Xvfb/PyAutoGUI reais) da autenticação X11/Xauthority."""

    def test_start_enables_use_xauth_enforces_0600_and_cleans_up(self) -> None:
        import stat
        import tempfile
        import types
        from unittest import mock

        created: dict[str, object] = {}

        class _FakeDisplay:
            def __init__(self, **kwargs) -> None:
                created["kwargs"] = kwargs
                self.display = 1001
                self._alive = False
                self._xauth_file: str | None = None

            def start(self) -> None:
                self._alive = True
                fd, name = tempfile.mkstemp(prefix="PyVirtualDisplay.", suffix=".Xauthority")
                os.write(fd, b"dummy-xauth-cookie")
                os.close(fd)
                os.chmod(name, 0o644)  # força VirtualDisplaySession a restringir para 0600
                self._xauth_file = name
                os.environ["XAUTHORITY"] = name
                os.environ["AUTHFILE"] = name
                created["xauth_file"] = name

            def is_alive(self) -> bool:
                return self._alive

            def stop(self) -> None:
                self._alive = False
                if self._xauth_file and os.path.exists(self._xauth_file):
                    os.unlink(self._xauth_file)
                created["stopped"] = True

        fake_pvd = types.ModuleType("pyvirtualdisplay")
        fake_pvd.Display = _FakeDisplay  # type: ignore[attr-defined]

        with (
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch.dict(sys.modules, {"pyvirtualdisplay": fake_pvd}),
            mock.patch("kaggle_worker.display.shutil.which", return_value="/usr/bin/xauth"),
        ):
            with VirtualDisplaySession(width=1920, height=1080, color_depth=24) as session:
                self.assertTrue(created["kwargs"]["use_xauth"])
                self.assertEqual(created["kwargs"]["backend"], "xvfb")
                self.assertTrue(session.is_alive)
                self.assertEqual(session.display_env, ":1001")
                self.assertEqual(os.environ.get("DISPLAY"), ":1001")
                xauth_path = str(created["xauth_file"])
                self.assertEqual(session.xauthority_path, xauth_path)
                self.assertEqual(os.environ.get("XAUTHORITY"), xauth_path)
                self.assertEqual(os.environ.get("AUTHFILE"), xauth_path)
                self.assertEqual(stat.S_IMODE(os.stat(xauth_path).st_mode), 0o600)

            self.assertTrue(created.get("stopped"))
            self.assertFalse(session.is_alive)
            self.assertFalse(os.path.exists(str(created["xauth_file"])))
            self.assertNotIn("DISPLAY", os.environ)
            self.assertNotIn("XAUTHORITY", os.environ)
            self.assertNotIn("AUTHFILE", os.environ)

    def test_start_fails_closed_when_xauth_binary_missing(self) -> None:
        from unittest import mock
        from kaggle_worker.display import DisplayError

        with (
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch("kaggle_worker.display.shutil.which", return_value=None),
        ):
            session = VirtualDisplaySession()
            with self.assertRaises(DisplayError):
                session.start()
            self.assertFalse(session.is_alive)
            self.assertIsNone(session.xauthority_path)

    def test_start_cleans_up_empty_xauth_and_restores_previous_env(self) -> None:
        import tempfile
        import types
        from unittest import mock
        from kaggle_worker.display import DisplayError

        leaked: dict[str, object] = {}

        class _BrokenDisplay:
            def __init__(self, **kwargs) -> None:
                self.display = 1002
                self._alive = False

            def start(self) -> None:
                self._alive = True
                fd, name = tempfile.mkstemp(prefix="PyVirtualDisplay.", suffix=".Xauthority")
                os.close(fd)  # vazio propositalmente (simula falha silenciosa do xauth add)
                os.environ["XAUTHORITY"] = name
                os.environ["AUTHFILE"] = name
                leaked["path"] = name

            def is_alive(self) -> bool:
                return self._alive

            def stop(self) -> None:
                self._alive = False
                leaked["stopped"] = True
                raise TypeError("simula bug _clear_xauth com path None")

        fake_pvd = types.ModuleType("pyvirtualdisplay")
        fake_pvd.Display = _BrokenDisplay  # type: ignore[attr-defined]
        base_env = {"DISPLAY": ":0", "XAUTHORITY": "/tmp/orig_user_auth", "AUTHFILE": "/tmp/orig_auth"}

        with (
            mock.patch.dict(os.environ, base_env, clear=True),
            mock.patch.dict(sys.modules, {"pyvirtualdisplay": fake_pvd}),
            mock.patch("kaggle_worker.display.shutil.which", return_value="/usr/bin/xauth"),
        ):
            session = VirtualDisplaySession()
            with self.assertRaises(DisplayError):
                session.start()
            self.assertTrue(leaked.get("stopped"))
            self.assertFalse(os.path.exists(str(leaked["path"])))
            self.assertEqual(os.environ.get("DISPLAY"), ":0")
            self.assertEqual(os.environ.get("XAUTHORITY"), "/tmp/orig_user_auth")
            self.assertEqual(os.environ.get("AUTHFILE"), "/tmp/orig_auth")

    def test_verify_pyautogui_capture_checks_xauth_and_closes_image(self) -> None:
        import tempfile
        import types
        from unittest import mock
        from kaggle_worker.display import DisplayError

        closed = {"flag": False}

        class _FakeImage:
            width = 1920
            height = 1080

            def close(self) -> None:
                closed["flag"] = True

        fake_pg = types.ModuleType("pyautogui")
        fake_pg.size = lambda: (1920, 1080)  # type: ignore[attr-defined]
        fake_pg.screenshot = lambda: _FakeImage()  # type: ignore[attr-defined]

        with tempfile.NamedTemporaryFile(prefix="PyVirtualDisplay.", suffix=".Xauthority") as tf:
            tf.write(b"cookie")
            tf.flush()
            session = VirtualDisplaySession(width=1920, height=1080, color_depth=24)
            session.display_env = ":1003"
            session.xauthority_path = tf.name

            with (
                mock.patch.dict(os.environ, {"DISPLAY": ":1003", "XAUTHORITY": "/wrong"}, clear=True),
                mock.patch.dict(sys.modules, {"pyautogui": fake_pg}),
            ):
                with self.assertRaises(DisplayError):
                    session.verify_pyautogui_capture()

            with (
                mock.patch.dict(os.environ, {"DISPLAY": ":1003", "XAUTHORITY": tf.name}, clear=True),
                mock.patch.dict(sys.modules, {"pyautogui": fake_pg}),
            ):
                status = session.verify_pyautogui_capture()
                self.assertTrue(status.capture_ok)
                self.assertEqual(status.captured_size, (1920, 1080))
                self.assertEqual(status.xauthority_path, tf.name)
                self.assertTrue(closed["flag"])

    def test_headed_chromium_forwards_xauthority_and_rejects_mismatch(self) -> None:
        import types
        from unittest import mock
        from kaggle_worker.browser import BrowserError

        captured_launch: dict[str, object] = {}

        class _FakeContext:
            browser = None

            def set_default_navigation_timeout(self, _ms: int) -> None:
                pass

            def set_default_timeout(self, _ms: int) -> None:
                pass

            def new_page(self) -> object:
                return object()

            def close(self) -> None:
                pass

        class _FakeBrowser:
            def new_context(self, **_kwargs) -> _FakeContext:
                return _FakeContext()

            def close(self) -> None:
                pass

        class _FakeChromium:
            def launch(self, **kwargs) -> _FakeBrowser:
                captured_launch["kwargs"] = kwargs
                return _FakeBrowser()

        class _FakePW:
            chromium = _FakeChromium()

            def stop(self) -> None:
                pass

        class _FakeSyncPW:
            def start(self) -> _FakePW:
                return _FakePW()

        fake_pw_mod = types.ModuleType("playwright.sync_api")
        fake_pw_mod.sync_playwright = lambda: _FakeSyncPW()  # type: ignore[attr-defined]
        fake_pw_pkg = types.ModuleType("playwright")

        cfg = BrowserRuntimeConfig(width=1920, height=1080, headless=False)
        with (
            mock.patch.dict(os.environ, {"DISPLAY": ":1004", "XAUTHORITY": "/tmp/a.Xauthority"}, clear=True),
            mock.patch.dict(sys.modules, {"playwright": fake_pw_pkg, "playwright.sync_api": fake_pw_mod}),
        ):
            bad_session = HeadedChromiumSession(
                cfg, expected_display=":1004", expected_xauthority="/tmp/other.Xauthority"
            )
            with self.assertRaises(BrowserError):
                bad_session.start()

            with HeadedChromiumSession(
                cfg, expected_display=":1004", expected_xauthority="/tmp/a.Xauthority"
            ) as good_session:
                self.assertIsNotNone(good_session.page)
                self.assertEqual(
                    captured_launch["kwargs"]["env"],
                    {"DISPLAY": ":1004", "XAUTHORITY": "/tmp/a.Xauthority"},
                )


if __name__ == "__main__":
    unittest.main()
