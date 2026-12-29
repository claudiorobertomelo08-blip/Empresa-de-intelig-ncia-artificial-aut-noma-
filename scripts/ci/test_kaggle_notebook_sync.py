"""Testes unitários para validação, bundle e sincronização segura do notebook Kaggle."""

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
            self.assertEqual(manifest["kernel_id"], "example-owner/notebook47bff6217d")
            self.assertIn("--no-run", manifest["command_preview"])
            self.assertTrue((out_dir / "kaggle_worker_live_demo.ipynb").is_file())
            self.assertTrue((out_dir / "kernel-metadata.json").is_file())
            self.assertEqual(
                manifest["files"]["kaggle_worker_live_demo.ipynb"],
                sync.sha256_file(sync.DEFAULT_NOTEBOOK),
            )

    def test_push_bundle_blocks_without_authorization_or_creds_and_forces_no_run(self) -> None:
        with tempfile.TemporaryDirectory(prefix="eda_push_") as tmp:
            bundle = Path(tmp) / "bundle"
            sync.prepare_bundle(
                notebook_path=sync.DEFAULT_NOTEBOOK,
                out_dir=bundle,
                owner="example-owner",
                slug="notebook47bff6217d",
            )

            blocked = sync.push_bundle(
                bundle_dir=bundle,
                execute_push=False,
                authorize_kaggle_write=False,
                env={},
                which_fn=lambda _: "/usr/bin/kaggle",
            )
            self.assertFalse(blocked["pushed"])
            self.assertEqual(blocked["status"], "blocked_authorization_required")

            no_creds = sync.push_bundle(
                bundle_dir=bundle,
                execute_push=True,
                authorize_kaggle_write=True,
                env={},
                which_fn=lambda _: "/usr/bin/kaggle",
            )
            self.assertFalse(no_creds["pushed"])
            self.assertEqual(no_creds["status"], "blocked_missing_credentials")

            no_cli = sync.push_bundle(
                bundle_dir=bundle,
                execute_push=True,
                authorize_kaggle_write=True,
                env={"KAGGLE_API_TOKEN": "KGAT_dummy_local_unit_test_only"},
                which_fn=lambda _: None,
            )
            self.assertFalse(no_cli["pushed"])
            self.assertEqual(no_cli["status"], "blocked_missing_cli")

            captured_cmds: list[list[str]] = []

            def fake_runner(cmd: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
                captured_cmds.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

            ok = sync.push_bundle(
                bundle_dir=bundle,
                execute_push=True,
                authorize_kaggle_write=True,
                env={"KAGGLE_API_TOKEN": "KGAT_dummy_local_unit_test_only"},
                runner=fake_runner,
                which_fn=lambda _: "/usr/bin/kaggle",
            )
            self.assertTrue(ok["pushed"])
            self.assertEqual(ok["status"], "pushed_no_run_ok")
            self.assertFalse(ok["auto_run_enabled"])
            self.assertEqual(len(captured_cmds), 1)
            self.assertIn("--no-run", captured_cmds[0])
            self.assertNotIn("KGAT_dummy_local_unit_test_only", json.dumps(ok))

    def test_kernel_metadata_template_is_valid_and_safe(self) -> None:
        tpl_path = sync.REPO_ROOT / "kaggle_worker" / "notebooks" / "kernel-metadata.template.json"
        tpl = json.loads(tpl_path.read_text(encoding="utf-8"))
        self.assertTrue(tpl["id"].endswith("/notebook47bff6217d"))
        self.assertEqual(tpl["code_file"], "kaggle_worker_live_demo.ipynb")
        self.assertTrue(tpl["is_private"])
        self.assertFalse(tpl["enable_internet"])
        self.assertFalse(tpl["enable_gpu"])


if __name__ == "__main__":
    unittest.main()
