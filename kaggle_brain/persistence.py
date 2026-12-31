"""Persistencia, backup SHA-256, restauracao e ledger anti-duplicacao do Kaggle Brain.

Reaproveita diretamente kaggle_worker.session_backup (create/verify/restore com
merge monotonico) e brain.memory.EpisodicMarkdownStore (sem duplicacao de codigo).
"""
from __future__ import annotations

import hashlib
import json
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

    def list_missions(self) -> list[dict[str, Any]]:
        return list(self._index_by_id().values())
