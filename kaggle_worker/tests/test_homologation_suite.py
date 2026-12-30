"""Suíte unitária cobrindo os 8 testes independentes de homologação e regressões corrigidas."""

from __future__ import annotations

import json
import ssl
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kaggle_worker import homologation  # noqa: E402
from kaggle_worker.browser import BrowserRuntimeConfig, HeadedChromiumSession  # noqa: E402
from kaggle_worker.model_endpoints import ModelEndpointSpec, probe_model_endpoint  # noqa: E402


class TestHomologationSuite(unittest.TestCase):
    def test_all_eight_independent_checks_pass_without_errors(self) -> None:
        report = homologation.run_homologation_suite(ROOT)
        self.assertEqual(report["summary"]["total"], 8)
        self.assertEqual(report["summary"]["failed"], 0, msg=json.dumps(report["checks"], indent=2))
        self.assertIn(report["overall_status"], ("passed", "passed_with_pending"))
        self.assertFalse(report["remote_kaggle_execution"])
        self.assertFalse(report["kaggle_internet_enabled"])
        self.assertFalse(report["external_missions_started"])

        ids = [c["check_id"] for c in report["checks"]]
        self.assertEqual(
            ids,
            [
                "H1_environment_init",
                "H2_dependencies",
                "H3_graphical_browser",
                "H4_agent_s3_safe_mode",
                "H5_gateway_connectivity",
                "H6_auth_and_authorization",
                "H7_persistence_and_recovery",
                "H8_clean_shutdown_and_report",
            ],
        )
        # Nenhum teste pode falhar nem vazar tokens.
        serialized = json.dumps(report)
        self.assertNotIn("KGAT_", serialized)
        self.assertNotIn("local_homolog_dummy_12345", serialized)

    def test_cli_generates_json_and_markdown_reports(self) -> None:
        with tempfile.TemporaryDirectory(prefix="eda_homolog_cli_") as tmp:
            j_out = Path(tmp) / "homolog.json"
            m_out = Path(tmp) / "homolog.md"
            rc = homologation.main(["--worker-root", str(ROOT), "--json-out", str(j_out), "--md-out", str(m_out)])
            self.assertEqual(rc, 0)
            data = json.loads(j_out.read_text(encoding="utf-8"))
            self.assertEqual(data["summary"]["total"], 8)
            md = m_out.read_text(encoding="utf-8")
            self.assertIn("H1_environment_init", md)
            self.assertIn("H8_clean_shutdown_and_report", md)
            self.assertIn("Execução remota no Kaggle", md)

    def test_model_endpoint_blocks_redirects_http_error_and_insecure_tls(self) -> None:
        from urllib.error import HTTPError

        spec = ModelEndpointSpec("main_model", "m1", "https://models.example.com/v1", "KW_MAIN", True)

        # Redirect 302 bloqueado.
        redir_err = HTTPError(spec.endpoint_url, 302, "Found", hdrs=None, fp=None)  # type: ignore[arg-type]
        fake_opener = mock.Mock()
        fake_opener.open.side_effect = redir_err
        with mock.patch("kaggle_worker.model_endpoints.build_opener", return_value=fake_opener):
            res_redir = probe_model_endpoint(spec, allow_network=True)
        self.assertFalse(res_redir.reachable)
        self.assertEqual(res_redir.status_code, 302)
        self.assertIn("redirecionamento", res_redir.reason)

        # HTTP 401 reporta endpoint alcançável com status explícito.
        auth_err = HTTPError(spec.endpoint_url, 401, "Unauthorized", hdrs=None, fp=None)  # type: ignore[arg-type]
        fake_opener.open.side_effect = auth_err
        with mock.patch("kaggle_worker.model_endpoints.build_opener", return_value=fake_opener):
            res_401 = probe_model_endpoint(spec, allow_network=True)
        self.assertTrue(res_401.reachable)
        self.assertEqual(res_401.status_code, 401)

        # URL com nome de banco rejeitada.
        res_db = probe_model_endpoint(
            ModelEndpointSpec("main_model", "m1", "https://pg.example.com/postgres", "KW_MAIN", True),
            allow_network=False,
        )
        self.assertFalse(res_db.configured)

        # SSLContext inseguro rejeitado.
        bad_ctx = ssl.create_default_context()
        bad_ctx.check_hostname = False
        bad_ctx.verify_mode = ssl.CERT_NONE
        res_tls = probe_model_endpoint(spec, allow_network=True, ssl_context=bad_ctx)
        self.assertFalse(res_tls.configured)

    def test_browser_close_ignores_partial_errors_and_cleans_all(self) -> None:
        stopped = {"browser": False, "pw": False}

        class _B:
            def close(self) -> None:
                stopped["browser"] = True
                raise RuntimeError("browser fail")

        class _C:
            browser = _B()

            def close(self) -> None:
                raise RuntimeError("ctx fail")

        class _P:
            def stop(self) -> None:
                stopped["pw"] = True
                raise RuntimeError("pw fail")

        s = HeadedChromiumSession(BrowserRuntimeConfig(headless=False), expected_display=":99")
        s._context = _C()
        s._playwright = _P()
        s.page = object()
        s.close()
        self.assertTrue(stopped["browser"])
        self.assertTrue(stopped["pw"])
        self.assertIsNone(s.page)
        self.assertIsNone(s._context)
        self.assertIsNone(s._playwright)

    def test_homologation_workflow_invariants_are_safe_and_loop_free(self) -> None:
        wf_path = REPO_ROOT / ".github" / "workflows" / "homologate_kaggle_worker.yml"
        wf = wf_path.read_text(encoding="utf-8")
        self.assertIn("push:\n    branches:\n      - main\n    paths:", wf)
        self.assertIn('"package.json"', wf)
        self.assertIn("permissions:\n  contents: read", wf)
        self.assertIn("persist-credentials: false", wf)
        self.assertIn("actions/checkout@11d5960a326750d5838078e36cf38b85af677262", wf)
        self.assertIn("actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065", wf)
        self.assertIn("actions/setup-node@49933ea5288caeca8642d1e84afbd3f7d6820020", wf)
        self.assertIn('node-version: "22"', wf)
        self.assertIn("npm install --no-audit --no-fund --no-package-lock --legacy-peer-deps", wf)
        self.assertIn("${GITHUB_WORKSPACE}/node_modules/.bin", wf)
        self.assertIn("GITHUB_PATH", wf)
        self.assertIn("command -v tsx", wf)
        self.assertIn("import 'express'", wf)
        self.assertIn("import 'dotenv'", wf)
        self.assertNotIn("--force", wf)
        self.assertIn("actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02", wf)
        self.assertIn("kaggle_worker.homologation", wf)
        self.assertIn("scripts/ci", wf)
        self.assertIn("gateway_bridge/tests", wf)
        self.assertIn("kaggle_worker/tests", wf)
        self.assertIn("GITHUB_STEP_SUMMARY", wf)
        self.assertNotIn("kaggle kernels push", wf)
        self.assertNotIn("enable_internet: true", wf)
        self.assertNotIn("git commit", wf)
        self.assertNotIn("git push", wf)
        self.assertNotIn("KAGGLE_API_TOKEN", wf)
        self.assertNotIn("KAGGLE_KEY", wf)

    def test_runtime_homologation_workflow_invariants_are_safe_and_loop_free(self) -> None:
        wf_path = REPO_ROOT / ".github" / "workflows" / "homologate_kaggle_worker_runtime.yml"
        wf = wf_path.read_text(encoding="utf-8")
        self.assertIn("permissions:\n  contents: read", wf)
        self.assertIn("persist-credentials: false", wf)
        self.assertIn("actions/checkout@11d5960a326750d5838078e36cf38b85af677262", wf)
        self.assertIn("actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065", wf)
        self.assertIn("actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02", wf)
        self.assertIn("generate_lock.sh", wf)
        self.assertIn("verify_lock.sh", wf)
        self.assertIn("--require-hashes --no-deps", wf)
        self.assertIn("install_system_deps.sh", wf)
        self.assertIn("test_agent_s3_controlled_https.py", wf)
        self.assertIn("KW_RUN_CONTROLLED_SDK_TEST", wf)
        self.assertIn('KW_RUN_REAL_SDK_TEST: "0"', wf)
        self.assertNotIn("kaggle kernels push", wf)
        self.assertNotIn("enable_internet: true", wf)
        self.assertNotIn("git commit", wf)
        self.assertNotIn("git push", wf)
        self.assertNotIn("KAGGLE_API_TOKEN", wf)
        self.assertNotIn("KAGGLE_KEY", wf)

    def test_promote_lock_workflow_invariants_are_manual_and_pr_only(self) -> None:
        wf_path = REPO_ROOT / ".github" / "workflows" / "promote_requirements_lock.yml"
        script_path = REPO_ROOT / "scripts" / "ci" / "promote_requirements_lock.sh"
        wf = wf_path.read_text(encoding="utf-8")
        script = script_path.read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", wf)
        self.assertNotIn("\n  push:", wf)
        self.assertIn("\npermissions: {}\n", wf)
        self.assertIn("permissions:\n      actions: read\n      contents: write\n      pull-requests: write", wf)
        self.assertIn("permissions:\n      contents: read", wf)
        self.assertIn("actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065", wf)
        self.assertIn("RUN_PIP_DRY_RUN=1 bash kaggle_worker/scripts/verify_lock.sh", wf)
        self.assertIn("homologate_kaggle_worker_runtime.yml", wf)
        self.assertIn("bash scripts/ci/promote_requirements_lock.sh", wf)
        self.assertIn("uses: ./.github/workflows/homologate_kaggle_worker.yml", wf)
        self.assertIn("homologate_pr_offline:", wf)
        self.assertIn("homologate_pr_runtime:", wf)
        expected_if = (
            "(needs.promote.outputs.status == 'pr_created' || "
            "needs.promote.outputs.status == 'pr_reused') && "
            "needs.promote.outputs.head_sha != ''"
        )
        self.assertEqual(wf.count(expected_if), 2)
        self.assertIn("emit_output head_sha", script)
        self.assertIn("headRefOid", script)
        self.assertIn("gh pr view", script)
        self.assertIn("gh pr create", script)
        self.assertIn("git ls-remote --exit-code --heads", script)
        self.assertIn("kaggle_worker/requirements.lock", wf)
        self.assertNotIn("secrets:", wf)
        self.assertNotIn("secrets.", wf)
        self.assertNotIn("--force-with-lease", wf)
        self.assertNotIn("--force-with-lease", script)
        self.assertNotIn("gh pr merge", wf)
        self.assertNotIn("gh pr merge", script)
        self.assertNotIn("gh pr review --approve", wf)
        self.assertNotIn("enablePullRequestAutoMerge", wf)
        self.assertNotIn("kaggle kernels push", wf)
        self.assertNotIn("enable_internet: true", wf)
        self.assertNotIn("KAGGLE_API_TOKEN", wf)
        self.assertNotIn("KAGGLE_KEY", wf)


if __name__ == "__main__":
    unittest.main()
