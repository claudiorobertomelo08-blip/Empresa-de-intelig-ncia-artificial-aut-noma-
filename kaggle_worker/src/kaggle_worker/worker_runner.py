"""Orquestrador episódico do Kaggle Worker: execução limitada, checkpoint e liberação controlada.

Regras:
- Nunca redefine a missão recebida do OpenCode via gateway.
- Para imediatamente em: blocked_authorization, dependency_unavailable, limite de passos,
  limite de tempo ou falhas consecutivas.
- Sempre persiste checkpoint e tenta liberar a tarefa no encerramento (try/finally).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from .allowlist_executor import ActionBackend, ActionRejectedError, AllowlistExecutor
from .checkpoint import CheckpointStore, TaskCheckpoint
from .gateway_client import GatewayClient
from .safety import BLOCKED_AUTHORIZATION, detect_authorization_block


@dataclass(frozen=True)
class TaskLease:
    """Contrato mínimo de tarefa entregue pelo gateway HTTPS."""

    task_id: str
    lease_id: str
    allowed_domains: list[str]
    max_steps: int
    max_duration_seconds: int
    resume_from_step: int = 0


@dataclass(frozen=True)
class WorkerOutcome:
    """Resultado final da execução episódica."""

    task_id: str
    status: str
    classification: str | None
    steps_executed: int
    reason: str
    checkpoint_path: str


class EpisodicWorkerRunner:
    """Executa uma única tarefa episódica com guarda-corpos rígidos."""

    def __init__(
        self,
        *,
        policy: dict[str, Any],
        checkpoint_store: CheckpointStore,
        gateway: GatewayClient,
        max_consecutive_failures: int = 3,
    ) -> None:
        self.policy = policy
        self.checkpoint_store = checkpoint_store
        self.gateway = gateway
        self.max_consecutive_failures = max(1, int(max_consecutive_failures))

    def run_task(
        self,
        lease: TaskLease,
        *,
        backend: ActionBackend,
        snapshot_provider: Callable[[], dict[str, Any]],
        action_planner: Callable[[int, dict[str, Any]], dict[str, Any]],
    ) -> WorkerOutcome:
        executor = AllowlistExecutor(self.policy, allowed_domains_override=lease.allowed_domains)
        started_at = time.time()
        checkpoint = TaskCheckpoint(
            schema_version="1.0",
            task_id=lease.task_id,
            lease_id=lease.lease_id,
            step_index=lease.resume_from_step,
            max_steps=lease.max_steps,
            status="running",
            current_url="",
            last_action=None,
            classification=None,
            reason=None,
            started_at_epoch=started_at,
            updated_at_epoch=started_at,
            elapsed_seconds=0.0,
        )
        consecutive_failures = 0
        final_status = "released"
        final_classification: str | None = None
        final_reason = "encerrado"
        last_ckpt_path = self.checkpoint_store.save(checkpoint)

        try:
            for step in range(lease.resume_from_step, lease.max_steps):
                elapsed = time.time() - started_at
                if elapsed >= lease.max_duration_seconds:
                    final_status = "paused"
                    final_classification = "time_limit_reached"
                    final_reason = f"Duração máxima atingida ({lease.max_duration_seconds}s)."
                    break

                snapshot = snapshot_provider()
                checkpoint.current_url = str(snapshot.get("url", ""))
                checkpoint.step_index = step
                checkpoint.updated_at_epoch = time.time()
                checkpoint.elapsed_seconds = checkpoint.updated_at_epoch - started_at

                auth_check = detect_authorization_block(
                    url=str(snapshot.get("url", "")),
                    title=str(snapshot.get("title", "")),
                    visible_text=str(snapshot.get("visible_text_sample", "")),
                    has_password_input=bool(snapshot.get("has_password_input", False)),
                    policy=self.policy,
                )
                if auth_check.blocked:
                    final_status = "blocked"
                    final_classification = BLOCKED_AUTHORIZATION
                    final_reason = auth_check.reason
                    self.gateway.block_task(
                        lease.task_id, lease.lease_id, BLOCKED_AUTHORIZATION, final_reason
                    )
                    break

                raw_action = action_planner(step, snapshot)
                try:
                    result = executor.execute(raw_action, backend)
                    consecutive_failures = 0
                    checkpoint.last_action = result.action
                except ActionRejectedError as exc:
                    consecutive_failures += 1
                    checkpoint.last_action = f"rejected:{exc}"
                    if consecutive_failures >= self.max_consecutive_failures:
                        final_status = "failed"
                        final_classification = "action_rejected_limit"
                        final_reason = str(exc)
                        self.gateway.fail_task(lease.task_id, lease.lease_id, final_reason)
                        break
                    last_ckpt_path = self.checkpoint_store.save(checkpoint)
                    continue

                last_ckpt_path = self.checkpoint_store.save(checkpoint)
                self.gateway.send_checkpoint(lease.task_id, lease.lease_id, checkpoint.to_dict())

                if result.action == "done":
                    final_status = "completed"
                    final_classification = "ok"
                    final_reason = result.detail or "Tarefa concluída."
                    self.gateway.complete_task(
                        lease.task_id,
                        lease.lease_id,
                        {"steps_executed": step + 1, "reason": final_reason},
                    )
                    break

                if result.action == "fail":
                    final_status = "failed"
                    final_classification = "executor_reported_failure"
                    final_reason = result.detail or "Falha reportada."
                    self.gateway.fail_task(lease.task_id, lease.lease_id, final_reason)
                    break
            else:
                final_status = "paused"
                final_classification = "step_limit_reached"
                final_reason = f"Limite máximo de passos atingido ({lease.max_steps})."
        finally:
            checkpoint.status = final_status
            checkpoint.classification = final_classification
            checkpoint.reason = final_reason
            checkpoint.updated_at_epoch = time.time()
            checkpoint.elapsed_seconds = checkpoint.updated_at_epoch - started_at
            last_ckpt_path = self.checkpoint_store.save(checkpoint)
            if final_status in {"paused", "released"}:
                self.gateway.release_task(lease.task_id, lease.lease_id, final_reason)

        return WorkerOutcome(
            task_id=lease.task_id,
            status=final_status,
            classification=final_classification,
            steps_executed=checkpoint.step_index + (1 if final_status == "completed" else 0),
            reason=final_reason,
            checkpoint_path=str(last_ckpt_path),
        )
