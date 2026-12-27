"""Testes de configuração não secreta, 6 rotas oficiais do Teste 18, política Python e notebook."""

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

from kaggle_worker.config import (  # noqa: E402
    ALLOWED_PROTOTYPE_ACTIONS,
    OFFICIAL_GATEWAY_ENDPOINTS,
    REQUIRED_CONTRACT_FIELDS,
    ConfigValidationError,
    load_allowlist_policy,
    load_worker_config,
    validate_worker_config,
)
from kaggle_worker.gateway_client import (  # noqa: E402
    GatewayClient,
    GatewayConfig,
    GatewayContractError,
    LeaseIdentity,
)
from kaggle_worker.preflight import evaluate_python_version  # noqa: E402


class TestConfigAndContracts(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg_path = ROOT / "config" / "worker.config.json"
        self.policy_path = ROOT / "config" / "allowlist.policy.json"
        self.cfg = load_worker_config(self.cfg_path, require_resolved_endpoints=False)

    def test_default_config_matches_consolidated_architecture(self) -> None:
        self.assertEqual(self.cfg.display_width, 1920)
        self.assertEqual(self.cfg.display_height, 1080)
        self.assertFalse(self.cfg.browser_headless)
        self.assertFalse(self.cfg.enable_local_env)
        self.assertFalse(self.cfg.raw["models"]["grounding_model"]["kaggle_gpu_validated"])
        self.assertFalse(self.cfg.raw["models"]["require_paid_provider"])
        self.assertEqual(self.cfg.raw["python_policy"]["preferred"], "3.11")
        self.assertEqual(self.cfg.raw["python_policy"]["accepted"], ["3.11", "3.12"])

    def test_exact_six_official_gateway_routes(self) -> None:
        expected = {
            "claim": "/v1/worker/claim",
            "heartbeat": "/v1/worker/heartbeat",
            "checkpoint": "/v1/worker/checkpoint",
            "complete": "/v1/worker/complete",
            "fail": "/v1/worker/fail",
            "release": "/v1/worker/release",
        }
        self.assertEqual(OFFICIAL_GATEWAY_ENDPOINTS, expected)
        self.assertEqual(self.cfg.raw["gateway"]["endpoints"], expected)

        bad_routes = copy.deepcopy(self.cfg.raw)
        bad_routes["gateway"]["endpoints"]["block"] = "/v1/worker/block"
        with self.assertRaises(ConfigValidationError):
            validate_worker_config(bad_routes)

    def test_contract_fields_present_in_all_gateway_calls(self) -> None:
        self.assertEqual(
            tuple(self.cfg.raw["gateway"]["required_contract_fields"]),
            REQUIRED_CONTRACT_FIELDS,
        )
        gw = GatewayClient(
            GatewayConfig(
                base_url=self.cfg.raw["gateway"]["base_url"],
                worker_id="w1",
                endpoints=self.cfg.raw["gateway"]["endpoints"],
            ),
            dry_run=True,
        )
        claim_res = gw.claim(capabilities={"resolution": "1920x1080"}, idempotency_key="idem-1")
        self.assertEqual(claim_res["method"], "POST")
        self.assertTrue(claim_res["url"].endswith("/v1/worker/claim"))

        lease = LeaseIdentity(
            task_id="t1",
            workflow_id="wf1",
            idempotency_key="idem-1",
            attempt=1,
            lease_id="l1",
            lease_generation=1,
        )
        for call_res, suffix in (
            (gw.heartbeat(lease, step_index=0), "/v1/worker/heartbeat"),
            (gw.checkpoint(lease, checkpoint_payload={"step": 0}), "/v1/worker/checkpoint"),
            (gw.complete(lease, summary={"ok": True}), "/v1/worker/complete"),
            (gw.fail(lease, reason="erro", classification="needs_reconciliation"), "/v1/worker/fail"),
            (gw.release(lease, reason="pausa"), "/v1/worker/release"),
        ):
            with self.subTest(suffix=suffix):
                self.assertEqual(call_res["method"], "POST")
                self.assertTrue(call_res["url"].endswith(suffix))
                for field_name in REQUIRED_CONTRACT_FIELDS:
                    self.assertIn(field_name, call_res["payload_preview"])

    def test_python_version_policy_matrix(self) -> None:
        py311 = evaluate_python_version(3, 11, 9)
        self.assertTrue(py311.accepted)
        self.assertTrue(py311.preferred)

        py312 = evaluate_python_version(3, 12, 4)
        self.assertTrue(py312.accepted)
        self.assertFalse(py312.preferred)

        for rejected in ((3, 9, 18), (3, 10, 14), (3, 13, 0), (3, 14, 0)):
            with self.subTest(version=rejected):
                res = evaluate_python_version(*rejected)
                self.assertFalse(res.accepted)

    def test_allowlist_policy_loads_only_seven_actions(self) -> None:
        policy = load_allowlist_policy(self.policy_path)
        self.assertEqual(set(policy["allowed_actions"]), set(ALLOWED_PROTOTYPE_ACTIONS))
        self.assertEqual(len(policy["allowed_actions"]), 7)

    def test_rejects_enable_local_env_and_direct_postgres(self) -> None:
        bad_env = copy.deepcopy(self.cfg.raw)
        bad_env["agent_s3"]["enable_local_env"] = True
        with self.assertRaises(ConfigValidationError):
            validate_worker_config(bad_env)

        bad_db = copy.deepcopy(self.cfg.raw)
        bad_db["gateway"]["base_url"] = "postgresql://user:pass@db:5432/eda"
        with self.assertRaises(ConfigValidationError):
            validate_worker_config(bad_db)

    def test_gateway_requires_https_and_exact_endpoints(self) -> None:
        with self.assertRaises(GatewayContractError):
            GatewayClient(
                GatewayConfig(
                    base_url="http://insecure.local",
                    worker_id="w1",
                    endpoints=self.cfg.raw["gateway"]["endpoints"],
                ),
                dry_run=True,
            )

        with self.assertRaises(GatewayContractError):
            GatewayClient(
                GatewayConfig(
                    base_url=self.cfg.raw["gateway"]["base_url"],
                    worker_id="w1",
                    endpoints={"claim": "/v1/worker/tasks/claim"},
                ),
                dry_run=True,
            )

    def test_requirements_in_contains_exact_direct_pins(self) -> None:
        req_text = (ROOT / "requirements.in").read_text(encoding="utf-8")
        for pin in ("gui-agents==0.3.2", "playwright==1.66.1", "PyVirtualDisplay==3.0"):
            self.assertIn(pin, req_text)

    def test_notebook_json_and_python_cells_parse(self) -> None:
        nb_path = ROOT / "notebooks" / "kaggle_worker_base.ipynb"
        nb_text = nb_path.read_text(encoding="utf-8")
        nb = json.loads(nb_text)
        self.assertEqual(nb["nbformat"], 4)
        self.assertGreaterEqual(len(nb["cells"]), 12)
        for idx, cell in enumerate(nb["cells"]):
            if cell["cell_type"] == "code":
                src = "".join(cell["source"])
                compile(src, f"{nb_path.name}#cell-{idx}", "exec")
        self.assertIn("build_agent_s3_adapter_from_config", nb_text)
        self.assertIn("PlaywrightActionBackend", nb_text)
        self.assertIn("snapshot_provider", nb_text)
        self.assertIn("capture_screenshot_png_bytes", nb_text)
        self.assertIn("capture_png_from_active_browser", nb_text)
        self.assertIn("EpisodicWorkerRunner", nb_text)
        self.assertIn("run_orchestrated_task", nb_text)
        self.assertIn("worker_runner.run_task(", nb_text)


if __name__ == "__main__":
    unittest.main()
