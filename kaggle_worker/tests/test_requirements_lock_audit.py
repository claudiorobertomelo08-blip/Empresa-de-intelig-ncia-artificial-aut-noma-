"""Testes automatizados das regras de integridade e autossuficiência de requirements.lock."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
KW_ROOT = REPO_ROOT / "kaggle_worker"
GENERATE_LOCK = KW_ROOT / "scripts" / "generate_lock.sh"
VERIFY_LOCK = KW_ROOT / "scripts" / "verify_lock.sh"

HASH_A = "a" * 64
HASH_B = "b" * 64
HASH_C = "c" * 64
HASH_D = "d" * 64
HASH_E = "e" * 64


def _run_verify_with_lock(content: str) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory(prefix="verify_lock_test_") as td:
        root = Path(td)
        scripts_dir = root / "scripts"
        scripts_dir.mkdir()
        shutil.copy2(VERIFY_LOCK, scripts_dir / "verify_lock.sh")
        (root / "requirements.lock").write_text(content, encoding="utf-8")
        return subprocess.run(
            ["bash", str(scripts_dir / "verify_lock.sh")],
            text=True,
            capture_output=True,
        )


class TestRequirementsLockAudit(unittest.TestCase):
    def test_generate_lock_uses_allow_unsafe_for_setuptools(self) -> None:
        text = GENERATE_LOCK.read_text(encoding="utf-8")
        self.assertIn("--allow-unsafe", text)
        self.assertIn("--generate-hashes", text)
        self.assertIn("--no-emit-index-url", text)

    def test_verify_lock_rejects_unpinned_pip_compile_warning(self) -> None:
        lock = (
            f"gui-agents==0.3.2 \\\n    --hash=sha256:{HASH_A}\n"
            f"playwright==1.66.1 \\\n    --hash=sha256:{HASH_B}\n"
            f"pyvirtualdisplay==3.0 \\\n    --hash=sha256:{HASH_C}\n"
            "# WARNING: The following packages were not pinned, but pip requires them to be\n"
            "# setuptools\n"
        )
        res = _run_verify_with_lock(lock)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("não fixados", res.stderr)

    def test_verify_lock_rejects_modelscope_without_setuptools(self) -> None:
        lock = (
            f"gui-agents==0.3.2 \\\n    --hash=sha256:{HASH_A}\n"
            f"modelscope==1.40.3 \\\n    --hash=sha256:{HASH_D}\n"
            f"playwright==1.66.1 \\\n    --hash=sha256:{HASH_B}\n"
            f"pyvirtualdisplay==3.0 \\\n    --hash=sha256:{HASH_C}\n"
        )
        res = _run_verify_with_lock(lock)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("modelscope", res.stderr)
        self.assertIn("setuptools", res.stderr)

    def test_verify_lock_accepts_self_contained_lock_with_setuptools(self) -> None:
        lock = (
            f"gui-agents==0.3.2 \\\n    --hash=sha256:{HASH_A}\n"
            f"modelscope==1.40.3 \\\n    --hash=sha256:{HASH_D}\n"
            f"playwright==1.66.1 \\\n    --hash=sha256:{HASH_B}\n"
            f"pyvirtualdisplay==3.0 \\\n    --hash=sha256:{HASH_C}\n"
            f"setuptools==80.0.0 \\\n    --hash=sha256:{HASH_E}\n"
        )
        res = _run_verify_with_lock(lock)
        self.assertEqual(res.returncode, 0, msg=res.stdout + res.stderr)
        self.assertIn("5 pacotes fixados", res.stdout)

    def test_verify_lock_runs_both_nodeps_and_full_resolution_dry_run(self) -> None:
        text = VERIFY_LOCK.read_text(encoding="utf-8")
        self.assertIn("pip install --dry-run --require-hashes --no-deps -r", text)
        self.assertIn('pip install --dry-run --require-hashes -r "${REQ_LOCK}"', text)

    def test_workflows_cover_pull_requests_and_full_pip_check(self) -> None:
        offline_wf = (REPO_ROOT / ".github" / "workflows" / "homologate_kaggle_worker.yml").read_text(encoding="utf-8")
        runtime_wf = (REPO_ROOT / ".github" / "workflows" / "homologate_kaggle_worker_runtime.yml").read_text(encoding="utf-8")
        self.assertIn("pull_request:", offline_wf)
        self.assertIn("pull_request:", runtime_wf)
        self.assertIn('"kaggle_worker/requirements.lock"', runtime_wf)
        self.assertIn("regenerate_lock:", runtime_wf)
        self.assertIn("pip uninstall -y setuptools wheel", runtime_wf)
        self.assertIn("pip install --require-hashes -r kaggle_worker/requirements.lock", runtime_wf)
        self.assertIn("pip check", runtime_wf)
        self.assertIn('import_ok={mod}', runtime_wf)
        self.assertNotIn("kaggle kernels push", runtime_wf)
        self.assertNotIn("enable_internet: true", runtime_wf)


if __name__ == "__main__":
    unittest.main()
