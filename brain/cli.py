"""CLI JSON do nucleo funcional OpenCode + Ollama + memoria provisoria.

Recebe payloads via stdin (nunca segredos ou mensagens em argv) e retorna JSON
sempre redigido. Zero exec/eval/shell/subprocess.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
_WORKER_SRC = _REPO_ROOT / "kaggle_worker" / "src"
if str(_WORKER_SRC) not in sys.path:
    sys.path.insert(0, str(_WORKER_SRC))

from brain.memory import EpisodicMarkdownStore, build_memory_overview, is_memory_enabled  # noqa: E402
from brain.opencode_bridge import (  # noqa: E402
    OpenCodeBrainClient,
    OpenCodeBrainError,
    build_brain_status,
    run_brain_diagnostics,
    save_sanitized_h3_evidence,
)
from kaggle_worker.safety import redact_text  # noqa: E402

_DEFAULT_EPISODES_DIR = _REPO_ROOT / ".runtime" / "memsearch_episodes"


def _episodes_dir() -> Path:
    raw = os.environ.get("EDA_EPISODES_DIR", "").strip()
    if raw:
        candidate = Path(raw).resolve()
        return candidate
    return _DEFAULT_EPISODES_DIR.resolve()


def _read_stdin_json() -> dict[str, Any]:
    raw = sys.stdin.read(65_536)
    if not raw.strip():
        return {}
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("Payload JSON deve ser um objeto.")
    return parsed


def _emit(payload: dict[str, Any], exit_code: int = 0) -> int:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))
    sys.stdout.write("\n")
    return exit_code


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    cmd = args[0] if args else "status"

    try:
        if cmd == "status":
            status = build_brain_status()
            status["memory"] = build_memory_overview(_episodes_dir())
            return _emit(status, 0)

        if cmd == "diagnose":
            body = _read_stdin_json()
            include_live_chat = bool(body.get("include_live_chat") is True)
            save_evidence = bool(body.get("save_evidence") is True)
            mem_overview = build_memory_overview(_episodes_dir())
            report = run_brain_diagnostics(include_live_chat=include_live_chat, memory_overview=mem_overview)
            report["memory"] = mem_overview
            if save_evidence:
                evidence_path = save_sanitized_h3_evidence(report)
                report["evidence_file"] = str(evidence_path)
            return _emit(report, 0)

        if cmd == "chat":
            body = _read_stdin_json()
            message = str(body.get("message", ""))
            mode = str(body.get("mode", "conversation")).strip() or "conversation"
            raw_sid = body.get("session_id")
            session_id = str(raw_sid).strip() if isinstance(raw_sid, str) and raw_sid.strip() else None
            client = OpenCodeBrainClient(timeout_seconds=30.0)
            result = client.send_message(message=message, mode=mode, session_id=session_id)
            return _emit(result, 0)

        if cmd == "memory-overview":
            return _emit(build_memory_overview(_episodes_dir()), 0)

        if cmd == "list-episodes":
            body = _read_stdin_json()
            raw_limit = body.get("limit", 30) if body else 30
            if isinstance(raw_limit, bool):
                raise ValueError("Campo limit deve ser inteiro.")
            limit = int(raw_limit)
            query = str(body.get("query", "")).strip() if body else ""
            raw_sid = body.get("session_id") if body else None
            session_id = str(raw_sid).strip() if isinstance(raw_sid, str) and raw_sid.strip() else None
            store = EpisodicMarkdownStore(_episodes_dir())
            episodes = (
                store.search_episodes(query, limit=limit, session_id=session_id)
                if query
                else store.list_episodes(limit=limit, session_id=session_id)
            )
            return _emit(
                {
                    "ok": True,
                    "storage_mode": "markdown_only_no_vector_index",
                    "session_id_filter": session_id,
                    "episodes": episodes,
                    "overview": build_memory_overview(_episodes_dir()),
                },
                0,
            )

        if cmd == "add-episode":
            if not is_memory_enabled():
                return _emit(
                    {
                        "ok": False,
                        "error_code": "memory_disabled",
                        "status_code": 403,
                        "message": "Gravacao de episodios desabilitada por EDA_MEMORY_DISABLED=1.",
                    },
                    1,
                )
            body = _read_stdin_json()
            title = str(body.get("title", ""))
            content = str(body.get("content", ""))
            mode = str(body.get("mode", "conversation"))
            raw_sid = body.get("session_id")
            session_id = str(raw_sid).strip() if isinstance(raw_sid, str) and raw_sid.strip() else None
            raw_tags = body.get("tags", [])
            tags = [str(t) for t in raw_tags] if isinstance(raw_tags, list) else []
            store = EpisodicMarkdownStore(_episodes_dir())
            saved = store.append_episode(
                title=title,
                content=content,
                tags=tags,
                mode=mode,
                session_id=session_id,
            )
            return _emit({"ok": True, "episode": saved}, 0)

        return _emit(
            {
                "ok": False,
                "error_code": "unknown_command",
                "message": f"Comando desconhecido: {redact_text(cmd)[:40]}",
            },
            2,
        )
    except OpenCodeBrainError as exc:
        return _emit(
            {
                "ok": False,
                "error_code": exc.error_code,
                "status_code": exc.status_code,
                "message": str(exc),
            },
            1,
        )
    except (ValueError, json.JSONDecodeError) as exc:
        return _emit(
            {
                "ok": False,
                "error_code": "invalid_input",
                "status_code": 400,
                "message": redact_text(str(exc)),
            },
            1,
        )
    except Exception as exc:  # noqa: BLE001
        return _emit(
            {
                "ok": False,
                "error_code": "brain_internal_error",
                "status_code": 500,
                "message": redact_text(str(exc)),
            },
            1,
        )


if __name__ == "__main__":
    raise SystemExit(main())
