"""Testes unitários e simulados para validação e sincronização segura do notebook Kaggle."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CI_DIR = Path(__file__).resolve().parent
if str(CI_DIR) not in sys.path:
    sys.path.insert(0, str(CI_DIR))

import kaggle_notebook_sync as sync  # noqa: E402


class TestKaggleNotebookSync(unittest.TestCase):
    def test_official_notebook_passes_all_safe_default_and_pin_checks(self) -> None:
        res = sync.validate_notebook(sync.DEFAULT_NOTEBOOK, expected_sha=sync.DEFAULT_PINNED_SHA)
        self.assertTrue(res["valid"], f"Erros inesperados: {res['errors']}")
        self.assertEqual(res["pinned_commit_sha"], sync.DEFAULT_PINNED_SHA)
        for flag in sync.REQUIRED_FALSE_DEFAULTS:
            self.assertIs(res["safe_defaults"][flag], False)

    def test_validate_notebook_rejects_unsafe_defaults_and_bad_sha(self) -> None:
        with tempfile.TemporaryDirectory(prefix="eda_nb_test_") as tmp:
            nb_path = Path(tmp) / "unsafe.ipynb"
            raw = json.loads(sync.DEFAULT_NOTEBOOK.read_text(encoding="utf-8"))
            src = "".join(raw["cells"][1]["source"])
            src = src.replace("RUN_GATEWAY_PROBE = False", "RUN_GATEWAY_PROBE = True")
            src = src.replace("RUN_LIVE_WORKER = False", "RUN_LIVE_WORKER = True")
            src = src.replace(sync.DEFAULT_PINNED_SHA, "main")
            raw["cells"][1]["source"] = [line + "\n" for line in src.splitlines()]
            nb_path.write_text(json.dumps(raw), encoding="utf-8")

            res = sync.validate_notebook(nb_path)
            self.assertFalse(res["valid"])
            joined = " | ".join(res["errors"])
            self.assertIn("RUN_GATEWAY_PROBE", joined)
            self.assertIn("RUN_LIVE_WORKER", joined)
            self.assertIn("PINNED_COMMIT_SHA", joined)

    def test_validate_kaggle_id_and_metadata_preserves_existing_slug(self) -> None:
        meta = sync.build_kernel_metadata(
            owner="example-owner",
            slug="notebook47bff6217d",
            enable_internet=False,
        )
        self.assertEqual(meta["id"], "example-owner/notebook47bff6217d")
        self.assertTrue(meta["is_private"])
        self.assertFalse(meta["enable_internet"])
        self.assertFalse(meta["enable_gpu"])

        for bad_owner, bad_slug in (
            ("BadOwner", "notebook47bff6217d"),
            ("bad_owner", "notebook47bff6217d"),
            ("owner", "bad_slug"),
            ("owner", "../escape"),
        ):
            with self.assertRaises(ValueError):
                sync.validate_kaggle_id(bad_owner, bad_slug)

    def test_internet_requires_independent_authorization(self) -> None:
        with self.assertRaises(ValueError):
            sync.build_kernel_metadata(
                owner="example-owner",
                slug="notebook47bff6217d",
                enable_internet=True,
                authorize_internet=False,
            )

        with tempfile.TemporaryDirectory(prefix="eda_net_guard_") as tmp:
            bundle = Path(tmp) / "bundle"
            with self.assertRaises(ValueError):
                sync.prepare_bundle(
                    notebook_path=sync.DEFAULT_NOTEBOOK,
                    out_dir=bundle,
                    owner="example-owner",
                    slug="notebook47bff6217d",
                    enable_internet=True,
                    authorize_internet=False,
                )

            # Even if metadata file is altered manually, push_bundle must block without --authorize-internet.
            sync.prepare_bundle(
                notebook_path=sync.DEFAULT_NOTEBOOK,
                out_dir=bundle,
                owner="example-owner",
                slug="notebook47bff6217d",
                enable_internet=False,
            )
            meta_path = bundle / "kernel-metadata.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["enable_internet"] = True
            meta_path.write_text(json.dumps(meta), encoding="utf-8")

            calls: list[list[str]] = []

            def fake_runner(cmd: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
                calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            blocked = sync.push_bundle(
                bundle_dir=bundle,
                execute_push=True,
                authorize_kaggle_write=True,
                expected_owner="example-owner",
                expected_slug="notebook47bff6217d",
                authorize_internet=False,
                env={"KAGGLE_API_TOKEN": "KGAT_dummy_local_unit_test_only"},
                runner=fake_runner,
                which_fn=lambda _: "/usr/bin/kaggle",
            )
            self.assertFalse(blocked["pushed"])
            self.assertFalse(blocked["push_attempted"])
            self.assertEqual(blocked["status"], "blocked_internet_not_authorized")
            self.assertEqual(calls, [])

    def test_verify_existing_kernel_all_failure_and_success_scenarios(self) -> None:
        csv_match = "ref,title,author\nexample-owner/notebook47bff6217d,EDA,example-owner\n"
        ok = sync.verify_existing_kernel(
            expected_owner="example-owner",
            expected_slug="notebook47bff6217d",
            runner=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout=csv_match, stderr=""),
        )
        self.assertTrue(ok["verified"])
        self.assertTrue(ok["read_only"])
        self.assertFalse(ok["write_attempted"])
        self.assertEqual(ok["status"], "kernel_identity_confirmed")
        self.assertEqual(ok["matched_id"], "example-owner/notebook47bff6217d")

        csv_other_owner = "ref,title,author\nother-user/notebook47bff6217d,EDA,other-user\n"
        wrong_owner = sync.verify_existing_kernel(
            expected_owner="example-owner",
            expected_slug="notebook47bff6217d",
            runner=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout=csv_other_owner, stderr=""),
        )
        self.assertFalse(wrong_owner["verified"])
        self.assertTrue(wrong_owner["read_only"])
        self.assertFalse(wrong_owner["write_attempted"])
        self.assertEqual(wrong_owner["status"], "blocked_owner_mismatch")

        csv_other_slug = "ref,title,author\nexample-owner/other-notebook,Other,example-owner\n"
        missing = sync.verify_existing_kernel(
            expected_owner="example-owner",
            expected_slug="notebook47bff6217d",
            runner=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout=csv_other_slug, stderr=""),
        )
        self.assertFalse(missing["verified"])
        self.assertTrue(missing["read_only"])
        self.assertFalse(missing["write_attempted"])
        self.assertEqual(missing["status"], "blocked_kernel_not_found")

        csv_header_only = "ref,title,author\n"
        empty_list = sync.verify_existing_kernel(
            expected_owner="example-owner",
            expected_slug="notebook47bff6217d",
            runner=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout=csv_header_only, stderr=""),
        )
        self.assertFalse(empty_list["verified"])
        self.assertTrue(empty_list["read_only"])
        self.assertFalse(empty_list["write_attempted"])
        self.assertEqual(empty_list["status"], "blocked_kernel_not_found")

        lookup_err = sync.verify_existing_kernel(
            expected_owner="example-owner",
            expected_slug="notebook47bff6217d",
            runner=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="KGAT_secret"),
        )
        self.assertFalse(lookup_err["verified"])
        self.assertTrue(lookup_err["read_only"])
        self.assertFalse(lookup_err["write_attempted"])
        self.assertEqual(lookup_err["status"], "kernel_lookup_failed")
        self.assertNotIn("KGAT_secret", json.dumps(lookup_err))

        bad_csv = sync.verify_existing_kernel(
            expected_owner="example-owner",
            expected_slug="notebook47bff6217d",
            runner=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout="unexpected,output\n1,2\n", stderr=""),
        )
        self.assertFalse(bad_csv["verified"])
        self.assertTrue(bad_csv["read_only"])
        self.assertFalse(bad_csv["write_attempted"])
        self.assertEqual(bad_csv["status"], "kernel_identity_unconfirmed")

    def test_prepare_bundle_creates_metadata_and_sha256_manifest_dry_run(self) -> None:
        with tempfile.TemporaryDirectory(prefix="eda_bundle_") as tmp:
            out_dir = Path(tmp) / "bundle"
            manifest = sync.prepare_bundle(
                notebook_path=sync.DEFAULT_NOTEBOOK,
                out_dir=out_dir,
                owner="example-owner",
                slug="notebook47bff6217d",
                expected_sha=sync.DEFAULT_PINNED_SHA,
            )
            self.assertEqual(manifest["mode"], "dry_run_prepared")
            self.assertFalse(manifest["executed_on_kaggle"])
            self.assertFalse(manifest["auto_run_enabled"])
            self.assertFalse(manifest["allow_create_new_notebook"])
            self.assertEqual(manifest["pinned_kaggle_cli_version"], sync.PINNED_KAGGLE_CLI_VERSION)
            self.assertEqual(manifest["kernel_id"], "example-owner/notebook47bff6217d")
            self.assertIn("--no-run", manifest["command_preview"])
            self.assertEqual(
                manifest["files"]["kaggle_worker_live_demo.ipynb"],
                sync.sha256_file(sync.DEFAULT_NOTEBOOK),
            )

    def test_push_bundle_blocks_creation_mismatch_auth_and_forces_no_run(self) -> None:
        with tempfile.TemporaryDirectory(prefix="eda_push_") as tmp:
            bundle = Path(tmp) / "bundle"
            sync.prepare_bundle(
                notebook_path=sync.DEFAULT_NOTEBOOK,
                out_dir=bundle,
                owner="example-owner",
                slug="notebook47bff6217d",
            )
            dummy_env = {"KAGGLE_API_TOKEN": "KGAT_dummy_local_unit_test_only"}

            # 1. Blocked without explicit authorization flags
            blocked = sync.push_bundle(
                bundle_dir=bundle,
                execute_push=False,
                authorize_kaggle_write=False,
                env={},
                which_fn=lambda _: "/usr/bin/kaggle",
            )
            self.assertFalse(blocked["pushed"])
            self.assertFalse(blocked["push_attempted"])
            self.assertEqual(blocked["status"], "blocked_authorization_required")

            # 2. Blocked when expected owner differs from metadata
            owner_diff = sync.push_bundle(
                bundle_dir=bundle,
                execute_push=True,
                authorize_kaggle_write=True,
                expected_owner="wrong-owner",
                expected_slug="notebook47bff6217d",
                env=dummy_env,
                which_fn=lambda _: "/usr/bin/kaggle",
            )
            self.assertFalse(owner_diff["pushed"])
            self.assertFalse(owner_diff["push_attempted"])
            self.assertEqual(owner_diff["status"], "blocked_owner_mismatch")

            # 3. Blocked when expected slug differs from metadata
            slug_diff = sync.push_bundle(
                bundle_dir=bundle,
                execute_push=True,
                authorize_kaggle_write=True,
                expected_owner="example-owner",
                expected_slug="different-notebook",
                env=dummy_env,
                which_fn=lambda _: "/usr/bin/kaggle",
            )
            self.assertFalse(slug_diff["pushed"])
            self.assertFalse(slug_diff["push_attempted"])
            self.assertEqual(slug_diff["status"], "blocked_slug_mismatch")

            # 4. Blocked without credentials or CLI
            no_creds = sync.push_bundle(
                bundle_dir=bundle,
                execute_push=True,
                authorize_kaggle_write=True,
                expected_owner="example-owner",
                env={},
                which_fn=lambda _: "/usr/bin/kaggle",
            )
            self.assertEqual(no_creds["status"], "blocked_missing_credentials")

            no_cli = sync.push_bundle(
                bundle_dir=bundle,
                execute_push=True,
                authorize_kaggle_write=True,
                expected_owner="example-owner",
                env=dummy_env,
                which_fn=lambda _: None,
            )
            self.assertEqual(no_cli["status"], "blocked_missing_cli")

            # 5. Blocked when notebook does NOT exist on Kaggle (never attempts push!)
            missing_cmds: list[list[str]] = []

            def missing_runner(cmd: list[str], **kw) -> subprocess.CompletedProcess[str]:
                missing_cmds.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, stdout="ref,title,author\n", stderr="")

            not_found = sync.push_bundle(
                bundle_dir=bundle,
                execute_push=True,
                authorize_kaggle_write=True,
                expected_owner="example-owner",
                expected_slug="notebook47bff6217d",
                env=dummy_env,
                runner=missing_runner,
                which_fn=lambda _: "/usr/bin/kaggle",
            )
            self.assertFalse(not_found["pushed"])
            self.assertFalse(not_found["push_attempted"])
            self.assertEqual(not_found["status"], "blocked_kernel_not_found")
            self.assertEqual(len(missing_cmds), 1)
            self.assertEqual(missing_cmds[0][:4], ["kaggle", "kernels", "list", "--mine"])

            # 6. Succeeds in simulation ONLY after exact identity match, always passing --no-run
            captured_cmds: list[list[str]] = []

            def ok_runner(cmd: list[str], **kw) -> subprocess.CompletedProcess[str]:
                captured_cmds.append(cmd)
                if cmd[:3] == ["kaggle", "kernels", "list"]:
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout="ref,title,author\nexample-owner/notebook47bff6217d,EDA,example-owner\n",
                        stderr="",
                    )
                return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

            ok = sync.push_bundle(
                bundle_dir=bundle,
                execute_push=True,
                authorize_kaggle_write=True,
                expected_owner="example-owner",
                expected_slug="notebook47bff6217d",
                env=dummy_env,
                runner=ok_runner,
                which_fn=lambda _: "/usr/bin/kaggle",
            )
            self.assertTrue(ok["pushed"])
            self.assertTrue(ok["push_attempted"])
            self.assertEqual(ok["status"], "pushed_no_run_ok")
            self.assertFalse(ok["auto_run_enabled"])
            self.assertFalse(ok["allow_create_new_notebook"])
            self.assertEqual(len(captured_cmds), 2)
            self.assertEqual(captured_cmds[0][:4], ["kaggle", "kernels", "list", "--mine"])
            self.assertEqual(captured_cmds[1][:3], ["kaggle", "kernels", "push"])
            self.assertIn("--no-run", captured_cmds[1])
            self.assertNotIn("KGAT_dummy_local_unit_test_only", json.dumps(ok))

    def test_kernel_metadata_template_and_workflow_are_pinned_and_safe(self) -> None:
        tpl_path = sync.REPO_ROOT / "kaggle_worker" / "notebooks" / "kernel-metadata.template.json"
        tpl = json.loads(tpl_path.read_text(encoding="utf-8"))
        self.assertTrue(tpl["id"].endswith("/notebook47bff6217d"))
        self.assertEqual(tpl["code_file"], "kaggle_worker_live_demo.ipynb")
        self.assertTrue(tpl["is_private"])
        self.assertFalse(tpl["enable_internet"])
        self.assertFalse(tpl["enable_gpu"])

        wf_path = sync.REPO_ROOT / ".github" / "workflows" / "sync_kaggle_notebook.yml"
        wf = wf_path.read_text(encoding="utf-8")
        self.assertIn(f'KAGGLE_CLI_VERSION: "{sync.PINNED_KAGGLE_CLI_VERSION}"', wf)
        self.assertIn(sync.PINNED_KAGGLE_CLI_WHEEL_SHA256, wf)
        self.assertIn("sha256sum -c -", wf)
        self.assertNotIn("--upgrade", wf)
        self.assertNotIn("pip install --quiet kaggle\n", wf)
        self.assertIn("authorize_internet:", wf)
        self.assertIn("enable_internet:", wf)
        self.assertIn("verify_kernel_only:", wf)
        self.assertIn("mutuamente exclusivos", wf)
        self.assertIn("inputs.verify_kernel_only == true && inputs.push_to_kaggle == false", wf)
        self.assertIn("inputs.push_to_kaggle == true && inputs.verify_kernel_only == false", wf)
        self.assertIn("verify-kernel", wf)
        self.assertIn("--expected-owner", wf)
        self.assertIn("--expected-slug", wf)
        self.assertEqual(wf.count("default: false"), 4)

    def test_verify_kernel_cli_fails_closed_without_credentials(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                str(CI_DIR / "kaggle_notebook_sync.py"),
                "verify-kernel",
                "--owner",
                "claudiorobertomelo",
                "--slug",
                "notebook47bff6217d",
            ],
            env={"PATH": "/usr/bin:/bin", "HOME": "/tmp/nonexistent_home_for_test"},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 1)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["verified"])
        self.assertTrue(payload["read_only"])
        self.assertFalse(payload["write_attempted"])
        self.assertEqual(payload["status"], "blocked_missing_credentials")

    def test_outer_whitespace_trimmed_without_weakening_validation(self) -> None:
        # 1. Trailing/leading whitespace stripped cleanly before validation.
        self.assertEqual(
            sync.validate_kaggle_id("  claudiorobertomelo ", "\tnotebook47bff6217d  "),
            "claudiorobertomelo/notebook47bff6217d",
        )
        val_ok = sync.validate_notebook(
            sync.DEFAULT_NOTEBOOK,
            expected_sha=f"  {sync.DEFAULT_PINNED_SHA}\n",
        )
        self.assertTrue(val_ok["valid"], f"Erros inesperados: {val_ok['errors']}")

        # 2. Internal whitespace, uppercase, underscores, empty, or malformed SHAs stay rejected.
        for bad_owner, bad_slug in (
            ("claudio roberto", "notebook47bff6217d"),
            ("Claudiorobertomelo", "notebook47bff6217d"),
            ("claudio_roberto", "notebook47bff6217d"),
            ("   ", "notebook47bff6217d"),
            ("claudiorobertomelo", "notebook 47bff6217d"),
            ("claudiorobertomelo", "notebook_47bff6217d"),
            ("claudiorobertomelo", "   "),
        ):
            with self.assertRaises(ValueError):
                sync.validate_kaggle_id(bad_owner, bad_slug)

        for bad_sha in (
            f"{sync.DEFAULT_PINNED_SHA} extra",
            f" {sync.DEFAULT_PINNED_SHA[:-1]} ",
            f" {sync.DEFAULT_PINNED_SHA.upper()} ",
        ):
            res_bad_sha = sync.validate_notebook(sync.DEFAULT_NOTEBOOK, expected_sha=bad_sha)
            self.assertFalse(res_bad_sha["valid"], f"SHA inválido deveria falhar: {bad_sha!r}")

        # 3. prepare_bundle, verify_existing_kernel and push_bundle all normalize outer whitespace consistently.
        with tempfile.TemporaryDirectory(prefix="eda_strip_") as tmp:
            bundle = Path(tmp) / "bundle"
            manifest = sync.prepare_bundle(
                notebook_path=sync.DEFAULT_NOTEBOOK,
                out_dir=bundle,
                owner="claudiorobertomelo ",
                slug=" notebook47bff6217d ",
                expected_sha=f" {sync.DEFAULT_PINNED_SHA} ",
            )
            self.assertEqual(manifest["kernel_id"], "claudiorobertomelo/notebook47bff6217d")
            meta = json.loads((bundle / "kernel-metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["id"], "claudiorobertomelo/notebook47bff6217d")

            seen_cmds: list[list[str]] = []

            def ok_runner(cmd: list[str], **kw) -> subprocess.CompletedProcess[str]:
                seen_cmds.append(cmd)
                if cmd[:3] == ["kaggle", "kernels", "list"]:
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout="ref,title,author\nclaudiorobertomelo/notebook47bff6217d,EDA,claudiorobertomelo\n",
                        stderr="",
                    )
                return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

            ver = sync.verify_existing_kernel(
                expected_owner=" claudiorobertomelo ",
                expected_slug=" notebook47bff6217d ",
                runner=ok_runner,
            )
            self.assertTrue(ver["verified"])
            self.assertEqual(ver["matched_id"], "claudiorobertomelo/notebook47bff6217d")
            self.assertEqual(seen_cmds[0][seen_cmds[0].index("--search") + 1], "notebook47bff6217d")

            pushed = sync.push_bundle(
                bundle_dir=bundle,
                execute_push=True,
                authorize_kaggle_write=True,
                expected_owner=" claudiorobertomelo ",
                expected_slug=" notebook47bff6217d ",
                env={"KAGGLE_API_TOKEN": "KGAT_dummy_local_unit_test_only"},
                runner=ok_runner,
                which_fn=lambda _: "/usr/bin/kaggle",
            )
            self.assertTrue(pushed["pushed"])
            self.assertEqual(pushed["status"], "pushed_no_run_ok")
            self.assertIn("--no-run", seen_cmds[-1])


if __name__ == "__main__":
    unittest.main()
