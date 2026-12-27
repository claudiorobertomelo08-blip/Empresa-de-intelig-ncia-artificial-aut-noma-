"""Checkpoint atômico local, manifesto de evidências SHA-256 e retomada em nova sessão.

Nota arquitetural:
- DBOS/Postgres (via gateway HTTPS) continuam sendo a fonte de verdade durável.
- Os arquivos locais em disco do Kaggle servem apenas como buffer resiliente para
  recuperação e envio controlado de evidências.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .safety import redact_mapping, redact_url


class CheckpointError(RuntimeError):
    """Erro de integridade, cota ou leitura de checkpoint."""


@dataclass(frozen=True)
class ArtifactBudget:
    """Limites de screenshots, artefatos e logs por tarefa."""

    max_screenshots: int = 60
    max_screenshot_bytes: int = 2 * 1024 * 1024
    max_total_artifacts_mb: int = 120
    max_log_lines: int = 5000
    max_log_bytes: int = 5 * 1024 * 1024


@dataclass
class ArtifactRecord:
    """Metadado verificável de um artefato gerado (sem conteúdo secreto)."""

    kind: str
    relative_path: str
    size_bytes: int
    sha256: str
    created_at_epoch: float


@dataclass
class TaskCheckpoint:
    """Estado mínimo para encerramento seguro e retomada em nova sessão Kaggle."""

    schema_version: str
    task_id: str
    lease_id: str
    step_index: int
    max_steps: int
    status: str
    current_url: str
    last_action: str | None
    classification: str | None
    reason: str | None
    started_at_epoch: float
    updated_at_epoch: float
    elapsed_seconds: float
    screenshots_count: int = 0
    total_artifact_bytes: int = 0
    artifacts: list[ArtifactRecord] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["current_url"] = redact_url(self.current_url)
        payload["metadata"] = redact_mapping(self.metadata)
        return payload


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


class CheckpointStore:
    """Persistência atômica (temp + fsync + os.replace) com validação de integridade."""

    def __init__(
        self,
        checkpoint_dir: str | Path,
        artifacts_dir: str | Path,
        *,
        budget: ArtifactBudget | None = None,
        retention_count: int = 5,
    ) -> None:
        self.checkpoint_dir = Path(checkpoint_dir)
        self.artifacts_dir = Path(artifacts_dir)
        self.budget = budget or ArtifactBudget()
        self.retention_count = max(1, int(retention_count))

    def _task_dir(self, task_id: str) -> Path:
        safe_id = "".join(ch for ch in task_id if ch.isalnum() or ch in "-_")
        if not safe_id:
            raise CheckpointError("task_id inválido para armazenamento de checkpoint.")
        return self.checkpoint_dir / safe_id

    def save(self, checkpoint: TaskCheckpoint) -> Path:
        """Grava checkpoint de forma atômica e retorna o caminho do arquivo gravado."""
        task_dir = self._task_dir(checkpoint.task_id)
        task_dir.mkdir(parents=True, exist_ok=True)

        payload = checkpoint.to_dict()
        serialized = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
        raw_bytes = serialized.encode("utf-8")
        digest = hashlib.sha256(raw_bytes).hexdigest()

        wrapper = {
            "payload_sha256": digest,
            "checkpoint": payload,
        }
        wrapper_bytes = json.dumps(wrapper, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")

        step_file = task_dir / f"step_{checkpoint.step_index:04d}.json"
        latest_file = task_dir / "latest.json"

        self._atomic_write(step_file, wrapper_bytes)
        self._atomic_write(latest_file, wrapper_bytes)
        self._prune_old_steps(task_dir)
        return latest_file

    def load_latest(self, task_id: str) -> TaskCheckpoint:
        """Carrega e verifica o hash SHA-256 do checkpoint mais recente."""
        latest_file = self._task_dir(task_id) / "latest.json"
        if not latest_file.exists():
            raise FileNotFoundError(f"Nenhum checkpoint encontrado para task_id={task_id!r}.")

        wrapper = json.loads(latest_file.read_text(encoding="utf-8"))
        expected_hash = str(wrapper.get("payload_sha256", ""))
        payload = wrapper.get("checkpoint")
        if not isinstance(payload, dict) or not expected_hash:
            raise CheckpointError("Formato de checkpoint inválido.")

        recomputed = hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
        ).hexdigest()
        if recomputed != expected_hash:
            raise CheckpointError("Falha de integridade: SHA-256 do checkpoint não confere.")

        artifacts = [ArtifactRecord(**a) for a in payload.get("artifacts", [])]
        return TaskCheckpoint(
            schema_version=str(payload["schema_version"]),
            task_id=str(payload["task_id"]),
            lease_id=str(payload["lease_id"]),
            step_index=int(payload["step_index"]),
            max_steps=int(payload["max_steps"]),
            status=str(payload["status"]),
            current_url=str(payload.get("current_url", "")),
            last_action=payload.get("last_action"),
            classification=payload.get("classification"),
            reason=payload.get("reason"),
            started_at_epoch=float(payload["started_at_epoch"]),
            updated_at_epoch=float(payload["updated_at_epoch"]),
            elapsed_seconds=float(payload["elapsed_seconds"]),
            screenshots_count=int(payload.get("screenshots_count", 0)),
            total_artifact_bytes=int(payload.get("total_artifact_bytes", 0)),
            artifacts=artifacts,
            metadata=dict(payload.get("metadata", {})),
        )

    def register_artifact(self, checkpoint: TaskCheckpoint, file_path: Path, kind: str) -> ArtifactRecord:
        """Registra um artefato verificando limites de tamanho e quantidade."""
        if not file_path.exists():
            raise CheckpointError(f"Artefato inexistente: {file_path}")

        size_bytes = int(file_path.stat().st_size)
        if kind == "screenshot":
            if checkpoint.screenshots_count + 1 > self.budget.max_screenshots:
                raise CheckpointError("Limite máximo de screenshots atingido.")
            if size_bytes > self.budget.max_screenshot_bytes:
                raise CheckpointError("Screenshot excede o limite de bytes configurado.")
            checkpoint.screenshots_count += 1

        max_total_bytes = self.budget.max_total_artifacts_mb * 1024 * 1024
        if checkpoint.total_artifact_bytes + size_bytes > max_total_bytes:
            raise CheckpointError("Limite total de artefatos da tarefa atingido.")

        try:
            rel = str(file_path.resolve().relative_to(self.artifacts_dir.resolve()))
        except ValueError:
            rel = file_path.name

        record = ArtifactRecord(
            kind=kind,
            relative_path=rel,
            size_bytes=size_bytes,
            sha256=sha256_file(file_path),
            created_at_epoch=time.time(),
        )
        checkpoint.total_artifact_bytes += size_bytes
        checkpoint.artifacts.append(record)
        return record

    def _atomic_write(self, destination: Path, content: bytes) -> None:
        tmp = destination.with_suffix(destination.suffix + ".tmp")
        with tmp.open("wb") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, destination)

    def _prune_old_steps(self, task_dir: Path) -> None:
        step_files = sorted(task_dir.glob("step_*.json"))
        excess = len(step_files) - self.retention_count
        if excess > 0:
            for old in step_files[:excess]:
                old.unlink(missing_ok=True)
