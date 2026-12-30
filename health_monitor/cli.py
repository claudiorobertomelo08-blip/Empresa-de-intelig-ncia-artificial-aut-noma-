"""CLI JSON sob demanda do GX IA Health Monitor (zero exec/eval/shell/rede/persistencia)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
_WORKER_SRC = _REPO_ROOT / "kaggle_worker" / "src"
if str(_WORKER_SRC) not in sys.path:
    sys.path.insert(0, str(_WORKER_SRC))

from health_monitor import GXHealthMonitor, ProviderHealthSample  # noqa: E402
from kaggle_worker.safety import redact_text  # noqa: E402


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


def _parse_sample(raw: dict[str, Any]) -> ProviderHealthSample:
    def _opt_float(key: str) -> float | None:
        val = raw.get(key)
        if val is None or val == "":
            return None
        return float(val)

    return ProviderHealthSample(
        provider_id=str(raw.get("provider_id", "ollama/qwen3-1.7b-32k")).strip() or "unknown",
        component=str(raw.get("component", "brain_runtime")).strip() or "brain_runtime",
        available=bool(raw.get("available", True)),
        quota_used_ratio=_opt_float("quota_used_ratio"),
        latency_ms=_opt_float("latency_ms"),
        consecutive_errors=max(0, int(raw.get("consecutive_errors", 0) or 0)),
        error_rate=_opt_float("error_rate"),
        cost_usd=_opt_float("cost_usd"),
        quality_score=_opt_float("quality_score"),
        note=str(raw.get("note", ""))[:240],
    )


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    cmd = args[0] if args else "status"
    try:
        if cmd == "status":
            monitor = GXHealthMonitor()
            return _emit({"ok": True, **monitor.snapshot()}, 0)

        if cmd == "evaluate":
            body = _read_stdin_json()
            raw_samples = body.get("samples")
            if isinstance(raw_samples, list):
                samples = [_parse_sample(s) for s in raw_samples if isinstance(s, dict)]
            else:
                samples = [_parse_sample(body)]
            if not samples:
                raise ValueError("Nenhuma amostra de saude fornecida.")
            # Nota: esta CLI executa de forma stateless; a confirmacao final de exibicao no Painel
            # ocorre no servidor (`server.ts`), que registra o alerta no inbox em memoria da UI e
            # realiza read-back antes de marcar `delivered_to_panel`.
            monitor = GXHealthMonitor(panel_sink=None)
            res = monitor.evaluate_on_demand(samples)
            res["delivery_mode"] = "pending_server_panel_handoff"
            return _emit(res, 0)

        return _emit({"ok": False, "error_code": "unknown_command", "message": redact_text(cmd)[:40]}, 2)
    except (ValueError, json.JSONDecodeError) as exc:
        return _emit({"ok": False, "error_code": "invalid_input", "message": redact_text(str(exc))}, 1)
    except Exception as exc:  # noqa: BLE001
        return _emit({"ok": False, "error_code": "health_monitor_error", "message": redact_text(str(exc))}, 1)


if __name__ == "__main__":
    raise SystemExit(main())
