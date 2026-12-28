"""Adaptador persistente SQLite (stdlib) atrás do Gateway HTTPS.

Contexto arquitetural e incompatibilidade concreta:
- O repositório e o sandbox atual não possuem DBOS Transact (`dbos`), driver
  PostgreSQL (`psycopg`/`psycopg2`) nem servidor PostgreSQL em execução.
- DBOS/PostgreSQL permanecem como arquitetura durável alvo de produção.
- Este adaptador implementa o mesmo contrato (`TaskStore`) usando `sqlite3`
  da biblioteca padrão em modo WAL + `synchronous=FULL` + transações atômicas,
  garantindo persistência real de tarefas, estados, leases, checkpoints e
  auditoria entre reinicializações do Gateway sem introduzir dependências
  externas nem acesso direto do Worker ao banco.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from kaggle_worker.gateway_client import LeaseIdentity
from kaggle_worker.safety import redact_mapping, redact_text

from .protocol import MAX_AUDIT_EVENTS
from .store import LeaseConflictError, TaskNotFoundError, TaskRecord

_MAX_CHECKPOINTS_PER_TASK = 50
_SCHEMA_VERSION = 1


def _canonical_sha256(obj: dict[str, Any]) -> str:
    raw = json.dumps(obj, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _row_to_task_record(row: sqlite3.Row, checkpoint_count: int) -> TaskRecord:
    summary = json.loads(row["summary_json"]) if row["summary_json"] else None
    rec = TaskRecord(
        task_id=row["task_id"],
        workflow_id=row["workflow_id"],
        idempotency_key=row["idempotency_key"],
        task_kind=row["task_kind"],
        instruction=row["instruction"],
        allowed_domains=json.loads(row["allowed_domains_json"]),
        max_steps=int(row["max_steps"]),
        max_duration_seconds=int(row["max_duration_seconds"]),
        requested_by=row["requested_by"],
        status=row["status"],
        created_at_epoch=float(row["created_at_epoch"]),
        updated_at_epoch=float(row["updated_at_epoch"]),
        attempt=int(row["attempt"]),
        lease_id=row["lease_id"],
        lease_generation=int(row["lease_generation"]),
        lease_owner=row["lease_owner"],
        lease_expires_at_epoch=(
            float(row["lease_expires_at_epoch"])
            if row["lease_expires_at_epoch"] is not None
            else None
        ),
        last_step_index=int(row["last_step_index"]),
        classification=row["classification"],
        reason=row["reason"],
        summary=summary,
        checkpoints=[{}] * int(checkpoint_count),
    )
    return rec


class SQLiteTaskStore:
    """Persistência durável transacional via SQLite (WAL) exclusiva do processo do Gateway."""

    def __init__(
        self,
        db_path: str | Path,
        *,
        lease_ttl_seconds: float = 120.0,
        busy_timeout_ms: int = 5000,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lease_ttl_seconds = max(1.0, float(lease_ttl_seconds))
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(
            str(self.db_path),
            timeout=max(1.0, busy_timeout_ms / 1000.0),
            isolation_level=None,
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        self._configure_and_migrate(busy_timeout_ms)
        self._restrict_file_permissions()
        self.recover_expired_leases()

    def _restrict_file_permissions(self) -> None:
        for suffix in ("", "-wal", "-shm"):
            p = Path(f"{self.db_path}{suffix}")
            if p.exists():
                try:
                    os.chmod(p, 0o600)
                except OSError:
                    pass

    def _configure_and_migrate(self, busy_timeout_ms: int) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=FULL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)};")
            self._conn.execute("BEGIN IMMEDIATE;")
            try:
                self._conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS schema_meta (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    );
                    """
                )
                self._conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS tasks (
                        seq INTEGER PRIMARY KEY AUTOINCREMENT,
                        task_id TEXT NOT NULL UNIQUE,
                        workflow_id TEXT NOT NULL,
                        idempotency_key TEXT NOT NULL UNIQUE,
                        task_kind TEXT NOT NULL,
                        instruction TEXT NOT NULL,
                        allowed_domains_json TEXT NOT NULL,
                        max_steps INTEGER NOT NULL,
                        max_duration_seconds INTEGER NOT NULL,
                        requested_by TEXT NOT NULL,
                        status TEXT NOT NULL,
                        created_at_epoch REAL NOT NULL,
                        updated_at_epoch REAL NOT NULL,
                        attempt INTEGER NOT NULL DEFAULT 0,
                        lease_id TEXT,
                        lease_generation INTEGER NOT NULL DEFAULT 0,
                        lease_owner TEXT,
                        lease_expires_at_epoch REAL,
                        last_step_index INTEGER NOT NULL DEFAULT 0,
                        classification TEXT,
                        reason TEXT,
                        summary_json TEXT
                    );
                    """
                )
                self._conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_tasks_status_seq ON tasks(status, seq);"
                )
                self._conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS task_checkpoints (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        task_id TEXT NOT NULL,
                        attempt INTEGER NOT NULL,
                        lease_id TEXT NOT NULL,
                        lease_generation INTEGER NOT NULL,
                        payload_json TEXT NOT NULL,
                        payload_sha256 TEXT NOT NULL,
                        created_at_epoch REAL NOT NULL,
                        FOREIGN KEY(task_id) REFERENCES tasks(task_id) ON DELETE CASCADE
                    );
                    """
                )
                self._conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_checkpoints_task ON task_checkpoints(task_id, id);"
                )
                self._conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS audit_events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        timestamp_epoch REAL NOT NULL,
                        event TEXT NOT NULL,
                        actor TEXT NOT NULL,
                        route TEXT NOT NULL,
                        status_code INTEGER NOT NULL,
                        outcome TEXT NOT NULL,
                        reason TEXT NOT NULL,
                        worker_id TEXT,
                        task_id TEXT,
                        workflow_id TEXT,
                        idempotency_key TEXT,
                        attempt INTEGER,
                        lease_id TEXT,
                        lease_generation INTEGER
                    );
                    """
                )
                self._conn.execute(
                    "INSERT OR REPLACE INTO schema_meta(key, value) VALUES (?, ?);",
                    ("schema_version", str(_SCHEMA_VERSION)),
                )
                self._conn.execute("COMMIT;")
            except Exception:
                self._conn.execute("ROLLBACK;")
                raise

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _begin(self) -> None:
        self._conn.execute("BEGIN IMMEDIATE;")

    def _commit(self) -> None:
        self._conn.execute("COMMIT;")

    def _rollback(self) -> None:
        try:
            self._conn.execute("ROLLBACK;")
        except sqlite3.Error:
            pass

    def _checkpoint_count(self, task_id: str) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS cnt FROM task_checkpoints WHERE task_id = ?;",
            (task_id,),
        ).fetchone()
        return int(row["cnt"]) if row else 0

    def _requeue_expired_locked(self, now: float) -> int:
        cursor = self._conn.execute(
            """
            UPDATE tasks
               SET status = 'queued',
                   lease_owner = NULL,
                   lease_expires_at_epoch = NULL,
                   updated_at_epoch = ?,
                   reason = 'lease_expired_requeued'
             WHERE status = 'leased'
               AND lease_expires_at_epoch IS NOT NULL
               AND lease_expires_at_epoch <= ?;
            """,
            (now, now),
        )
        return int(cursor.rowcount or 0)

    def recover_expired_leases(self) -> int:
        """Reenfileira leases expiradas após reinicialização mantendo attempt/generation monotônicos."""
        with self._lock:
            now = time.time()
            self._begin()
            try:
                count = self._requeue_expired_locked(now)
                self._commit()
                return count
            except Exception:
                self._rollback()
                raise

    def record_audit(self, event: dict[str, Any]) -> None:
        safe = redact_mapping(event)
        with self._lock:
            self._begin()
            try:
                self._conn.execute(
                    """
                    INSERT INTO audit_events (
                        timestamp_epoch, event, actor, route, status_code, outcome, reason,
                        worker_id, task_id, workflow_id, idempotency_key, attempt, lease_id, lease_generation
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        float(safe.get("timestamp_epoch", time.time())),
                        str(safe.get("event", "")),
                        str(safe.get("actor", "")),
                        str(safe.get("route", "")),
                        int(safe.get("status_code", 0)),
                        str(safe.get("outcome", "")),
                        str(safe.get("reason", "")),
                        safe.get("worker_id"),
                        safe.get("task_id"),
                        safe.get("workflow_id"),
                        safe.get("idempotency_key"),
                        safe.get("attempt"),
                        safe.get("lease_id"),
                        safe.get("lease_generation"),
                    ),
                )
                self._conn.execute(
                    """
                    DELETE FROM audit_events
                     WHERE id NOT IN (
                         SELECT id FROM audit_events ORDER BY id DESC LIMIT ?
                     );
                    """,
                    (MAX_AUDIT_EVENTS,),
                )
                self._commit()
            except Exception:
                self._rollback()
                raise

    def get_audit_events(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT timestamp_epoch, event, actor, route, status_code, outcome, reason,
                       worker_id, task_id, workflow_id, idempotency_key, attempt, lease_id, lease_generation
                  FROM audit_events
                 ORDER BY id ASC;
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def get_checkpoints(self, task_id: str) -> list[dict[str, Any]]:
        """Retorna checkpoints persistidos com verificação de integridade SHA-256."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT attempt, lease_id, lease_generation, payload_json, payload_sha256, created_at_epoch
                  FROM task_checkpoints
                 WHERE task_id = ?
                 ORDER BY id ASC;
                """,
                (task_id,),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for row in rows:
                payload = json.loads(row["payload_json"])
                expected = str(row["payload_sha256"])
                actual = _canonical_sha256(payload)
                if actual != expected:
                    raise RuntimeError(f"Checkpoint corrompido para task_id={task_id} (SHA-256 divergente).")
                out.append(
                    {
                        "attempt": int(row["attempt"]),
                        "lease_id": row["lease_id"],
                        "lease_generation": int(row["lease_generation"]),
                        "payload": payload,
                        "payload_sha256": expected,
                        "created_at_epoch": float(row["created_at_epoch"]),
                    }
                )
            return out

    def submit_task(self, validated: dict[str, Any]) -> tuple[TaskRecord, bool]:
        idem = validated["idempotency_key"]
        candidate_fp = (
            validated["workflow_id"],
            validated["task_kind"],
            validated["instruction"],
            tuple(validated["allowed_domains"]),
            int(validated["max_steps"]),
            int(validated["max_duration_seconds"]),
            validated["requested_by"],
        )
        with self._lock:
            self._begin()
            try:
                existing_row = self._conn.execute(
                    "SELECT * FROM tasks WHERE idempotency_key = ?;",
                    (idem,),
                ).fetchone()
                if existing_row is not None:
                    cnt = self._checkpoint_count(existing_row["task_id"])
                    existing = _row_to_task_record(existing_row, cnt)
                    if existing.submission_fingerprint() != candidate_fp:
                        raise LeaseConflictError(
                            "Conflito de idempotency_key com payload divergente."
                        )
                    self._commit()
                    return existing, True

                now = time.time()
                task_id = f"task-{uuid.uuid4().hex[:12]}"
                self._conn.execute(
                    """
                    INSERT INTO tasks (
                        task_id, workflow_id, idempotency_key, task_kind, instruction,
                        allowed_domains_json, max_steps, max_duration_seconds, requested_by,
                        status, created_at_epoch, updated_at_epoch, attempt, lease_generation,
                        last_step_index
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, 0, 0, 0);
                    """,
                    (
                        task_id,
                        validated["workflow_id"],
                        idem,
                        validated["task_kind"],
                        validated["instruction"],
                        json.dumps(list(validated["allowed_domains"]), ensure_ascii=True),
                        int(validated["max_steps"]),
                        int(validated["max_duration_seconds"]),
                        validated["requested_by"],
                        now,
                        now,
                    ),
                )
                row = self._conn.execute(
                    "SELECT * FROM tasks WHERE task_id = ?;",
                    (task_id,),
                ).fetchone()
                self._commit()
                return _row_to_task_record(row, 0), False
            except Exception:
                self._rollback()
                raise

    def get_task(self, task_id: str) -> TaskRecord:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM tasks WHERE task_id = ?;",
                (task_id,),
            ).fetchone()
            if row is None:
                raise TaskNotFoundError(task_id)
            return _row_to_task_record(row, self._checkpoint_count(task_id))

    def list_tasks(self, *, limit: int = 50) -> list[TaskRecord]:
        safe_limit = max(1, min(int(limit), 200))
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM tasks ORDER BY seq DESC LIMIT ?;",
                (safe_limit,),
            ).fetchall()
            return [_row_to_task_record(r, self._checkpoint_count(r["task_id"])) for r in rows]

    def claim_task(
        self,
        *,
        worker_id: str,
        task_id: str | None = None,
        workflow_id: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            now = time.time()
            self._begin()
            try:
                self._requeue_expired_locked(now)
                clauses = ["status = 'queued'"]
                params: list[Any] = []
                if task_id is not None:
                    clauses.append("task_id = ?")
                    params.append(task_id)
                if workflow_id is not None:
                    clauses.append("workflow_id = ?")
                    params.append(workflow_id)
                where_sql = " AND ".join(clauses)
                row = self._conn.execute(
                    f"SELECT * FROM tasks WHERE {where_sql} ORDER BY seq ASC LIMIT 1;",
                    tuple(params),
                ).fetchone()
                if row is None:
                    self._commit()
                    return None

                new_attempt = int(row["attempt"]) + 1
                new_gen = int(row["lease_generation"]) + 1
                new_lease_id = f"lease-{uuid.uuid4().hex[:12]}"
                expires_at = now + self._lease_ttl_seconds
                self._conn.execute(
                    """
                    UPDATE tasks
                       SET status = 'leased',
                           attempt = ?,
                           lease_generation = ?,
                           lease_id = ?,
                           lease_owner = ?,
                           lease_expires_at_epoch = ?,
                           updated_at_epoch = ?,
                           reason = NULL
                     WHERE task_id = ? AND status = 'queued';
                    """,
                    (new_attempt, new_gen, new_lease_id, worker_id, expires_at, now, row["task_id"]),
                )
                updated = self._conn.execute(
                    "SELECT * FROM tasks WHERE task_id = ?;",
                    (row["task_id"],),
                ).fetchone()
                cnt = self._checkpoint_count(row["task_id"])
                self._commit()
                return _row_to_task_record(updated, cnt).to_public_dict()
            except Exception:
                self._rollback()
                raise

    def _require_active_lease_locked(
        self,
        worker_id: str,
        identity: LeaseIdentity,
        now: float,
    ) -> sqlite3.Row:
        row = self._conn.execute(
            "SELECT * FROM tasks WHERE task_id = ?;",
            (identity.task_id,),
        ).fetchone()
        if row is None:
            raise LeaseConflictError("Tarefa não encontrada para esta lease.")
        if row["status"] != "leased":
            raise LeaseConflictError(f"Lease não está ativa (status atual: {row['status']}).")
        expires_at = row["lease_expires_at_epoch"]
        if expires_at is not None and now >= float(expires_at):
            self._conn.execute(
                """
                UPDATE tasks
                   SET status = 'queued',
                       lease_owner = NULL,
                       lease_expires_at_epoch = NULL,
                       updated_at_epoch = ?,
                       reason = 'lease_expired_requeued'
                 WHERE task_id = ?;
                """,
                (now, identity.task_id),
            )
            self._commit()
            raise LeaseConflictError("Lease expirada.")
        if row["lease_owner"] != worker_id:
            raise LeaseConflictError("worker_id não corresponde ao titular da lease.")
        if (
            row["workflow_id"] != identity.workflow_id
            or row["idempotency_key"] != identity.idempotency_key
            or int(row["attempt"]) != identity.attempt
            or row["lease_id"] != identity.lease_id
            or int(row["lease_generation"]) != identity.lease_generation
        ):
            raise LeaseConflictError("Identidade da lease obsoleta ou divergente.")
        return row

    def heartbeat(self, worker_id: str, identity: LeaseIdentity, step_index: int) -> dict[str, Any]:
        with self._lock:
            now = time.time()
            self._begin()
            committed_on_expiry = False
            try:
                try:
                    row = self._require_active_lease_locked(worker_id, identity, now)
                except LeaseConflictError as exc:
                    if str(exc) == "Lease expirada.":
                        committed_on_expiry = True
                    raise
                new_step = max(int(row["last_step_index"]), int(step_index))
                expires_at = now + self._lease_ttl_seconds
                self._conn.execute(
                    """
                    UPDATE tasks
                       SET last_step_index = ?,
                           lease_expires_at_epoch = ?,
                           updated_at_epoch = ?
                     WHERE task_id = ?;
                    """,
                    (new_step, expires_at, now, identity.task_id),
                )
                self._commit()
                return {
                    "accepted": True,
                    "task_id": identity.task_id,
                    "lease_id": identity.lease_id,
                    "lease_generation": identity.lease_generation,
                    "lease_expires_at_epoch": expires_at,
                }
            except Exception:
                if not committed_on_expiry:
                    self._rollback()
                raise

    def checkpoint(
        self,
        worker_id: str,
        identity: LeaseIdentity,
        checkpoint_payload: dict[str, Any],
    ) -> dict[str, Any]:
        safe_ckpt = redact_mapping(checkpoint_payload)
        payload_json = json.dumps(safe_ckpt, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
        payload_sha256 = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
        with self._lock:
            now = time.time()
            self._begin()
            committed_on_expiry = False
            try:
                try:
                    self._require_active_lease_locked(worker_id, identity, now)
                except LeaseConflictError as exc:
                    if str(exc) == "Lease expirada.":
                        committed_on_expiry = True
                    raise
                self._conn.execute(
                    """
                    INSERT INTO task_checkpoints (
                        task_id, attempt, lease_id, lease_generation,
                        payload_json, payload_sha256, created_at_epoch
                    ) VALUES (?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        identity.task_id,
                        identity.attempt,
                        identity.lease_id,
                        identity.lease_generation,
                        payload_json,
                        payload_sha256,
                        now,
                    ),
                )
                self._conn.execute(
                    """
                    DELETE FROM task_checkpoints
                     WHERE task_id = ?
                       AND id NOT IN (
                           SELECT id FROM task_checkpoints
                            WHERE task_id = ?
                            ORDER BY id DESC
                            LIMIT ?
                       );
                    """,
                    (identity.task_id, identity.task_id, _MAX_CHECKPOINTS_PER_TASK),
                )
                self._conn.execute(
                    "UPDATE tasks SET updated_at_epoch = ? WHERE task_id = ?;",
                    (now, identity.task_id),
                )
                cnt = self._checkpoint_count(identity.task_id)
                self._commit()
                return {
                    "accepted": True,
                    "task_id": identity.task_id,
                    "checkpoint_count": cnt,
                    "payload_sha256": payload_sha256,
                }
            except Exception:
                if not committed_on_expiry:
                    self._rollback()
                raise

    def complete(self, worker_id: str, identity: LeaseIdentity, summary: dict[str, Any]) -> dict[str, Any]:
        safe_summary = redact_mapping(summary)
        reason = redact_text(str(safe_summary.get("reason", "completed")))[:300]
        with self._lock:
            now = time.time()
            self._begin()
            committed_on_expiry = False
            try:
                try:
                    self._require_active_lease_locked(worker_id, identity, now)
                except LeaseConflictError as exc:
                    if str(exc) == "Lease expirada.":
                        committed_on_expiry = True
                    raise
                self._conn.execute(
                    """
                    UPDATE tasks
                       SET status = 'completed',
                           classification = 'ok',
                           summary_json = ?,
                           reason = ?,
                           lease_expires_at_epoch = NULL,
                           updated_at_epoch = ?
                     WHERE task_id = ?;
                    """,
                    (json.dumps(safe_summary, ensure_ascii=True), reason, now, identity.task_id),
                )
                self._commit()
                return {
                    "accepted": True,
                    "task_id": identity.task_id,
                    "status": "completed",
                }
            except Exception:
                if not committed_on_expiry:
                    self._rollback()
                raise

    def fail(
        self,
        worker_id: str,
        identity: LeaseIdentity,
        *,
        reason: str,
        classification: str,
    ) -> dict[str, Any]:
        safe_cls = redact_text(classification)[:64]
        safe_reason = redact_text(reason)[:300]
        new_status = (
            "blocked"
            if safe_cls in {"blocked_authorization", "needs_reconciliation", "domain_not_allowed"}
            else "failed"
        )
        with self._lock:
            now = time.time()
            self._begin()
            committed_on_expiry = False
            try:
                try:
                    self._require_active_lease_locked(worker_id, identity, now)
                except LeaseConflictError as exc:
                    if str(exc) == "Lease expirada.":
                        committed_on_expiry = True
                    raise
                self._conn.execute(
                    """
                    UPDATE tasks
                       SET status = ?,
                           classification = ?,
                           reason = ?,
                           lease_expires_at_epoch = NULL,
                           updated_at_epoch = ?
                     WHERE task_id = ?;
                    """,
                    (new_status, safe_cls, safe_reason, now, identity.task_id),
                )
                self._commit()
                return {
                    "accepted": True,
                    "task_id": identity.task_id,
                    "status": new_status,
                    "classification": safe_cls,
                }
            except Exception:
                if not committed_on_expiry:
                    self._rollback()
                raise

    def release(
        self,
        worker_id: str,
        identity: LeaseIdentity,
        *,
        reason: str,
        classification: str,
    ) -> dict[str, Any]:
        safe_cls = redact_text(classification)[:64]
        safe_reason = redact_text(reason)[:300]
        with self._lock:
            now = time.time()
            self._begin()
            committed_on_expiry = False
            try:
                try:
                    self._require_active_lease_locked(worker_id, identity, now)
                except LeaseConflictError as exc:
                    if str(exc) == "Lease expirada.":
                        committed_on_expiry = True
                    raise
                self._conn.execute(
                    """
                    UPDATE tasks
                       SET status = 'released',
                           classification = ?,
                           reason = ?,
                           lease_expires_at_epoch = NULL,
                           updated_at_epoch = ?
                     WHERE task_id = ?;
                    """,
                    (safe_cls, safe_reason, now, identity.task_id),
                )
                self._commit()
                return {
                    "accepted": True,
                    "task_id": identity.task_id,
                    "status": "released",
                }
            except Exception:
                if not committed_on_expiry:
                    self._rollback()
                raise
