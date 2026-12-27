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

from kaggle_worker.agent_s3_adapter import check_agent_s3_imports  # noqa: E402
from kaggle_worker.browser import BrowserRuntimeConfig, HeadedChromiumSession  # noqa: E402
from kaggle_worker.display import VirtualDisplaySession  # noqa: E402
from kaggle_worker.preflight import run_preflight  # noqa: E402

RUN_ENV_TESTS = os.environ.get("KW_RUN_INTEGRATION_TESTS") == "1"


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

    @unittest.skipUnless(RUN_ENV_TESTS, "Import check real do Agent S3 aguarda instalação do lockfile no Kaggle.")
    def test_agent_s3_imports_and_version(self) -> None:
        result = check_agent_s3_imports(
            expected_version="0.3.2",
            enable_local_env=False,
            execute_model_code=False,
        )
        self.assertTrue(result.ok, msg=f"Agent S3 import check falhou: {result.notes}")


if __name__ == "__main__":
    unittest.main()
