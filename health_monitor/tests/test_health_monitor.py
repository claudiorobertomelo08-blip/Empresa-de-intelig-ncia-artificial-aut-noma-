"""Testes unitarios do GX IA Health Monitor (10 cenarios + ciclo de 5 estagios + sanitizacao)."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from health_monitor import (  # noqa: E402
    CircuitState,
    DeliveryReceipt,
    DeliveryStatus,
    GXHealthMonitor,
    HealthAlert,
    HealthThresholdConfig,
    ProviderHealthSample,
    SovereignPanelInbox,
)


class _RejectingSink:
    def deliver(self, alert: HealthAlert) -> DeliveryReceipt:
        return DeliveryReceipt(alert_id=alert.alert_id, accepted=False, error="panel_queue_full")

    def confirm_visible(self, alert_id: str) -> bool:
        return False


class _ExplodingSink:
    def deliver(self, alert: HealthAlert) -> DeliveryReceipt:
        raise RuntimeError("panel socket closed token=secret_abc_123456")

    def confirm_visible(self, alert_id: str) -> bool:
        return False


class _GhostAcceptSink:
    """Aceita o evento mas nao mantem registro verificavel no inbox."""

    def deliver(self, alert: HealthAlert) -> DeliveryReceipt:
        return DeliveryReceipt(
            alert_id=alert.alert_id,
            accepted=True,
            displayed_surface="painel_soberano_saude",
            receipt_id="ghost-1",
        )

    def confirm_visible(self, alert_id: str) -> bool:
        return False


class _MismatchReceiptSink:
    def deliver(self, alert: HealthAlert) -> DeliveryReceipt:
        return DeliveryReceipt(
            alert_id="wrong-id",
            accepted=True,
            displayed_surface="painel_soberano_saude",
            receipt_id="bad-1",
        )

    def confirm_visible(self, alert_id: str) -> bool:
        return True


class TestGXHealthMonitor(unittest.TestCase):
    def test_1_healthy_provider_generates_no_alert(self) -> None:
        inbox = SovereignPanelInbox()
        mon = GXHealthMonitor(panel_sink=inbox)
        res = mon.evaluate_on_demand(
            [
                ProviderHealthSample(
                    provider_id="ollama/qwen3-1.7b-32k",
                    component="brain_runtime",
                    available=True,
                    quota_used_ratio=0.25,
                    latency_ms=420.0,
                    consecutive_errors=0,
                    error_rate=0.0,
                    cost_usd=0.0,
                    quality_score=0.92,
                )
            ],
            now_epoch=1000.0,
        )
        self.assertTrue(res["ok"])
        self.assertFalse(res["continuous_monitoring"])
        self.assertFalse(res["auto_provider_switch"])
        self.assertEqual(res["alerts_emitted"], [])
        self.assertEqual(res["active_incidents_count"], 0)
        self.assertEqual(inbox.list_alerts(), [])
        self.assertEqual(res["circuit_breakers"]["ollama/qwen3-1.7b-32k"]["state"], CircuitState.CLOSED.value)

    def test_2_unavailable_provider_alerts_opens_circuit_breaker_and_records_fallback(self) -> None:
        inbox = SovereignPanelInbox()
        mon = GXHealthMonitor(panel_sink=inbox)
        res = mon.evaluate_on_demand(
            [ProviderHealthSample(provider_id="external_llm", component="brain_runtime", available=False)],
            now_epoch=1000.0,
        )
        self.assertEqual(len(res["alerts_emitted"]), 1)
        alert = res["alerts_emitted"][0]
        self.assertEqual(alert["dimension"], "availability")
        self.assertEqual(alert["severity"], "critical")
        self.assertEqual(alert["circuit_state"], CircuitState.OPEN.value)
        self.assertEqual(alert["fallback_decision"], "recommend_local_qwen_only_no_auto_switch")
        self.assertTrue(alert["inbox_received"])
        self.assertFalse(alert["delivered_to_ui"])
        self.assertFalse(alert["rendered_in_ui"])
        self.assertFalse(alert["notification_delivered"])
        self.assertEqual(alert["delivery_status"], DeliveryStatus.RECEIVED_BY_INBOX.value)
        self.assertTrue(any(e["event"] == "circuit_breaker_transition" for e in res["audit_entries"]))

    def test_3_excessive_latency_generates_alert(self) -> None:
        inbox = SovereignPanelInbox()
        mon = GXHealthMonitor(panel_sink=inbox)
        res = mon.evaluate_on_demand(
            [ProviderHealthSample(provider_id="ollama/qwen3-1.7b-32k", component="inference", latency_ms=6200.0)],
            now_epoch=1000.0,
        )
        self.assertEqual(len(res["alerts_emitted"]), 1)
        self.assertEqual(res["alerts_emitted"][0]["dimension"], "latency")
        self.assertEqual(res["alerts_emitted"][0]["severity"], "critical")

    def test_4_quota_limit_reached_generates_alert(self) -> None:
        inbox = SovereignPanelInbox()
        mon = GXHealthMonitor(panel_sink=inbox)
        res = mon.evaluate_on_demand(
            [ProviderHealthSample(provider_id="api_provider", component="gateway", quota_used_ratio=0.97)],
            now_epoch=1000.0,
        )
        self.assertEqual(len(res["alerts_emitted"]), 1)
        self.assertEqual(res["alerts_emitted"][0]["dimension"], "quota")
        self.assertEqual(res["alerts_emitted"][0]["alert_code"], "quota_exhausted_critical")

    def test_5_recurring_errors_generate_alert_and_open_circuit_breaker(self) -> None:
        inbox = SovereignPanelInbox()
        mon = GXHealthMonitor(panel_sink=inbox)
        res = mon.evaluate_on_demand(
            [
                ProviderHealthSample(
                    provider_id="api_provider",
                    component="gateway",
                    consecutive_errors=5,
                    error_rate=0.40,
                )
            ],
            now_epoch=1000.0,
        )
        self.assertEqual(len(res["alerts_emitted"]), 1)
        alert = res["alerts_emitted"][0]
        self.assertEqual(alert["dimension"], "error_rate")
        self.assertEqual(alert["severity"], "critical")
        self.assertEqual(alert["circuit_state"], CircuitState.OPEN.value)

    def test_6_critical_cost_and_low_quality_generate_alerts(self) -> None:
        inbox = SovereignPanelInbox()
        mon = GXHealthMonitor(
            thresholds=HealthThresholdConfig(cost_critical_usd=8.0, quality_critical_min=0.55),
            panel_sink=inbox,
        )
        res = mon.evaluate_on_demand(
            [
                ProviderHealthSample(
                    provider_id="api_provider",
                    component="brain_runtime",
                    cost_usd=9.5,
                    quality_score=0.42,
                )
            ],
            now_epoch=1000.0,
        )
        dims = {a["dimension"] for a in res["alerts_emitted"]}
        self.assertEqual(dims, {"cost", "quality"})

    def test_7_and_8_five_stage_delivery_lifecycle_never_conflates_display_and_ack(self) -> None:
        inbox = SovereignPanelInbox(surface_name="painel_soberano_saude")
        mon = GXHealthMonitor(panel_sink=inbox)

        # Estagio 1+2: gerado e recebido no inbox (ainda NAO entregue nem renderizado).
        res = mon.evaluate_on_demand(
            [ProviderHealthSample(provider_id="api_provider", component="gateway", latency_ms=3200.0)],
            now_epoch=1000.0,
        )
        alert = res["alerts_emitted"][0]
        aid = alert["alert_id"]
        rid = alert["receipt_id"]
        self.assertTrue(res["all_inbox_received"])
        self.assertFalse(res["all_notifications_delivered"])
        self.assertEqual(alert["lifecycle_stage"], DeliveryStatus.RECEIVED_BY_INBOX.value)
        self.assertTrue(alert["inbox_received"])
        self.assertFalse(alert["delivered_to_ui"])
        self.assertFalse(alert["rendered_in_ui"])
        self.assertFalse(alert["acknowledged"])

        # Estagio 3: entregue a interface autenticada.
        transitioned = mon.mark_delivered_to_ui(now_epoch=1002.0)
        self.assertEqual(transitioned, [aid])
        after_ui = inbox.get_alert(aid)
        assert after_ui is not None
        self.assertEqual(after_ui["lifecycle_stage"], DeliveryStatus.DELIVERED_TO_UI.value)
        self.assertTrue(after_ui["delivered_to_ui"])
        self.assertFalse(after_ui["rendered_in_ui"])
        self.assertFalse(after_ui["notification_delivered"])

        # Confirmacao com receipt_id errado deve ser rejeitada.
        bad = mon.confirm_rendered_in_ui([{"alert_id": aid, "receipt_id": "wrong"}], now_epoch=1003.0)
        self.assertEqual(bad["confirmed_count"], 0)
        self.assertEqual(len(bad["rejected"]), 1)

        # Estagio 4: renderizacao confirmada pelo componente visual (ainda sem ciencia).
        ok = mon.confirm_rendered_in_ui([{"alert_id": aid, "receipt_id": rid}], now_epoch=1004.0)
        self.assertEqual(ok["confirmed_count"], 1)
        rendered = inbox.get_alert(aid)
        assert rendered is not None
        self.assertEqual(rendered["lifecycle_stage"], DeliveryStatus.RENDERED_IN_UI.value)
        self.assertTrue(rendered["rendered_in_ui"])
        self.assertTrue(rendered["notification_delivered"])
        self.assertFalse(rendered["acknowledged"])

        # Estagio 5: ciencia explicita do fundador.
        acked = mon.acknowledge_alert(aid, now_epoch=1010.0)
        self.assertIsNotNone(acked)
        assert acked is not None
        self.assertTrue(acked["acknowledged"])
        self.assertEqual(acked["lifecycle_stage"], DeliveryStatus.ACKNOWLEDGED.value)
        self.assertEqual(acked["delivered_to_ui_at_epoch"], 1002.0)
        self.assertEqual(acked["rendered_in_ui_at_epoch"], 1004.0)
        self.assertEqual(inbox.list_alerts(only_unacknowledged=True), [])

    def test_9_delivery_failures_never_report_success(self) -> None:
        for sink in (None, _RejectingSink(), _ExplodingSink(), _GhostAcceptSink(), _MismatchReceiptSink()):
            with self.subTest(sink=type(sink).__name__):
                mon = GXHealthMonitor(panel_sink=sink)
                res = mon.evaluate_on_demand(
                    [ProviderHealthSample(provider_id="api_provider", component="gateway", available=False)],
                    now_epoch=1000.0,
                )
                self.assertFalse(res["all_inbox_received"])
                self.assertFalse(res["all_notifications_delivered"])
                self.assertEqual(len(res["delivery_failures"]), 1)
                alert = res["alerts_emitted"][0]
                self.assertFalse(alert["inbox_received"])
                self.assertFalse(alert["notification_delivered"])
                self.assertEqual(alert["delivery_status"], DeliveryStatus.DELIVERY_FAILED.value)
                self.assertIsNotNone(alert["delivery_error"])
                self.assertNotIn("secret_abc_123456", json.dumps(res))

    def test_10_deduplication_new_incident_visibility_and_recovery_lifecycle(self) -> None:
        inbox = SovereignPanelInbox()
        mon = GXHealthMonitor(panel_sink=inbox)

        r1 = mon.evaluate_on_demand(
            [ProviderHealthSample(provider_id="api_provider", component="gateway", latency_ms=3000.0)],
            now_epoch=1000.0,
        )
        self.assertEqual(len(r1["alerts_emitted"]), 1)
        aid = r1["alerts_emitted"][0]["alert_id"]

        r2 = mon.evaluate_on_demand(
            [ProviderHealthSample(provider_id="api_provider", component="gateway", latency_ms=3200.0)],
            now_epoch=1010.0,
        )
        self.assertEqual(len(r2["alerts_emitted"]), 0)
        self.assertEqual(len(r2["suppressed_duplicates"]), 1)
        self.assertEqual(r2["suppressed_duplicates"][0]["occurrence_count"], 2)
        stored_dup = inbox.get_alert(aid)
        assert stored_dup is not None
        self.assertEqual(stored_dup["occurrence_count"], 2)

        r3 = mon.evaluate_on_demand(
            [
                ProviderHealthSample(
                    provider_id="api_provider",
                    component="gateway",
                    latency_ms=3300.0,
                    quota_used_ratio=0.90,
                )
            ],
            now_epoch=1020.0,
        )
        self.assertEqual(len(r3["alerts_emitted"]), 1)
        self.assertEqual(r3["alerts_emitted"][0]["dimension"], "quota")
        self.assertEqual(r3["active_incidents_count"], 2)

        r4 = mon.evaluate_on_demand(
            [
                ProviderHealthSample(
                    provider_id="api_provider",
                    component="gateway",
                    available=True,
                    latency_ms=400.0,
                    quota_used_ratio=0.20,
                )
            ],
            now_epoch=1100.0,
        )
        self.assertEqual(len(r4["recoveries"]), 2)
        self.assertEqual(r4["active_incidents_count"], 0)
        self.assertEqual(r4["circuit_breakers"]["api_provider"]["state"], CircuitState.CLOSED.value)

        r5 = mon.evaluate_on_demand(
            [ProviderHealthSample(provider_id="api_provider", component="gateway", latency_ms=3100.0)],
            now_epoch=1200.0,
        )
        self.assertEqual(len(r5["alerts_emitted"]), 1)
        self.assertNotEqual(r5["alerts_emitted"][0]["alert_id"], aid)

    def test_audit_ledger_redacts_secrets_and_cli_runs_honestly(self) -> None:
        inbox = SovereignPanelInbox()
        mon = GXHealthMonitor(panel_sink=inbox)
        res = mon.evaluate_on_demand(
            [
                ProviderHealthSample(
                    provider_id="api_provider",
                    component="gateway",
                    available=False,
                    note="Authorization: Bearer super_secret_token_999 token=inline_secret_888",
                )
            ],
            now_epoch=1000.0,
        )
        dumped = json.dumps(res)
        self.assertNotIn("super_secret_token_999", dumped)
        self.assertNotIn("inline_secret_888", dumped)

        proc = subprocess.run(
            [sys.executable, "-m", "health_monitor.cli", "evaluate"],
            cwd=str(REPO_ROOT),
            input=json.dumps({"provider_id": "ollama/qwen3-1.7b-32k", "available": False}),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cli_out = json.loads(proc.stdout)
        self.assertFalse(cli_out["all_notifications_delivered"])
        self.assertEqual(cli_out["delivery_mode"], "pending_server_panel_handoff")


if __name__ == "__main__":
    unittest.main()
