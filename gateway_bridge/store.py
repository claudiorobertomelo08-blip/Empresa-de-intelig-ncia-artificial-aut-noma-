"""Armazenamento em memória (thread-safe) para demonstração mínima do Gateway.

ATENÇÃO: DBOS/Postgres continuam sendo a fonte de verdade durável da arquitetura.
Este módulo existe somente para validar o fluxo ponta a ponta sem acesso direto
do Worker ao banco nem dependência de infraestrutura externa.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from kaggle_worker.gateway_client import LeaseIdentity
from kaggle_worker.safety import redact_mapping, redact_text

from .protocol import MAX_AUDIT_EVENTS


class TaskNotFoundError(KeyError):
    """Tarefa inexistente no armazenamento."""


class LeaseConflictError(RuntimeError):
    """Conflito de idempotência, lease antiga, expirada ou ownership divergente."""


@dataclass
class TaskRecord:
    task_id: str
    workflow_id: str
    idempotency_key: str
    task_kind: str
    instruction: str
    allowed_domains: list[str]
    max_steps: int
    max_duration_seconds: int
    requested_by: str
    status: str = "queued"
    created_at_epoch: float = field(default_factory=time.time)
    updated_at_epoch: float = field(default_factory=time.time)
    attempt: int = 0
    lease_id: str | None = None
    lease_generation: int = 0
    lease_owner: str | None = None
    lease_expires_at_epoch: float | None = None
    last_step_index: int = 0
    classification: str | None = None
    reason: str | None = None
    summary: dict[str, Any] | None = None
    checkpoints: list[dict[str, Any]] = field(default_factory=list)

    def submission_fingerprint(self) -> tuple[Any, ...]:
        return (
            self.workflow_id,
            self.task_kind,
            self.instruction,
            tuple(self.allowed_domains),
            self.max_steps,
            self.max_duration_seconds,
            self.requested_by,
        )

    def lease_identity(self) -> LeaseIdentity | None:
        if not self.lease_id or self.attempt < 1 or self.lease_generation < 1:
            return None
        return LeaseIdentity(
            task_id=self.task_id,
            workflow_id=self.workflow_id,
            idempotency_key=self.idempotency_key,
            attempt=self.attempt,
            lease_id=self.lease_id,
            lease_generation=self.lease_generation,
        )

    def to_public_dict(self) -> dict[str, Any]:
        identity = self.lease_identity()
        return {
            "task_id": self.task_id,
            "workflow_id": self.workflow_id,
            "idempotency_key": self.idempotency_key,
            "task_kind": self.task_kind,
            "instruction": self.instruction,
            "allowed_domains": list(self.allowed_domains),
            "max_steps": self.max_steps,
            "max_duration_seconds": self.max_duration_seconds,
            "requested_by": self.requested_by,
            "status": self.status,
            "attempt": self.attempt,
            "lease_id": self.lease_id,
            "lease_generation": self.lease_generation,
            "lease_owner": self.lease_owner,
            "lease_expires_at_epoch": self.lease_expires_at_epoch,
            "last_step_index": self.last_step_index,
            "classification": self.classification,
            "reason": self.reason,
            "summary": redact_mapping(self.summary) if self.summary is not None else None,
            "checkpoint_count": len(self.checkpoints),
            "created_at_epoch": round(self.created_at_epoch, 3),
            "updated_at_epoch": round(self.updated_at_epoch, 3),
            "lease": identity.to_contract_dict() if identity is not None else None,
        }


class InMemoryTaskStore:
    """Fila e máquina de estados de leases com validação estrita em memória."""

    def __init__(self, *, lease_ttl_seconds: float = 120.0) -> None:
        self._lock = threading.Lock()
        self._lease_ttl_seconds = max(1.0, float(lease_ttl_seconds))
        self._tasks: dict[str, TaskRecord] = {}
        self._by_idempotency: dict[str, str] = {}
        self._queue: list[str] = []
        self._audit_events: list[dict[str, Any]] = []

    def record_audit(self, event: dict[str, Any]) -> None:
        with self._lock:
            self._audit_events.append(redact_mapping(event))
            if len(self._audit_events) > MAX_AUDIT_EVENTS:
                self._audit_events = self._audit_events[-MAX_AUDIT_EVENTS:]

    def get_audit_events(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._audit_events]

    def submit_task(self, validated: dict[str, Any]) -> tuple[TaskRecord, bool]:
        with self._lock:
            idem = validated["idempotency_key"]
            candidate_fp = (
                validated["workflow_id"],
                validated["task_kind"],
                validated["instruction"],
                tuple(validated["allowed_domains"]),
                validated["max_steps"],
                validated["max_duration_seconds"],
                validated["requested_by"],
            )
            existing_id = self._by_idempotency.get(idem)
            if existing_id is not None:
                existing = self._tasks[existing_id]
                if existing.submission_fingerprint() != candidate_fp:
                    raise LeaseConflictError(
                        "Conflito de idempotency_key com payload divergente."
                    )
                return existing, True

            task_id = f"task-{uuid.uuid4().hex[:12]}"
            record = TaskRecord(
                task_id=task_id,
                workflow_id=validated["workflow_id"],
                idempotency_key=idem,
                task_kind=validated["task_kind"],
                instruction=validated["instruction"],
                allowed_domains=list(validated["allowed_domains"]),
                max_steps=validated["max_steps"],
                max_duration_seconds=validated["max_duration_seconds"],
                requested_by=validated["requested_by"],
            )
            self._tasks[task_id] = record
            self._by_idempotency[idem] = task_id
            self._queue.append(task_id)
            return record, False

    def get_task(self, task_id: str) -> TaskRecord:
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is None:
                raise TaskNotFoundError(task_id)
            return rec

    def list_tasks(self, *, limit: int = 50) -> list[TaskRecord]:
        safe_limit = max(1, min(int(limit), 200))
        with self._lock:
            return list(reversed(list(self._tasks.values())))[:safe_limit]

    def get_checkpoints(self, task_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is None:
                return []
            return [
                {
                    "attempt": rec.attempt,
                    "lease_id": rec.lease_id,
                    "lease_generation": rec.lease_generation,
                    "payload": dict(cp),
                    "payload_sha256": "",
                    "created_at_epoch": rec.updated_at_epoch,
                }
                for cp in rec.checkpoints
            ]

    def _is_expired(self, rec: TaskRecord, now: float) -> bool:
        return rec.lease_expires_at_epoch is not None and now >= rec.lease_expires_at_epoch

    def claim_task(
        self,
        *,
        worker_id: str,
        task_id: str | None = None,
        workflow_id: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            now = time.time()
            # Reenfileira leases expiradas automaticamente para permitir retomada segura.
            for tid, rec in self._tasks.items():
                if rec.status == "leased" and self._is_expired(rec, now):
                    rec.status = "queued"
                    rec.lease_owner = None
                    rec.lease_expires_at_epoch = None
                    rec.updated_at_epoch = now
                    rec.reason = "lease_expired_requeued"
                    if tid not in self._queue:
                        self._queue.append(tid)

            chosen_id: str | None = None
            for tid in list(self._queue):
                rec = self._tasks[tid]
                if rec.status != "queued":
                    self._queue.remove(tid)
                    continue
                if task_id is not None and rec.task_id != task_id:
                    continue
                if workflow_id is not None and rec.workflow_id != workflow_id:
                    continue
                chosen_id = tid
                break

            if chosen_id is None:
                return None

            self._queue.remove(chosen_id)
            rec = self._tasks[chosen_id]
            rec.status = "leased"
            rec.attempt += 1
            rec.lease_generation += 1
            rec.lease_id = f"lease-{uuid.uuid4().hex[:12]}"
            rec.lease_owner = worker_id
            rec.lease_expires_at_epoch = now + self._lease_ttl_seconds
            rec.updated_at_epoch = now
            rec.reason = None
            return rec.to_public_dict()

    def _require_active_lease(
        self,
        worker_id: str,
        identity: LeaseIdentity,
        now: float,
    ) -> TaskRecord:
        rec = self._tasks.get(identity.task_id)
        if rec is None:
            raise LeaseConflictError("Tarefa não encontrada para esta lease.")
        if rec.status != "leased":
            raise LeaseConflictError(f"Lease não está ativa (status atual: {rec.status}).")
        if self._is_expired(rec, now):
            rec.status = "queued"
            rec.lease_owner = None
            rec.lease_expires_at_epoch = None
            rec.updated_at_epoch = now
            if rec.task_id not in self._queue:
                self._queue.append(rec.task_id)
            raise LeaseConflictError("Lease expirada.")
        if rec.lease_owner != worker_id:
            raise LeaseConflictError("worker_id não corresponde ao titular da lease.")
        if (
            rec.workflow_id != identity.workflow_id
            or rec.idempotency_key != identity.idempotency_key
            or rec.attempt != identity.attempt
            or rec.lease_id != identity.lease_id
            or rec.lease_generation != identity.lease_generation
        ):
            raise LeaseConflictError("Identidade da lease obsoleta ou divergente.")
        return rec

    def heartbeat(self, worker_id: str, identity: LeaseIdentity, step_index: int) -> dict[str, Any]:
        with self._lock:
            now = time.time()
            rec = self._require_active_lease(worker_id, identity, now)
            rec.last_step_index = max(rec.last_step_index, int(step_index))
            rec.lease_expires_at_epoch = now + self._lease_ttl_seconds
            rec.updated_at_epoch = now
            return {
                "accepted": True,
                "task_id": rec.task_id,
                "lease_id": rec.lease_id,
                "lease_generation": rec.lease_generation,
                "lease_expires_at_epoch": rec.lease_expires_at_epoch,
            }

    def checkpoint(
        self, worker_id: str, identity: LeaseIdentity, checkpoint_payload: dict[str, Any]
    ) -> dict[str, Any]:
        with self._lock:
            now = time.time()
            rec = self._require_active_lease(worker_id, identity, now)
            safe_ckpt = redact_mapping(checkpoint_payload)
            rec.checkpoints.append(safe_ckpt)
            if len(rec.checkpoints) > 20:
                rec.checkpoints = rec.checkpoints[-20:]
            rec.updated_at_epoch = now
            return {
                "accepted": True,
                "task_id": rec.task_id,
                "checkpoint_count": len(rec.checkpoints),
            }

    def complete(self, worker_id: str, identity: LeaseIdentity, summary: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            now = time.time()
            rec = self._require_active_lease(worker_id, identity, now)
            rec.status = "completed"
            rec.classification = "ok"
            rec.summary = redact_mapping(summary)
            rec.reason = redact_text(str(summary.get("reason", "completed")))[:300]
            rec.lease_expires_at_epoch = None
            rec.updated_at_epoch = now
            return {
                "accepted": True,
                "task_id": rec.task_id,
                "status": rec.status,
            }

    def fail(
        self,
        worker_id: str,
        identity: LeaseIdentity,
        *,
        reason: str,
        classification: str,
    ) -> dict[str, Any]:
        with self._lock:
            now = time.time()
            rec = self._require_active_lease(worker_id, identity, now)
            rec.status = "blocked" if classification in {"blocked_authorization", "needs_reconciliation", "domain_not_allowed"} else "failed"
            rec.classification = redact_text(classification)[:64]
            rec.reason = redact_text(reason)[:300]
            rec.lease_expires_at_epoch = None
            rec.updated_at_epoch = now
            return {
                "accepted": True,
                "task_id": rec.task_id,
                "status": rec.status,
                "classification": rec.classification,
            }

    def release(
        self,
        worker_id: str,
        identity: LeaseIdentity,
        *,
        reason: str,
        classification: str,
    ) -> dict[str, Any]:
        with self._lock:
            now = time.time()
            rec = self._require_active_lease(worker_id, identity, now)
            rec.status = "released"
            rec.classification = redact_text(classification)[:64]
            rec.reason = redact_text(reason)[:300]
            rec.lease_expires_at_epoch = None
            rec.updated_at_epoch = now
            return {
                "accepted": True,
                "task_id": rec.task_id,
                "status": rec.status,
            }
