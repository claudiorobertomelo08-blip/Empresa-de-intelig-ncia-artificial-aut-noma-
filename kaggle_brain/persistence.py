"""Persistencia, backup SHA-256, restauracao e ledger anti-duplicacao do Kaggle Brain.

Reaproveita diretamente kaggle_worker.session_backup (create/verify/restore com
merge monotonico) e brain.memory.EpisodicMarkdownStore (sem duplicacao de codigo).
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
_KW_SRC = _REPO_ROOT / "kaggle_worker" / "src"
if str(_KW_SRC) not in sys.path:
    sys.path.insert(0, str(_KW_SRC))

from brain.opencode_bridge import redact_text  # noqa: E402
from kaggle_worker.session_backup import (  # noqa: E402
    create_verified_session_backup,
    restore_session_backup,
    verify_session_backup,
)

STATE_SUBDIRS = {
    "checkpoints": "checkpoints",
    "artifacts": "artifacts",
    "episodic_memory": "memory",
    "logs": "logs",
    "session_state": "session_state",
}

ALLOWED_MISSION_MODES = frozenset(
    {
        "conversation",
        "planning",
        "execution_proposal",
        "reasoning",
        "memory_test",
        "permission_probe",
        "healthcheck",
    }
)


def ensure_state_dirs(state_root: str | Path) -> dict[str, Path]:
    root = Path(state_root).resolve()
    paths: dict[str, Path] = {"root": root}
    for key, subdir in STATE_SUBDIRS.items():
        p = root / subdir
        p.mkdir(parents=True, exist_ok=True)
        paths[key] = p
    missions_dir = root / "session_state" / "missions"
    missions_dir.mkdir(parents=True, exist_ok=True)
    paths["missions"] = missions_dir
    return paths


def save_environment_manifest(state_root: str | Path, snapshot: dict[str, Any]) -> Path:
    dirs = ensure_state_dirs(state_root)
    target = dirs["session_state"] / "environment_manifest.json"
    sanitized = json.loads(redact_text(json.dumps(snapshot, ensure_ascii=False)))
    target.write_text(json.dumps(sanitized, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def checkpoint_and_backup(
    *,
    session_id: str,
    state_root: str | Path,
    backup_dir: str | Path,
    notes: str = "REV24 Kaggle Brain backup",
) -> dict[str, Any]:
    """Gera backup .tar.gz + manifesto SHA-256 usando o motor oficial session_backup."""
    ensure_state_dirs(state_root)
    return create_verified_session_backup(
        session_id=session_id,
        source_root=state_root,
        backup_dir=backup_dir,
        category_subdirs=STATE_SUBDIRS,
        notes=notes,
    )


def find_latest_backup_archive(search_dirs: list[str | Path]) -> tuple[Path, Path] | None:
    """Localiza o backup .tar.gz mais recente com manifesto SHA-256 em /kaggle/working ou /kaggle/input."""
    candidates: list[tuple[float, Path, Path]] = []
    for raw_dir in search_dirs:
        base = Path(raw_dir)
        if not base.exists():
            continue
        for archive in base.rglob("*.tar.gz"):
            manifest = Path(str(archive) + ".manifest.json")
            if not manifest.is_file():
                alt = archive.with_suffix("").with_suffix(".manifest.json")
                manifest = alt if alt.is_file() else manifest
            if manifest.is_file():
                candidates.append((archive.stat().st_mtime, archive, manifest))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    _, arch, man = candidates[0]
    return arch, man


def restore_latest_backup(
    *,
    search_dirs: list[str | Path],
    target_state_root: str | Path,
) -> dict[str, Any]:
    """Verifica SHA-256 e restaura o backup mais recente com merge monotonico (fail-closed)."""
    found = find_latest_backup_archive(search_dirs)
    if not found:
        return {"restored": False, "reason": "no_backup_found"}
    archive_path, manifest_path = found
    verify_session_backup(archive_path, manifest_path)
    restored = restore_session_backup(
        archive_path,
        target_state_root,
        manifest_path,
        category_subdirs=STATE_SUBDIRS,
    )
    return {
        "restored": True,
        "archive_path": str(archive_path),
        "manifest_path": str(manifest_path),
        "details": restored,
    }


class MissionLedger:
    """Ponte segura e idempotente de missoes Gemini <-> Cerebro (sem shell/codigo arbitrario)."""

    def __init__(self, state_root: str | Path) -> None:
        dirs = ensure_state_dirs(state_root)
        self._ledger_path = dirs["missions"] / "mission_ledger.jsonl"

    def _load_entries(self) -> list[dict[str, Any]]:
        if not self._ledger_path.is_file():
            return []
        entries: list[dict[str, Any]] = []
        for line in self._ledger_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return entries

    def _index_by_id(self) -> dict[str, dict[str, Any]]:
        index: dict[str, dict[str, Any]] = {}
        for item in self._load_entries():
            mid = item.get("mission_id")
            if isinstance(mid, str):
                index[mid] = item
        return index

    @staticmethod
    def compute_payload_sha256(mode: str, prompt: str) -> str:
        raw = json.dumps({"mode": mode, "prompt": prompt}, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def record_mission_result(
        self,
        *,
        mission_id: str,
        mode: str,
        prompt: str,
        response: dict[str, Any],
    ) -> dict[str, Any]:
        """Registra resultado sanitizado com prevencao estrita de reexecucao duplicada."""
        clean_id = "".join(ch for ch in (mission_id or "") if ch.isalnum() or ch in "-_.")
        if not clean_id:
            raise ValueError("mission_id invalido.")
        if mode not in ALLOWED_MISSION_MODES:
            raise ValueError(f"Modo de missao nao permitido: {mode!r}")

        payload_sha = self.compute_payload_sha256(mode, prompt)
        existing = self._index_by_id().get(clean_id)
        if existing is not None:
            if existing.get("payload_sha256") != payload_sha:
                raise ValueError(f"Conflito de idempotencia para mission_id={clean_id!r}: payload divergente.")
            return {"deduplicated": True, "entry": existing}

        sanitized_reply = redact_text(str(response.get("reply") or ""))[:4000]
        entry: dict[str, Any] = {
            "mission_id": clean_id,
            "mode": mode,
            "payload_sha256": payload_sha,
            "prompt_excerpt": redact_text(prompt)[:400],
            "reply_excerpt": sanitized_reply,
            "session_id": response.get("session_id"),
            "provider_reported": response.get("provider_reported") or response.get("provider"),
            "model_reported": response.get("model_reported") or response.get("model"),
            "latency_ms": response.get("latency_ms"),
            "tool_calls_detected": bool(response.get("tool_calls_detected")),
            "recorded_at_unix": round(time.time(), 3),
        }
        self._ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with self._ledger_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return {"deduplicated": False, "entry": entry}

    def has_mission(self, mission_id: str) -> bool:
        return mission_id in self._index_by_id()

    def get_mission(self, mission_id: str) -> dict[str, Any] | None:
        return self._index_by_id().get(mission_id)

    def list_missions(self) -> list[dict[str, Any]]:
        return list(self._index_by_id().values())


def prepare_private_dataset_bundle(
    *,
    archive_path: str | Path,
    manifest_path: str | Path,
    staging_dir: str | Path,
    kaggle_owner: str = "claudiorobertomelo",
    dataset_slug: str = "eda-brain-private-state",
    title: str = "EDA Brain Private State Backup",
) -> dict[str, Any]:
    """Prepara bundle privado (isPrivate=true) verificando SHA-256 e ausencia de segredos."""
    arch = Path(archive_path).resolve()
    man = Path(manifest_path).resolve()
    verification = verify_session_backup(arch, man)

    clean_owner = "".join(ch for ch in (kaggle_owner or "") if ch.isalnum() or ch in "-_")
    clean_slug = "".join(ch for ch in (dataset_slug or "") if ch.isalnum() or ch in "-_")
    if not clean_owner or not clean_slug:
        raise ValueError("kaggle_owner ou dataset_slug invalido para Dataset privado.")

    stage = Path(staging_dir).resolve()
    if stage.exists():
        for existing in list(stage.iterdir()):
            if existing.is_file() or existing.is_symlink():
                existing.unlink()
    stage.mkdir(parents=True, exist_ok=True)

    dst_arch = stage / arch.name
    dst_man = stage / man.name
    shutil.copy2(arch, dst_arch)
    shutil.copy2(man, dst_man)

    metadata = {
        "title": title[:80],
        "id": f"{clean_owner}/{clean_slug}",
        "licenses": [{"name": "other"}],
        "isPrivate": True,
    }
    meta_path = stage / "dataset-metadata.json"
    meta_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "dataset_id": metadata["id"],
        "is_private": True,
        "staging_dir": str(stage),
        "archive_path": str(dst_arch),
        "manifest_path": str(dst_man),
        "metadata_path": str(meta_path),
        "archive_sha256": verification["archive_sha256"],
        "file_count": verification["file_count"],
        "secrets_included": False,
    }


def sync_backup_to_private_dataset(
    *,
    bundle: dict[str, Any],
    version_message: str = "Automated verified backup (SHA-256)",
    create_if_missing: bool = True,
) -> dict[str, Any]:
    """Publica/versiona bundle em Dataset privado do Kaggle se CLI e credenciais estiverem presentes."""
    if bundle.get("is_private") is not True:
        return {"synced": False, "reason": "refused_non_private_dataset"}
    kaggle_cli = shutil.which("kaggle")
    if not kaggle_cli:
        return {
            "synced": False,
            "reason": "kaggle_cli_missing",
            "manual_action": (
                "No Kaggle, salve o Output do notebook (Save Version) ou crie um Dataset PRIVADO "
                "a partir da pasta eda_brain_backups e anexe em Input na proxima sessao."
            ),
        }
    stage = str(bundle["staging_dir"])
    dataset_id = str(bundle["dataset_id"])
    clean_msg = redact_text(version_message)[:160]

    # Tenta versionar primeiro (Dataset ja existente) sem shell=True.
    ver_proc = subprocess.run(
        [kaggle_cli, "datasets", "version", "-p", stage, "-m", clean_msg, "--dir-mode", "zip"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if ver_proc.returncode == 0:
        return {
            "synced": True,
            "action": "versioned",
            "dataset_id": dataset_id,
            "is_private": True,
            "detail": redact_text(ver_proc.stdout.strip())[:240],
        }
    if not create_if_missing:
        return {
            "synced": False,
            "reason": "dataset_version_failed",
            "detail": redact_text((ver_proc.stderr or ver_proc.stdout).strip())[:240],
        }
    create_proc = subprocess.run(
        [kaggle_cli, "datasets", "create", "-p", stage, "--dir-mode", "zip"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if create_proc.returncode == 0:
        return {
            "synced": True,
            "action": "created_private",
            "dataset_id": dataset_id,
            "is_private": True,
            "detail": redact_text(create_proc.stdout.strip())[:240],
        }
    return {
        "synced": False,
        "reason": "dataset_sync_failed",
        "detail": redact_text((create_proc.stderr or create_proc.stdout).strip())[:240],
    }
