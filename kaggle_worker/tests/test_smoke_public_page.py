"""Smoke test em página pública controlada (desabilitado sem autorização de rede)."""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kaggle_worker.allowlist_executor import AllowlistExecutor  # noqa: E402
from kaggle_worker.browser import BrowserRuntimeConfig, HeadedChromiumSession  # noqa: E402
from kaggle_worker.display import VirtualDisplaySession  # noqa: E402

RUN_PUBLIC_SMOKE = os.environ.get("KW_RUN_PUBLIC_SMOKE") == "1"


class TestSmokePublicPage(unittest.TestCase):
    @unittest.skipUnless(
        RUN_PUBLIC_SMOKE,
        "Smoke test em página pública desabilitado (defina KW_RUN_PUBLIC_SMOKE=1 em sessão Kaggle autorizada).",
    )
    def test_navigate_public_example_page(self) -> None:
        policy = json.loads((ROOT / "config" / "allowlist.policy.json").read_text(encoding="utf-8"))
        domains = policy["navigation"]["smoke_test_public_domains"]
        executor = AllowlistExecutor(policy, allowed_domains_override=domains)
        cmd = executor.validate({"action": "navigate", "params": {"url": "https://example.com/"}})

        with VirtualDisplaySession(width=1920, height=1080, color_depth=24) as disp:
            cfg = BrowserRuntimeConfig(width=1920, height=1080, headless=False)
            with HeadedChromiumSession(cfg, expected_display=disp.display_env or "") as browser:
                browser.page.goto(cmd.params["url"], wait_until="domcontentloaded")
                snap = browser.read_page_snapshot()
                self.assertIn("Example", snap["title"])


if __name__ == "__main__":
    unittest.main()
