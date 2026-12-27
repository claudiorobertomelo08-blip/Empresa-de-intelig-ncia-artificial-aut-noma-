"""Testes de validação de configuração não secreta, contrato do gateway e notebook-base."""

from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kaggle_worker.config import ConfigValidationError, load_worker_config, validate_worker_config  # noqa: E402
from kaggle_worker.gateway_client import GatewayClient, GatewayConfig, GatewayContractError  # noqa: E402


class TestConfigAndContracts(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg_path = ROOT / "config" / "worker.config.json"
        self.cfg = load_worker_config(self.cfg_path, require_resolved_endpoints=False)

    def test_default_config_matches_consolidated_architecture(self) -> None:
        self.assertEqual(self.cfg.display_width, 1920)
        self.assertEqual(self.cfg.display_height, 1080)
        self.assertFalse(self.cfg.browser_headless)
        self.assertFalse(self.cfg.enable_local_env)
        self.assertFalse(self.cfg.raw["models"]["grounding_model"]["kaggle_gpu_validated"])
        self.assertFalse(self.cfg.raw["models"]["require_paid_provider"])

    def test_rejects_enable_local_env_and_direct_postgres(self) -> None:
        bad_env = copy.deepcopy(self.cfg.raw)
        bad_env["agent_s3"]["enable_local_env"] = True
        with self.assertRaises(ConfigValidationError):
            validate_worker_config(bad_env)

        bad_db = copy.deepcopy(self.cfg.raw)
        bad_db["gateway"]["base_url"] = "postgresql://user:pass@db:5432/eda"
        with self.assertRaises(ConfigValidationError):
            validate_worker_config(bad_db)

    def test_gateway_requires_https_and_rejects_db_url(self) -> None:
        with self.assertRaises(GatewayContractError):
            GatewayClient(
                GatewayConfig(
                    base_url="http://insecure.local",
                    worker_id="w1",
                    endpoints=self.cfg.raw["gateway"]["endpoints"],
                ),
                dry_run=True,
            )

        gw = GatewayClient(
            GatewayConfig(
                base_url=self.cfg.raw["gateway"]["base_url"],
                worker_id="w1",
                endpoints=self.cfg.raw["gateway"]["endpoints"],
            ),
            dry_run=True,
        )
        preview = gw.claim_task({"resolution": "1920x1080"})
        self.assertTrue(preview["dry_run"])

    def test_requirements_in_contains_exact_direct_pins(self) -> None:
        req_text = (ROOT / "requirements.in").read_text(encoding="utf-8")
        for pin in ("gui-agents==0.3.2", "playwright==1.66.1", "PyVirtualDisplay==3.0"):
            self.assertIn(pin, req_text)

    def test_notebook_json_and_python_cells_parse(self) -> None:
        nb_path = ROOT / "notebooks" / "kaggle_worker_base.ipynb"
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        self.assertEqual(nb["nbformat"], 4)
        self.assertGreaterEqual(len(nb["cells"]), 12)
        for idx, cell in enumerate(nb["cells"]):
            if cell["cell_type"] == "code":
                src = "".join(cell["source"])
                compile(src, f"{nb_path.name}#cell-{idx}", "exec")


if __name__ == "__main__":
    unittest.main()
