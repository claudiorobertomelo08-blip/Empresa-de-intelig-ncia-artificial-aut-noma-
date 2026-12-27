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

    @unittest.skipUnless(RUN_ENV_TESTS, "Execução real de Xvfb/PyAutoGUI desabilitada (KW_RUN_INTEGRATION_TESTS!=1).")
    def test_xvfb_resolution_and_pyautogui_capture(self) -> None:
        with VirtualDisplaySession(width=1920, height=1080, color_depth=24) as session:
            status = session.verify_pyautogui_capture()
            self.assertTrue(status.capture_ok)
            self.assertEqual(status.captured_size, (1920, 1080))

    @unittest.skipUnless(RUN_ENV_TESTS, "Execução real do Chromium desabilitada (KW_RUN_INTEGRATION_TESTS!=1).")
    def test_chromium_headed_shares_same_display(self) -> None:
        with VirtualDisplaySession(width=1920, height=1080, color_depth=24) as disp:
            cfg = BrowserRuntimeConfig(width=1920, height=1080, headless=False)
            with HeadedChromiumSession(cfg, expected_display=disp.display_env or "") as browser:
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
                with HeadedChromiumSession(bcfg, expected_display=disp.display_env or "") as browser:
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
        if not preflight.gpu_detected and not grounding_spec.kaggle_gpu_validated:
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
            with HeadedChromiumSession(bcfg, expected_display=disp.display_env or "") as browser:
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


if __name__ == "__main__":
    unittest.main()
