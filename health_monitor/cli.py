"""CLI JSON sob demanda do GX IA Health Monitor (zero exec/eval/shell/rede/persistencia).

Modos:
- `status` / `evaluate`: execucao avulsa stateless (compatibilidade com auditorias CLI).
- `serve`: worker JSON-lines persistente em memoria via stdin/stdout, sem threads
  de fundo, sem timers e sem sockets de rede. Mantem o estado unico do motor Python
  durante a vida da sessao do servidor `server.ts`.
"""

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

from health_monitor import GXHealthMonitor, ProviderHealthSample, SovereignPanelInbox  # noqa: E402
from kaggle_worker.safety import redact_text  # noqa: E402

_MAX_LINE_BYTES = 262_144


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
    sys.stdout.flush()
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
        observed_at_epoch=_opt_float("observed_at_epoch"),
    )


def _extract_samples(body: dict[str, Any]) -> list[ProviderHealthSample]:
    raw_samples = body.get("samples")
    if isinstance(raw_samples, list):
        samples = [_parse_sample(s) for s in raw_samples[:10] if isinstance(s, dict)]
    else:
        samples = [_parse_sample(body)]
    if not samples:
        raise ValueError("Nenhuma amostra de saude fornecida.")
    return samples


def _handle_serve_command(monitor: GXHealthMonitor, cmd: str, payload: dict[str, Any]) -> dict[str, Any]:
    if cmd == "overview":
        if payload.get("mark_delivered_to_ui"):
            monitor.mark_delivered_to_ui()
        return monitor.overview()

    if cmd == "evaluate":
        samples = _extract_samples(payload)
        simulate_failure = payload.get("simulate_delivery_failure") is True
        return monitor.evaluate_on_demand(samples, simulate_delivery_failure=simulate_failure)

    if cmd == "mark_delivered_to_ui":
        ids = monitor.mark_delivered_to_ui()
        return {"ok": True, "transitioned_ids": ids, **monitor.overview()}

    if cmd == "confirm_rendered":
        raw_items = payload.get("alerts")
        if not isinstance(raw_items, list):
            raise ValueError("Campo 'alerts' deve ser uma lista de {alert_id, receipt_id}.")
        surface = payload.get("surface")
        surface_str = str(surface) if isinstance(surface, str) else None
        return monitor.confirm_rendered_in_ui(raw_items[:200], surface=surface_str)

    if cmd == "acknowledge":
        alert_id = str(payload.get("alert_id") or "").strip()
        if not alert_id:
            raise ValueError("Campo 'alert_id' obrigatorio.")
        entry = monitor.acknowledge_alert(alert_id)
        if not entry:
            return {"ok": False, "error_code": "alert_not_found", "message": "Alerta nao encontrado no Painel."}
        return {"ok": True, "alert": entry, **monitor.overview()}

    return {"ok": False, "error_code": "unknown_command", "message": redact_text(cmd)[:40]}


def _run_serve_loop() -> int:
    inbox = SovereignPanelInbox(surface_name="painel_soberano_saude")
    monitor = GXHealthMonitor(panel_sink=inbox)

    while True:
        raw_line = sys.stdin.readline(_MAX_LINE_BYTES + 1)
        if not raw_line:
            return 0
        if len(raw_line) > _MAX_LINE_BYTES:
            _emit({"id": None, "ok": False, "error_code": "payload_too_large", "message": "Linha excede limite seguro."})
            # Descarta o restante da linha para manter sincronizacao do stream.
            while raw_line and not raw_line.endswith("\n"):
                raw_line = sys.stdin.readline(_MAX_LINE_BYTES + 1)
            continue

        stripped = raw_line.strip()
        if not stripped:
            continue

        req_id: Any = None
        try:
            req = json.loads(stripped)
            if not isinstance(req, dict):
                raise ValueError("Requisicao deve ser um objeto JSON.")
            req_id = req.get("id")
            cmd = str(req.get("cmd") or "").strip()
            payload = req.get("payload") if isinstance(req.get("payload"), dict) else {}
            data = _handle_serve_command(monitor, cmd, payload)
            _emit({"id": req_id, "ok": bool(data.get("ok", True)), "data": data})
        except (ValueError, json.JSONDecodeError) as exc:
            _emit(
                {
                    "id": req_id,
                    "ok": False,
                    "error_code": "invalid_input",
                    "data": {"ok": False, "error_code": "invalid_input", "message": redact_text(str(exc))},
                }
            )
        except Exception as exc:  # noqa: BLE001
            _emit(
                {
                    "id": req_id,
                    "ok": False,
                    "error_code": "health_monitor_error",
                    "data": {"ok": False, "error_code": "health_monitor_error", "message": redact_text(str(exc))},
                }
            )


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    cmd = args[0] if args else "status"
    try:
        if cmd == "serve":
            return _run_serve_loop()

        if cmd == "status":
            monitor = GXHealthMonitor()
            return _emit({"ok": True, **monitor.snapshot()}, 0)

        if cmd == "evaluate":
            body = _read_stdin_json()
            samples = _extract_samples(body)
            # Nota: esta execucao avulsa e stateless; para estado de sessao e confirmacao
            # de exibicao no Painel, `server.ts` usa o modo `serve` em memoria.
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
