"""CLI JSON do nucleo comercial (stdin payload, zero segredos em argv, zero shell)."""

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

from commerce.gates import GateBlockedError  # noqa: E402
from commerce.pipeline import SQLiteCommerceStore  # noqa: E402
from kaggle_worker.safety import redact_text  # noqa: E402

_DEFAULT_DB = _REPO_ROOT / ".runtime" / "commerce_state.sqlite3"


def _db_path() -> Path:
    raw = os.environ.get("EDA_COMMERCE_DB_PATH", "").strip()
    if raw:
        return Path(raw).resolve()
    return _DEFAULT_DB.resolve()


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
    cmd = args[0] if args else "overview"

    try:
        store = SQLiteCommerceStore(_db_path())

        if cmd == "overview":
            return _emit({"ok": True, **store.overview()}, 0)

        if cmd == "add-offer":
            b = _read_stdin_json()
            offer = store.add_offer(
                network=str(b.get("network", "manual_research")),
                title=str(b.get("title", "")),
                category=str(b.get("category", "geral")),
                price_brl=float(b.get("price_brl", 0)),
                commission_rate_pct=float(b.get("commission_rate_pct", 0)),
                cookie_days=int(b.get("cookie_days", 30)),
                refund_risk_pct=float(b.get("refund_risk_pct", 10)),
                demand_signal=float(b.get("demand_signal", 50)),
                source_url=str(b.get("source_url", "")),
                external_id=str(b.get("external_id", "")),
                notes=str(b.get("notes", "")),
                is_real_feed_data=False,
            )
            return _emit({"ok": True, "offer": offer}, 0)

        if cmd == "create-draft":
            b = _read_stdin_json()
            draft = store.create_draft(
                offer_id=str(b.get("offer_id", "")),
                channel=str(b.get("channel", "blog")),
                headline=str(b.get("headline", "")),
                body=str(b.get("body", "")),
                cta=str(b.get("cta", "")),
            )
            return _emit({"ok": True, "draft": draft}, 0)

        if cmd == "create-campaign":
            b = _read_stdin_json()
            campaign = store.create_campaign(
                offer_id=str(b.get("offer_id", "")),
                name=str(b.get("name", "")),
                channel=str(b.get("channel", "blog")),
                planned_budget_brl=float(b.get("planned_budget_brl", 0)),
            )
            return _emit({"ok": True, "campaign": campaign}, 0)

        if cmd == "record-event":
            b = _read_stdin_json()
            ev = store.record_tracking_event(
                idempotency_key=str(b.get("idempotency_key", "")),
                event_type=str(b.get("event_type", "")),
                network=str(b.get("network", "manual_research")),
                amount_brl=float(b.get("amount_brl", 0)),
                offer_id=str(b["offer_id"]) if b.get("offer_id") else None,
                recorded_source="console_manual_entry",
            )
            return _emit({"ok": True, "event": ev}, 0)

        if cmd == "attempt-gate":
            b = _read_stdin_json()
            gate_id = str(b.get("gate_id", ""))
            action = str(b.get("action", "external_action"))
            store.attempt_gate_action(gate_id=gate_id, action=action)
            return _emit({"ok": True, "allowed": True}, 0)

        return _emit(
            {"ok": False, "error_code": "unknown_command", "message": f"Comando desconhecido: {redact_text(cmd)[:40]}"},
            2,
        )
    except GateBlockedError as exc:
        return _emit(
            {
                "ok": False,
                "blocked": True,
                "gate_id": exc.gate_id,
                "error_code": exc.error_code,
                "status_code": exc.status_code,
                "message": redact_text(exc.reason),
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
                "error_code": "commerce_internal_error",
                "status_code": 500,
                "message": redact_text(str(exc)),
            },
            1,
        )


if __name__ == "__main__":
    raise SystemExit(main())
