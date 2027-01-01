"""Checkpoints incrementais e estado retomavel de missoes (REV28).

Salva progresso continuamente em docs/entregas/mission_state/ (sem segredos,
com redacao automatica e hash SHA-256 por checkpoint) para que outra sessao da
desenvolvedora retome exatamente do ponto onde a anterior parou.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from brain.opencode_bridge import redact_text  # noqa: E402

DEFAULT_STATE_DIR = _REPO_ROOT / "docs" / "entregas" / "mission_state"


def _sanitize_obj(value: Any) -> Any:
    return json.loads(redact_text(json.dumps(value, ensure_ascii=False)))


def _canonical_sha256(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def record_checkpoint(
    *,
    checkpoint_id: str,
    mission_id: str,
    stage: str,
    summary: str,
    completed: list[str],
    pending: list[str],
    changed_files: list[str] | None = None,
    tests_run: list[str] | None = None,
    passed: list[str] | None = None,
    failed: list[str] | None = None,
    evidence: list[str] | None = None,
    resume_command: str = "",
    status: str = "in_progress",
    state_dir: str | Path = DEFAULT_STATE_DIR,
) -> dict[str, Any]:
    """Grava checkpoint imutavel + atualiza current_state.json com hash SHA-256."""
    clean_id = "".join(ch for ch in (checkpoint_id or "") if ch.isalnum() or ch in "-_.")
    if not clean_id:
        raise ValueError("checkpoint_id invalido.")
    if status not in ("in_progress", "blocked_external", "completed", "failed"):
        raise ValueError(f"status invalido: {status!r}")

    base = Path(state_dir)
    ckpt_dir = base / "checkpoints"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    ckpt_path = ckpt_dir / f"{clean_id}.json"

    body: dict[str, Any] = _sanitize_obj(
        {
            "schema_version": 1,
            "checkpoint_id": clean_id,
            "mission_id": mission_id,
            "status": status,
            "stage": stage,
            "summary": summary,
            "completed": list(completed),
            "pending": list(pending),
            "changed_files": list(changed_files or []),
            "tests_run": list(tests_run or []),
            "passed": list(passed or []),
            "failed": list(failed or []),
            "evidence": list(evidence or []),
            "resume_command": resume_command,
            "recorded_at_unix": round(time.time(), 3),
            "secrets_included": False,
        }
    )
    digest = _canonical_sha256(body)
    record = {**body, "checkpoint_sha256": digest}
    ckpt_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    current_path = base / "current_state.json"
    existing_history: list[dict[str, str]] = []
    if current_path.is_file():
        try:
            old = json.loads(current_path.read_text(encoding="utf-8"))
            if isinstance(old.get("checkpoint_history"), list):
                existing_history = [h for h in old["checkpoint_history"] if isinstance(h, dict)]
        except (OSError, json.JSONDecodeError):
            existing_history = []
    if not any(h.get("checkpoint_id") == clean_id for h in existing_history):
        existing_history.append(
            {"checkpoint_id": clean_id, "stage": stage, "status": status, "sha256": digest}
        )

    current_state = {
        "schema_version": 1,
        "active_mission": mission_id,
        "target_notebook": "claudiorobertomelo/notebook47bff6217d",
        "latest_checkpoint_id": clean_id,
        "latest_checkpoint_path": str(ckpt_path.relative_to(_REPO_ROOT)) if ckpt_path.resolve().is_relative_to(_REPO_ROOT.resolve()) else str(ckpt_path),
        "latest_checkpoint_sha256": digest,
        "status": status,
        "completed": body["completed"],
        "pending": body["pending"],
        "failed": body["failed"],
        "resume_command": body["resume_command"],
        "checkpoint_history": existing_history,
        "updated_at_unix": body["recorded_at_unix"],
        "secrets_included": False,
    }
    current_path.write_text(json.dumps(current_state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return record


def verify_checkpoint_integrity(checkpoint_path: str | Path) -> bool:
    data = json.loads(Path(checkpoint_path).read_text(encoding="utf-8"))
    expected = data.get("checkpoint_sha256")
    if not isinstance(expected, str) or len(expected) != 64:
        return False
    body = {k: v for k, v in data.items() if k != "checkpoint_sha256"}
    return _canonical_sha256(body) == expected


def load_current_state(state_dir: str | Path = DEFAULT_STATE_DIR) -> dict[str, Any]:
    path = Path(state_dir) / "current_state.json"
    if not path.is_file():
        return {"exists": False}
    data = json.loads(path.read_text(encoding="utf-8"))
    data["exists"] = True
    return data


def render_resume_brief(state_dir: str | Path = DEFAULT_STATE_DIR) -> str:
    st = load_current_state(state_dir)
    if not st.get("exists"):
        return "Nenhum checkpoint de missao registrado ainda."
    lines = [
        f"Missao ativa: {st.get('active_mission')} ({st.get('status')})",
        f"Notebook alvo: {st.get('target_notebook')}",
        f"Ultimo checkpoint: {st.get('latest_checkpoint_id')} (sha256={str(st.get('latest_checkpoint_sha256'))[:12]}...)",
        f"Concluido: {len(st.get('completed') or [])} | Pendente: {len(st.get('pending') or [])} | Falhas: {len(st.get('failed') or [])}",
    ]
    if st.get("resume_command"):
        lines.append(f"Retomar com: {st['resume_command']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Checkpoints continuos e retomada de missao (REV28)")
    parser.add_argument("--brief", action="store_true", help="Exibe resumo curto para retomada.")
    parser.add_argument("--state-dir", default=str(DEFAULT_STATE_DIR))
    args = parser.parse_args(argv)
    if args.brief:
        print(render_resume_brief(args.state_dir))
    else:
        print(json.dumps(load_current_state(args.state_dir), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
