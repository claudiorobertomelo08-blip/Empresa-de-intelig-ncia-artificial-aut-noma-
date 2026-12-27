"""Testes unitários de checkpoint atômico, cota de artefatos e retomada em nova sessão."""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kaggle_worker.checkpoint import (  # noqa: E402
    ArtifactBudget,
    CheckpointError,
    CheckpointStore,
    TaskCheckpoint,
)
from kaggle_worker.gateway_client import GatewayClient, GatewayConfig  # noqa: E402
from kaggle_worker.worker_runner import EpisodicWorkerRunner, TaskLease  # noqa: E402


class _NoOpBackend:
    def click(self, x: int, y: int, button: str = "left", clicks: int = 1) -> None: ...
    def move_to(self, x: int, y: int) -> None: ...
    def drag_and_drop(self, x1: int, y1: int, x2: int, y2: int) -> None: ...
    def scroll(self, x: int, y: int, delta_x: int, delta_y: int) -> None: ...
    def type_text(self, text: str) -> None: ...
    def press_key(self, key: str) -> None: ...
    def hotkey(self, keys: list[str]) -> None: ...
    def wait(self, seconds: float) -> None: ...
    def navigate(self, url: str) -> None: ...
    def screenshot(self) -> str:
        return "noop.png"


class TestCheckpointAndResume(unittest.TestCase):
    def test_atomic_save_load_and_tamper_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            store = CheckpointStore(base / "ckpts", base / "arts", retention_count=2)
            now = time.time()
            ckpt = TaskCheckpoint(
                schema_version="1.0",
                task_id="task-001",
                lease_id="lease-abc",
                step_index=3,
                max_steps=10,
                status="paused",
                current_url="https://example.com/view?token=must_be_redacted",
                last_action="scroll",
                classification="step_limit_reached",
                reason="pausa controlada",
                started_at_epoch=now - 5,
                updated_at_epoch=now,
                elapsed_seconds=5.0,
                metadata={"authorization": "Bearer secret-val"},
            )
            latest = store.save(ckpt)
            loaded = store.load_latest("task-001")
            self.assertEqual(loaded.step_index, 3)
            self.assertNotIn("must_be_redacted", loaded.current_url)
            self.assertEqual(loaded.metadata["authorization"], "[REDACTED]")

            # Adultera payload e espera falha de integridade SHA-256
            data = json.loads(latest.read_text(encoding="utf-8"))
            data["checkpoint"]["step_index"] = 99
            latest.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(CheckpointError):
                store.load_latest("task-001")

    def test_artifact_budget_limits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            arts = base / "arts"
            arts.mkdir()
            store = CheckpointStore(
                base / "ckpts",
                arts,
                budget=ArtifactBudget(max_screenshots=1, max_screenshot_bytes=100, max_total_artifacts_mb=1),
            )
            shot1 = arts / "s1.png"
            shot1.write_bytes(b"x" * 50)
            shot2 = arts / "s2.png"
            shot2.write_bytes(b"x" * 50)
            now = time.time()
            ckpt = TaskCheckpoint(
                schema_version="1.0",
                task_id="task-budget",
                lease_id="l1",
                step_index=0,
                max_steps=5,
                status="running",
                current_url="https://example.com",
                last_action=None,
                classification=None,
                reason=None,
                started_at_epoch=now,
                updated_at_epoch=now,
                elapsed_seconds=0.0,
            )
            store.register_artifact(ckpt, shot1, "screenshot")
            with self.assertRaises(CheckpointError):
                store.register_artifact(ckpt, shot2, "screenshot")

    def test_runner_stops_on_blocked_authorization_and_saves_resume_checkpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            policy = json.loads((ROOT / "config" / "allowlist.policy.json").read_text(encoding="utf-8"))
            cfg = json.loads((ROOT / "config" / "worker.config.json").read_text(encoding="utf-8"))
            store = CheckpointStore(base / "ckpts", base / "arts")
            gw = GatewayClient(
                GatewayConfig(
                    base_url=cfg["gateway"]["base_url"],
                    worker_id="test-worker",
                    endpoints=cfg["gateway"]["endpoints"],
                ),
                dry_run=True,
            )
            runner = EpisodicWorkerRunner(policy=policy, checkpoint_store=store, gateway=gw)
            lease = TaskLease(
                task_id="task-resume",
                lease_id="lease-1",
                allowed_domains=["example.com"],
                max_steps=10,
                max_duration_seconds=60,
                resume_from_step=2,
            )
            outcome = runner.run_task(
                lease,
                backend=_NoOpBackend(),
                snapshot_provider=lambda: {
                    "url": "https://example.com/login",
                    "title": "Login",
                    "visible_text_sample": "Sign in to continue",
                    "has_password_input": True,
                },
                action_planner=lambda step, snap: {"action": "done", "params": {"reason": "never"}},
            )
            self.assertEqual(outcome.status, "blocked")
            self.assertEqual(outcome.classification, "blocked_authorization")
            loaded = store.load_latest("task-resume")
            self.assertEqual(loaded.step_index, 2)
            self.assertEqual(loaded.classification, "blocked_authorization")


if __name__ == "__main__":
    unittest.main()
