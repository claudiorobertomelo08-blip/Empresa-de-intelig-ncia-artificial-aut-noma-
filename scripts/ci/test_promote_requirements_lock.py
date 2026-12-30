"""Testes automatizados do script idempotente scripts/ci/promote_requirements_lock.sh.

Usa um repositório bare Git temporário e um stub local de `gh` para validar todos
os fluxos reais sem acessar a rede nem alterar o repositório oficial.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "ci" / "promote_requirements_lock.sh"
SAMPLE_LOCK = b"# verified lockfile fixture\ngui-agents==0.3.2 \\\n    --hash=sha256:" + b"a" * 64 + b"\n"
SAMPLE_LOCK_SHA = hashlib.sha256(SAMPLE_LOCK).hexdigest()
OTHER_LOCK = b"# divergent lockfile fixture\ngui-agents==0.3.2 \\\n    --hash=sha256:" + b"b" * 64 + b"\n"


def _write_fake_gh(bin_dir: Path, state_file: Path) -> Path:
    gh_path = bin_dir / "gh"
    gh_path.write_text(
        """#!/usr/bin/env python3
import json, os, subprocess, sys
from pathlib import Path

state_path = Path(os.environ["FAKE_GH_STATE"])
state = json.loads(state_path.read_text(encoding="utf-8"))
args = sys.argv[1:]
state["calls"].append(args)

def save():
    state_path.write_text(json.dumps(state), encoding="utf-8")

def remote_branch_sha(branch: str) -> str:
    remote = state.get("remote_git")
    if not remote:
        return ""
    res = subprocess.run(
        ["git", "rev-parse", f"refs/heads/{branch}"],
        cwd=remote,
        text=True,
        capture_output=True,
    )
    return res.stdout.strip() if res.returncode == 0 else ""

if args[0] == "api":
    print(json.dumps(state["compare_response"]))
    save()
    sys.exit(0)

if args[:2] == ["pr", "list"]:
    st = "open"
    if "--state" in args:
        st = args[args.index("--state") + 1]
    if st == "open":
        print(json.dumps(state["open_prs"]))
    else:
        print(json.dumps(state["closed_prs"]))
    save()
    sys.exit(0)

if args[:2] == ["pr", "create"]:
    if state.get("fail_pr_create"):
        print("GraphQL: GitHub Actions is not permitted to create or approve pull requests.", file=sys.stderr)
        save()
        sys.exit(1)
    head_branch = args[args.index("--head") + 1] if "--head" in args else ""
    pr_num = state.get("next_pr_number", 1)
    state["next_pr_number"] = pr_num + 1
    url = f"https://github.com/owner/repo/pull/{pr_num}"
    head_oid = state.get("override_created_head_oid")
    if head_oid is None:
        head_oid = remote_branch_sha(head_branch)
    state["open_prs"].append({"number": pr_num, "url": url, "headRefOid": head_oid})
    print(url)
    save()
    sys.exit(0)

if args[:2] == ["pr", "view"]:
    if state.get("fail_pr_view"):
        print("GraphQL: Could not resolve to a PullRequest.", file=sys.stderr)
        save()
        sys.exit(1)
    if "pr_view_raw" in state:
        print(state["pr_view_raw"])
        save()
        sys.exit(0)
    target = args[2] if len(args) > 2 else ""
    matched = None
    for pr in state["open_prs"]:
        if str(pr.get("url")) == target or str(pr.get("number")) == target:
            matched = pr
            break
    if matched is None:
        print("no pull requests found", file=sys.stderr)
        save()
        sys.exit(1)
    print(json.dumps(matched))
    save()
    sys.exit(0)

print(f"unexpected gh call: {args}", file=sys.stderr)
save()
sys.exit(2)
""",
        encoding="utf-8",
    )
    gh_path.chmod(gh_path.stat().st_mode | stat.S_IEXEC)
    return gh_path


def _parse_github_output(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
    return out


def _extract_job_block(workflow_text: str, job_name: str) -> str:
    lines = workflow_text.splitlines()
    start = None
    for idx, ln in enumerate(lines):
        if ln == f"  {job_name}:":
            start = idx
            break
    if start is None:
        raise AssertionError(f"Job '{job_name}' not found")
    end = len(lines)
    for idx in range(start + 1, len(lines)):
        ln = lines[idx]
        if ln.startswith("  ") and not ln.startswith("   ") and ln.strip().endswith(":") and not ln.strip().startswith("#"):
            end = idx
            break
    return "\n".join(lines[start:end])


def _eval_promote_job_condition(status: str, head_sha: str) -> bool:
    # Espelha exatamente a expressão `if:` dos jobs reutilizáveis em promote_requirements_lock.yml.
    return (status in ("pr_created", "pr_reused")) and (head_sha != "")


class TestPromoteRequirementsLock(unittest.TestCase):
    def _git(self, cwd: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            env=env,
            text=True,
            capture_output=True,
            check=True,
        )

    def _setup_fixture(self, tmp: Path) -> tuple[Path, Path, Path, Path]:
        remote = tmp / "remote.git"
        seed = tmp / "seed"
        work = tmp / "work"
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        state_file = tmp / "gh_state.json"
        state_file.write_text(
            json.dumps(
                {
                    "calls": [],
                    "open_prs": [],
                    "closed_prs": [],
                    "compare_response": {
                        "status": "ahead",
                        "ahead_by": 1,
                        "behind_by": 0,
                        "files": [{"filename": "kaggle_worker/requirements.lock"}],
                    },
                    "next_pr_number": 7,
                    "remote_git": str(remote),
                }
            ),
            encoding="utf-8",
        )
        _write_fake_gh(bin_dir, state_file)

        self._git(tmp, "init", "--bare", "-b", "main", str(remote))
        self._git(tmp, "clone", str(remote), str(seed))
        self._git(seed, "config", "user.name", "Tester")
        self._git(seed, "config", "user.email", "tester@example.com")
        (seed / "kaggle_worker").mkdir(parents=True)
        (seed / "README.md").write_text("base\n", encoding="utf-8")
        self._git(seed, "add", "README.md")
        self._git(seed, "commit", "-m", "initial")
        self._git(seed, "push", "-u", "origin", "main")

        # Shallow clone mimicking `actions/checkout` with fetch-depth: 1.
        self._git(tmp, "clone", "--depth=1", "--branch", "main", f"file://{remote}", str(work))
        return remote, seed, work, state_file

    def _run_script(
        self,
        work: Path,
        bin_dir: Path,
        state_file: Path,
        *,
        run_id: str = "52542285653",
        lock_bytes: bytes = SAMPLE_LOCK,
        expected_sha: str | None = None,
        write_local_lock: bool = True,
        summary_file: Path | None = None,
        output_file: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if write_local_lock:
            target = work / "kaggle_worker" / "requirements.lock"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(lock_bytes)
        env = os.environ.copy()
        env.update(
            {
                "PATH": f"{bin_dir}:{env['PATH']}",
                "FAKE_GH_STATE": str(state_file),
                "RUN_ID": run_id,
                "REPO": "owner/repo",
                "LOCK_SHA256": expected_sha or hashlib.sha256(lock_bytes).hexdigest(),
                "LOCK_BYTES": str(len(lock_bytes)),
                "LOCK_PKGS": "128",
                "LOCK_HASHES": "2957",
                "ARTIFACT_NAME": f"kaggle-worker-runtime-h2-h3-h4-{run_id}",
                "TARGET_PATH": "kaggle_worker/requirements.lock",
                "BASE_BRANCH": "main",
            }
        )
        if summary_file is not None:
            env["GITHUB_STEP_SUMMARY"] = str(summary_file)
        if output_file is not None:
            env["GITHUB_OUTPUT"] = str(output_file)
        return subprocess.run(
            ["bash", str(SCRIPT_PATH)],
            cwd=work,
            env=env,
            text=True,
            capture_output=True,
        )

    def test_creates_branch_with_normal_push_and_opens_pr_when_remote_missing(self) -> None:
        with tempfile.TemporaryDirectory(prefix="promote_lock_new_") as td:
            tmp = Path(td)
            remote, _seed, work, state_file = self._setup_fixture(tmp)
            summary = tmp / "summary.md"
            output = tmp / "gh_output.txt"
            res = self._run_script(work, tmp / "bin", state_file, summary_file=summary, output_file=output)
            self.assertEqual(res.returncode, 0, msg=res.stdout + res.stderr)
            self.assertIn("created_and_pushed", summary.read_text(encoding="utf-8"))
            self.assertIn("https://github.com/owner/repo/pull/7", res.stdout)

            branch_sha = self._git(
                remote, "rev-parse", "refs/heads/chore/promote-requirements-lock-52542285653"
            ).stdout.strip()
            outputs = _parse_github_output(output)
            self.assertEqual(outputs.get("status"), "pr_created")
            self.assertEqual(outputs.get("branch"), "chore/promote-requirements-lock-52542285653")
            self.assertEqual(outputs.get("pr_number"), "7")
            self.assertEqual(outputs.get("head_sha"), branch_sha)

            state = json.loads(state_file.read_text(encoding="utf-8"))
            view_calls = [c for c in state["calls"] if c[:2] == ["pr", "view"]]
            self.assertEqual(len(view_calls), 1)
            self.assertIn("number,url,headRefOid", view_calls[0])

            # Remote branch exists and holds exact bytes; main untouched.
            pushed = subprocess.run(
                ["git", "show", "refs/heads/chore/promote-requirements-lock-52542285653:kaggle_worker/requirements.lock"],
                cwd=remote,
                capture_output=True,
                check=True,
            ).stdout
            self.assertEqual(pushed, SAMPLE_LOCK)
            main_check = subprocess.run(
                ["git", "cat-file", "-e", "refs/heads/main:kaggle_worker/requirements.lock"],
                cwd=remote,
                capture_output=True,
            )
            self.assertNotEqual(main_check.returncode, 0)

    def test_reuses_identical_existing_branch_even_on_shallow_checkout_without_stale_info(self) -> None:
        with tempfile.TemporaryDirectory(prefix="promote_lock_reuse_") as td:
            tmp = Path(td)
            _remote, seed, work, state_file = self._setup_fixture(tmp)
            branch = "chore/promote-requirements-lock-52542285653"
            # Pre-create the remote branch directly from seed so `work` (depth=1) lacks tracking ref.
            self._git(seed, "checkout", "-b", branch)
            (seed / "kaggle_worker" / "requirements.lock").write_bytes(SAMPLE_LOCK)
            self._git(seed, "add", "kaggle_worker/requirements.lock")
            self._git(seed, "commit", "-m", "existing verified lock")
            self._git(seed, "push", "origin", branch)
            # Advance main afterwards to mimic syncing workflow fixes before re-running promotion.
            self._git(seed, "checkout", "main")
            (seed / "README.md").write_text("base\nupdated\n", encoding="utf-8")
            self._git(seed, "add", "README.md")
            self._git(seed, "commit", "-m", "advance main")
            self._git(seed, "push", "origin", "main")
            self._git(work, "fetch", "--depth=1", "origin", "main")
            self._git(work, "reset", "--hard", "origin/main")

            state = json.loads(state_file.read_text(encoding="utf-8"))
            state["compare_response"] = {
                "status": "diverged",
                "ahead_by": 1,
                "behind_by": 1,
                "files": [{"filename": "kaggle_worker/requirements.lock"}],
            }
            state_file.write_text(json.dumps(state), encoding="utf-8")

            summary = tmp / "summary.md"
            out1 = tmp / "out1.txt"
            out2 = tmp / "out2.txt"
            res = self._run_script(work, tmp / "bin", state_file, summary_file=summary, output_file=out1)
            self.assertEqual(res.returncode, 0, msg=res.stdout + res.stderr)
            self.assertIn("reused_existing", summary.read_text(encoding="utf-8"))
            self.assertIn("https://github.com/owner/repo/pull/7", res.stdout)
            remote_sha = self._git(work, "ls-remote", "--heads", "origin", f"refs/heads/{branch}").stdout.split()[0]
            self.assertEqual(_parse_github_output(out1).get("status"), "pr_created")
            self.assertEqual(_parse_github_output(out1).get("head_sha"), remote_sha)

            # Re-running again must detect the open PR, request headRefOid, confirm match and NOT create a duplicate.
            res2 = self._run_script(work, tmp / "bin", state_file, summary_file=summary, output_file=out2)
            self.assertEqual(res2.returncode, 0, msg=res2.stdout + res2.stderr)
            self.assertIn("Nenhuma PR duplicada criada", res2.stdout)
            outputs2 = _parse_github_output(out2)
            self.assertEqual(outputs2.get("status"), "pr_reused")
            self.assertEqual(outputs2.get("branch"), branch)
            self.assertEqual(outputs2.get("pr_number"), "7")
            self.assertEqual(outputs2.get("head_sha"), remote_sha)
            final_state = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertEqual(len(final_state["open_prs"]), 1)
            open_list_calls = [c for c in final_state["calls"] if c[:2] == ["pr", "list"] and "open" in c]
            self.assertTrue(all("number,url,headRefOid" in c for c in open_list_calls))

    def test_aborts_without_overwriting_when_remote_branch_has_different_lockfile(self) -> None:
        with tempfile.TemporaryDirectory(prefix="promote_lock_diff_") as td:
            tmp = Path(td)
            remote, seed, work, state_file = self._setup_fixture(tmp)
            branch = "chore/promote-requirements-lock-52542285653"
            self._git(seed, "checkout", "-b", branch)
            (seed / "kaggle_worker" / "requirements.lock").write_bytes(OTHER_LOCK)
            self._git(seed, "add", "kaggle_worker/requirements.lock")
            self._git(seed, "commit", "-m", "divergent lock")
            self._git(seed, "push", "origin", branch)
            before_sha = self._git(remote, "rev-parse", f"refs/heads/{branch}").stdout.strip()

            res = self._run_script(work, tmp / "bin", state_file)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("SHA-256 diferente", res.stderr)
            self.assertIn("sem sobrescrever", res.stderr)
            after_sha = self._git(remote, "rev-parse", f"refs/heads/{branch}").stdout.strip()
            self.assertEqual(before_sha, after_sha)

    def test_aborts_without_overwriting_when_remote_branch_modifies_extra_files(self) -> None:
        with tempfile.TemporaryDirectory(prefix="promote_lock_extra_") as td:
            tmp = Path(td)
            _remote, seed, work, state_file = self._setup_fixture(tmp)
            branch = "chore/promote-requirements-lock-52542285653"
            self._git(seed, "checkout", "-b", branch)
            (seed / "kaggle_worker" / "requirements.lock").write_bytes(SAMPLE_LOCK)
            (seed / "unexpected.txt").write_text("oops\n", encoding="utf-8")
            self._git(seed, "add", "kaggle_worker/requirements.lock", "unexpected.txt")
            self._git(seed, "commit", "-m", "extra file")
            self._git(seed, "push", "origin", branch)

            state = json.loads(state_file.read_text(encoding="utf-8"))
            state["compare_response"] = {
                "status": "ahead",
                "ahead_by": 1,
                "behind_by": 0,
                "files": [
                    {"filename": "kaggle_worker/requirements.lock"},
                    {"filename": "unexpected.txt"},
                ],
            }
            state_file.write_text(json.dumps(state), encoding="utf-8")

            res = self._run_script(work, tmp / "bin", state_file)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("arquivos além de", res.stderr)

    def test_aborts_when_remote_branch_missing_target_file(self) -> None:
        with tempfile.TemporaryDirectory(prefix="promote_lock_missing_") as td:
            tmp = Path(td)
            _remote, seed, work, state_file = self._setup_fixture(tmp)
            branch = "chore/promote-requirements-lock-52542285653"
            self._git(seed, "checkout", "-b", branch)
            (seed / "other.txt").write_text("nope\n", encoding="utf-8")
            self._git(seed, "add", "other.txt")
            self._git(seed, "commit", "-m", "no lock")
            self._git(seed, "push", "origin", branch)

            res = self._run_script(work, tmp / "bin", state_file)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("NÃO contém", res.stderr)

    def test_exits_zero_when_main_already_contains_identical_lockfile(self) -> None:
        with tempfile.TemporaryDirectory(prefix="promote_lock_main_") as td:
            tmp = Path(td)
            _remote, seed, work, state_file = self._setup_fixture(tmp)
            (seed / "kaggle_worker" / "requirements.lock").write_bytes(SAMPLE_LOCK)
            self._git(seed, "add", "kaggle_worker/requirements.lock")
            self._git(seed, "commit", "-m", "lock already merged")
            self._git(seed, "push", "origin", "main")
            self._git(work, "fetch", "--depth=1", "origin", "main")
            self._git(work, "reset", "--hard", "origin/main")

            output = tmp / "out_already.txt"
            res = self._run_script(work, tmp / "bin", state_file, output_file=output)
            self.assertEqual(res.returncode, 0, msg=res.stdout + res.stderr)
            self.assertIn("já contém exatamente", res.stdout)
            outputs = _parse_github_output(output)
            self.assertEqual(outputs.get("status"), "already_on_base")
            self.assertEqual(outputs.get("head_sha"), "")
            self.assertEqual(outputs.get("pr_number"), "")
            self.assertFalse(_eval_promote_job_condition(outputs["status"], outputs["head_sha"]))
            final_state = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertEqual(final_state["calls"], [])

    def test_reports_actionable_hint_if_gh_pr_create_denied(self) -> None:
        with tempfile.TemporaryDirectory(prefix="promote_lock_pr_fail_") as td:
            tmp = Path(td)
            _remote, _seed, work, state_file = self._setup_fixture(tmp)
            state = json.loads(state_file.read_text(encoding="utf-8"))
            state["fail_pr_create"] = True
            state_file.write_text(json.dumps(state), encoding="utf-8")

            res = self._run_script(work, tmp / "bin", state_file)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("Allow GitHub Actions to create and approve pull requests", res.stderr)

    def test_rejects_local_sha_mismatch_and_invalid_run_id(self) -> None:
        with tempfile.TemporaryDirectory(prefix="promote_lock_bad_input_") as td:
            tmp = Path(td)
            _remote, _seed, work, state_file = self._setup_fixture(tmp)
            res_sha = self._run_script(work, tmp / "bin", state_file, expected_sha="0" * 64)
            self.assertNotEqual(res_sha.returncode, 0)
            self.assertIn("SHA-256 local", res_sha.stderr)

            res_id = self._run_script(work, tmp / "bin", state_file, run_id="123;rm -rf /")
            self.assertNotEqual(res_id.returncode, 0)
            self.assertIn("RUN_ID inválido", res_id.stderr)

    def test_script_and_workflow_never_use_force_push_or_push_to_main(self) -> None:
        script = SCRIPT_PATH.read_text(encoding="utf-8")
        wf = (REPO_ROOT / ".github" / "workflows" / "promote_requirements_lock.yml").read_text(encoding="utf-8")
        for text in (script, wf):
            self.assertNotIn("--force-with-lease", text)
            self.assertNotIn("push --force", text)
            self.assertNotIn("push -f ", text)
            self.assertNotIn("gh pr merge", text)
            self.assertNotIn("gh pr review --approve", text)
            self.assertNotIn("enablePullRequestAutoMerge", text)
            self.assertNotIn("kaggle kernels push", text)
            self.assertNotIn("enable_internet: true", text)
        self.assertIn('git push -u origin "HEAD:refs/heads/${BRANCH}"', script)
        self.assertIn("bash scripts/ci/promote_requirements_lock.sh", wf)

    def test_fails_closed_when_reused_pr_head_sha_diverges_from_remote_branch(self) -> None:
        with tempfile.TemporaryDirectory(prefix="promote_lock_pr_sha_diff_") as td:
            tmp = Path(td)
            remote, seed, work, state_file = self._setup_fixture(tmp)
            branch = "chore/promote-requirements-lock-52542285653"
            self._git(seed, "checkout", "-b", branch)
            (seed / "kaggle_worker" / "requirements.lock").write_bytes(SAMPLE_LOCK)
            self._git(seed, "add", "kaggle_worker/requirements.lock")
            self._git(seed, "commit", "-m", "existing verified lock")
            self._git(seed, "push", "origin", branch)
            real_sha = self._git(remote, "rev-parse", f"refs/heads/{branch}").stdout.strip()
            fake_sha = ("0" if real_sha[0] != "0" else "1") * 40

            state = json.loads(state_file.read_text(encoding="utf-8"))
            state["open_prs"] = [
                {
                    "number": 9,
                    "url": "https://github.com/owner/repo/pull/9",
                    "headRefOid": fake_sha,
                }
            ]
            state_file.write_text(json.dumps(state), encoding="utf-8")

            output = tmp / "out_mismatch.txt"
            res = self._run_script(work, tmp / "bin", state_file, output_file=output)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("Divergência de SHA", res.stderr)
            self.assertEqual(_parse_github_output(output), {})

    def test_fails_closed_when_created_pr_head_sha_diverges(self) -> None:
        with tempfile.TemporaryDirectory(prefix="promote_lock_created_sha_diff_") as td:
            tmp = Path(td)
            _remote, _seed, work, state_file = self._setup_fixture(tmp)
            state = json.loads(state_file.read_text(encoding="utf-8"))
            state["override_created_head_oid"] = "deadbeef" * 5
            state_file.write_text(json.dumps(state), encoding="utf-8")

            output = tmp / "out_created_mismatch.txt"
            res = self._run_script(work, tmp / "bin", state_file, output_file=output)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("Divergência de SHA", res.stderr)
            self.assertEqual(_parse_github_output(output), {})

    def test_fails_closed_when_created_pr_cannot_be_confirmed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="promote_lock_pr_missing_") as td:
            tmp = Path(td)
            _remote, _seed, work, state_file = self._setup_fixture(tmp)
            state = json.loads(state_file.read_text(encoding="utf-8"))
            state["fail_pr_view"] = True
            state_file.write_text(json.dumps(state), encoding="utf-8")

            output = tmp / "out_missing.txt"
            res = self._run_script(work, tmp / "bin", state_file, output_file=output)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("Falha ao consultar a PR criada", res.stderr)
            self.assertEqual(_parse_github_output(output), {})

    def test_fails_closed_when_created_pr_returns_empty_or_missing_head_oid(self) -> None:
        for label, payload in [
            ("empty_json", "{}"),
            ("empty_list", "[]"),
            ("missing_head_oid", json.dumps({"number": 11, "url": "https://github.com/owner/repo/pull/11"})),
        ]:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory(prefix=f"promote_lock_{label}_") as td:
                    tmp = Path(td)
                    _remote, _seed, work, state_file = self._setup_fixture(tmp)
                    state = json.loads(state_file.read_text(encoding="utf-8"))
                    state["pr_view_raw"] = payload
                    state_file.write_text(json.dumps(state), encoding="utf-8")

                    output = tmp / "out_bad_view.txt"
                    res = self._run_script(work, tmp / "bin", state_file, output_file=output)
                    self.assertNotEqual(res.returncode, 0)
                    self.assertEqual(_parse_github_output(output), {})

    def test_fails_closed_when_multiple_open_prs_exist_for_same_branch(self) -> None:
        with tempfile.TemporaryDirectory(prefix="promote_lock_multi_pr_") as td:
            tmp = Path(td)
            remote, seed, work, state_file = self._setup_fixture(tmp)
            branch = "chore/promote-requirements-lock-52542285653"
            self._git(seed, "checkout", "-b", branch)
            (seed / "kaggle_worker" / "requirements.lock").write_bytes(SAMPLE_LOCK)
            self._git(seed, "add", "kaggle_worker/requirements.lock")
            self._git(seed, "commit", "-m", "existing verified lock")
            self._git(seed, "push", "origin", branch)
            real_sha = self._git(remote, "rev-parse", f"refs/heads/{branch}").stdout.strip()

            state = json.loads(state_file.read_text(encoding="utf-8"))
            state["open_prs"] = [
                {"number": 9, "url": "https://github.com/owner/repo/pull/9", "headRefOid": real_sha},
                {"number": 10, "url": "https://github.com/owner/repo/pull/10", "headRefOid": real_sha},
            ]
            state_file.write_text(json.dumps(state), encoding="utf-8")

            output = tmp / "out_multi.txt"
            res = self._run_script(work, tmp / "bin", state_file, output_file=output)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("Múltiplas PRs abertas", res.stderr)
            self.assertEqual(_parse_github_output(output), {})

    def test_workflow_conditions_least_privilege_and_no_secrets(self) -> None:
        wf = (REPO_ROOT / ".github" / "workflows" / "promote_requirements_lock.yml").read_text(encoding="utf-8")
        offline_wf = (REPO_ROOT / ".github" / "workflows" / "homologate_kaggle_worker.yml").read_text(encoding="utf-8")
        runtime_wf = (REPO_ROOT / ".github" / "workflows" / "homologate_kaggle_worker_runtime.yml").read_text(encoding="utf-8")

        # Permissões mínimas: raiz vazia, escrita somente em `promote`, leitura apenas nos jobs de homologação.
        self.assertIn("\npermissions: {}\n", wf)
        promote_job = _extract_job_block(wf, "promote")
        offline_job = _extract_job_block(wf, "homologate_pr_offline")
        runtime_job = _extract_job_block(wf, "homologate_pr_runtime")

        self.assertIn("permissions:\n      actions: read\n      contents: write\n      pull-requests: write", promote_job)
        self.assertIn("permissions:\n      contents: read", offline_job)
        self.assertIn("permissions:\n      contents: read", runtime_job)
        self.assertNotIn("write", offline_job)
        self.assertNotIn("write", runtime_job)
        self.assertNotIn("actions: read", offline_job)
        self.assertNotIn("actions: read", runtime_job)

        # Sem transmissão de secrets nem merge/aprovação automática.
        for job in (offline_job, runtime_job):
            self.assertNotIn("secrets:", job)
            self.assertNotIn("inherit", job)
        for text in (wf, offline_wf, runtime_wf):
            self.assertNotIn("secrets.", text)
            self.assertNotIn("secrets: inherit", text)
            self.assertNotIn("gh pr merge", text)
            self.assertNotIn("gh pr review --approve", text)
            self.assertNotIn("enablePullRequestAutoMerge", text)
            self.assertNotIn("auto-merge", text)

        # Condição estrita nos dois jobs reutilizáveis.
        expected_if = (
            "if: (needs.promote.outputs.status == 'pr_created' || "
            "needs.promote.outputs.status == 'pr_reused') && "
            "needs.promote.outputs.head_sha != ''"
        )
        self.assertIn(expected_if, offline_job)
        self.assertIn(expected_if, runtime_job)

        # Matriz de decisão da condição.
        sha = "a" * 40
        self.assertTrue(_eval_promote_job_condition("pr_created", sha))
        self.assertTrue(_eval_promote_job_condition("pr_reused", sha))
        self.assertFalse(_eval_promote_job_condition("already_on_base", ""))
        self.assertFalse(_eval_promote_job_condition("already_on_base", sha))
        self.assertFalse(_eval_promote_job_condition("pr_created", ""))
        self.assertFalse(_eval_promote_job_condition("pr_reused", ""))
        self.assertFalse(_eval_promote_job_condition("", sha))
        self.assertFalse(_eval_promote_job_condition("unexpected_status", sha))

        # Workflows reutilizáveis só têm contents: read e aceitam workflow_call.
        for reusable in (offline_wf, runtime_wf):
            self.assertIn("\n  workflow_call:\n", reusable)
            self.assertIn("checkout_ref:", reusable)
            self.assertIn("permissions:\n  contents: read\n", reusable)
            self.assertNotIn("actions: read", reusable)
            self.assertNotIn("write", reusable.split("jobs:", 1)[0])
            self.assertIn("ref: ${{ inputs.checkout_ref || github.sha }}", reusable)
            self.assertIn("persist-credentials: false", reusable)


if __name__ == "__main__":
    unittest.main()
