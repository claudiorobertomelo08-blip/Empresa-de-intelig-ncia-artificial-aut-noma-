"""Testes unitarios da preparacao offline H1-H6 e auditoria de permissoes OpenCode (REV18 Frente B)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from brain.scripts import prepare_homologation_h1_h6 as h1_h6  # noqa: E402


class HomologationH1H6Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.report = h1_h6.build_h1_h6_report(_REPO_ROOT)

    def test_top_level_safety_flags_strictly_false(self) -> None:
        self.assertTrue(self.report["ok"])
        self.assertEqual(self.report["plan_id"], "rev22-h1-h6-assisted-homologation")
        self.assertFalse(self.report["live_chat_executed"])
        self.assertFalse(self.report["remote_kaggle_executed"])
        self.assertFalse(self.report["network_calls_made"])
        self.assertFalse(self.report["enable_local_env"])
        h1 = self.report["stages"]["H1_diagnostics"]
        self.assertTrue(h1["opencode_config_check"]["valid"])
        self.assertTrue(h1["gateway_readiness"]["files_present"])

    def test_opencode_effective_permissions_honest_gaps(self) -> None:
        perms = self.report["opencode_effective_permissions"]
        by_tool = {row["tool"]: row for row in perms["matrix"]}
        self.assertEqual(by_tool["bash"]["declared_in_opencode_json"], "deny")
        self.assertEqual(by_tool["edit"]["declared_in_opencode_json"], "ask")
        self.assertEqual(by_tool["webfetch"]["declared_in_opencode_json"], "ask")
        self.assertEqual(by_tool["read"]["declared_in_opencode_json"], "omitted_default")
        self.assertFalse(perms["runtime_enforcement_verified"])
        self.assertTrue(perms["bridge_guardrails"]["prompt_mode_prefixes_only"])
        self.assertFalse(perms["bridge_guardrails"]["sends_permission_or_tools_in_http_payload"])
        self.assertTrue(perms["bridge_guardrails"]["validate_service_url_present"])
        self.assertTrue(perms["bridge_guardrails"]["no_redirect_handler_present"])
        self.assertTrue(perms["bridge_guardrails"]["redact_text_present"])
        self.assertTrue(len(perms["gaps"]) >= 3)
        proposal = perms["proposed_least_privilege_profile"]
        self.assertFalse(proposal["applied_to_opencode_json"])
        self.assertTrue(proposal["founder_authorization_required"])
        self.assertEqual(len(proposal["permission"]), 11)
        self.assertTrue(all(v == "deny" for v in proposal["permission"].values()))
        for col in (
            "configuration_found",
            "expected_behavior",
            "proven_behavior",
            "risk_identified",
            "recommended_fix",
            "founder_authorization_required",
        ):
            self.assertIn(col, by_tool["bash"])
            self.assertIn(col, by_tool["edit"])

    def test_h2_gateway_contract_all_checks_passed(self) -> None:
        h2 = self.report["stages"]["H2_gateway_contract"]
        self.assertEqual(h2["status"], "passed_offline_contract")
        self.assertFalse(h2["network_calls_made"])
        self.assertFalse(h2["tunnels_or_public_endpoints_created"])
        self.assertEqual(h2["worker_routes_count"], 6)
        self.assertTrue(all(h2["checks"].values()))

    def test_h3_conversation_prepared_not_executed(self) -> None:
        h3 = self.report["stages"]["H3_conversation_plan"]
        self.assertEqual(h3["status"], "prepared_not_executed")
        self.assertFalse(h3["live_chat_executed"])
        self.assertTrue(len(h3["verification_checklist"]) >= 4)
        self.assertIn("--save-evidence", h3["operator_command_when_authorized"])
        self.assertIn("check_brain_runtime.ps1 -LiveChat -SaveEvidence", h3["operator_command_windows_when_authorized"])

    def test_h4_memory_rehearsal_and_honest_backends(self) -> None:
        h4 = self.report["stages"]["H4_memory_rehearsal"]
        self.assertEqual(h4["status"], "passed_offline_rehearsal")
        self.assertTrue(all(h4["checks"].values()))
        self.assertFalse(h4["brain_chat_auto_memory_integrated"])
        self.assertFalse(h4["cross_session_live_verified"])
        self.assertFalse(h4["memsearch_operational"])
        self.assertFalse(h4["graphiti_operational"])
        self.assertFalse(h4["durable_production_backend_ready"])

    def test_h5_kaggle_manifest_and_safety_locks(self) -> None:
        h5 = self.report["stages"]["H5_kaggle_plan"]
        self.assertEqual(h5["status"], "prepared_not_executed")
        self.assertFalse(h5["remote_kaggle_executed"])
        self.assertEqual(h5["target_notebook"], "claudiorobertomelo/notebook47bff6217d")
        self.assertEqual(
            h5["manifest_sha256"],
            "9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043",
        )
        self.assertEqual(
            h5["notebook_sha256"],
            "e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1",
        )
        self.assertTrue(all(h5["checks"].values()))

    def test_h6_continuity_rehearsal_and_fail_closed_mismatch(self) -> None:
        h6 = self.report["stages"]["H6_continuity_rehearsal"]
        self.assertEqual(h6["status"], "passed_offline_rehearsal")
        self.assertTrue(all(h6["checks"].values()))

    def test_classification_matrix_json_serializable(self) -> None:
        encoded = json.dumps(self.report, ensure_ascii=False)
        parsed = json.loads(encoded)
        allowed_classes = {
            "implementado_e_testado",
            "implementado_sem_runtime_real",
            "apenas_preparado",
            "inexistente_ou_bloqueado",
        }
        for row in parsed["classification_matrix"]:
            self.assertIn(row["classification"], allowed_classes)


if __name__ == "__main__":
    unittest.main()
