"""Testes unitarios da base comercial: conectores, scoring, pipeline, idempotencia e gates W05/W06/W07."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from commerce import cli
from commerce.connectors import (
    AdmitadConnector,
    AwinConnector,
    HotmartConnector,
    LomadeeConnector,
    list_connector_statuses,
)
from commerce.gates import GateBlockedError, enforce_gate_closed, list_gates
from commerce.models import compute_explainable_score
from commerce.pipeline import SQLiteCommerceStore


class TestCommerceConnectors(unittest.TestCase):
    def test_connectors_report_not_configured_when_env_missing(self) -> None:
        clean_env = {
            k: ""
            for k in (
                "AWIN_API_TOKEN",
                "AWIN_PUBLISHER_ID",
                "HOTMART_CLIENT_ID",
                "HOTMART_CLIENT_SECRET",
                "ADMITAD_CLIENT_ID",
                "ADMITAD_CLIENT_SECRET",
                "LOMADEE_API_KEY",
            )
        }
        with mock.patch.dict(os.environ, clean_env, clear=False):
            statuses = list_connector_statuses()
        self.assertEqual([s["network"] for s in statuses], ["awin", "hotmart", "admitad", "lomadee"])
        for st in statuses:
            self.assertFalse(st["configured"])
            self.assertFalse(st["live_verified"])
            self.assertEqual(st["status"], "not_configured")

    def test_connector_normalizers_enforce_https_urls(self) -> None:
        awin = AwinConnector().normalize_offer(
            {"id": 101, "name": "Loja A", "percentage": 8.5, "displayUrl": "http://insecure.example"}
        )
        self.assertEqual(awin["source_url"], "")
        self.assertEqual(awin["commission_rate_pct"], 8.5)

        hm = HotmartConnector().normalize_offer(
            {"id": "hm-1", "name": "Curso X", "price": {"value": 197}, "commission_rate_pct": 40}
        )
        self.assertEqual(hm["price_brl"], 197.0)
        self.assertEqual(hm["commission_rate_pct"], 40.0)

        adm = AdmitadConnector().normalize_offer(
            {"id": "ad-1", "name": "Prog Y", "action_reward_pct": 12.0, "site_url": "https://merchant.example"}
        )
        self.assertEqual(adm["source_url"], "https://merchant.example")

        lom = LomadeeConnector().normalize_offer(
            {"brandId": "lm-1", "brandName": "Marca BR", "commission": 6.0}
        )
        self.assertEqual(lom["external_id"], "lm-1")


class TestCommerceGates(unittest.TestCase):
    def test_w05_w06_w07_and_unknown_are_strictly_fail_closed(self) -> None:
        gates = list_gates()
        self.assertEqual([g["gate_id"] for g in gates], ["W05", "W06", "W07"])
        for gate_id in ("W05", "W06", "W07", "W99"):
            with self.assertRaises(GateBlockedError) as ctx:
                enforce_gate_closed(gate_id, action="publish_or_spend")
            self.assertEqual(ctx.exception.status_code, 403)


class TestCommercePipeline(unittest.TestCase):
    def test_scoring_drafts_campaigns_and_idempotent_tracking_math(self) -> None:
        score_a, tier_a, bd_a = compute_explainable_score(
            price_brl=500.0,
            commission_rate_pct=30.0,
            cookie_days=60,
            refund_risk_pct=5.0,
            demand_signal=90.0,
        )
        self.assertEqual(tier_a, "A")
        self.assertGreaterEqual(score_a, 75.0)
        self.assertEqual(bd_a["estimated_commission_brl"], 150.0)

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "commerce.sqlite3"
            store = SQLiteCommerceStore(db)

            empty = store.overview()
            self.assertFalse(empty["durable_production_backend_ready"])
            self.assertFalse(empty["simulated_revenue_enabled"])
            self.assertEqual(empty["analytics"]["net_commissions_brl"], 0.0)
            self.assertFalse(empty["analytics"]["has_real_transactions"])

            offer = store.add_offer(
                network="hotmart",
                title="Ferramenta Produtividade B2B",
                category="saas",
                price_brl=400.0,
                commission_rate_pct=25.0,
                cookie_days=60,
                refund_risk_pct=8.0,
                demand_signal=80.0,
                source_url="https://example.com/offer",
            )
            draft = store.create_draft(
                offer_id=offer["offer_id"],
                channel="blog",
                headline="Review tecnico",
                body="Conteudo comparativo objetivo.",
                cta="Ver pagina oficial",
            )
            self.assertEqual(draft["status"], "draft_awaiting_w05")
            self.assertEqual(draft["gate_required"], "W05")

            camp = store.create_campaign(
                offer_id=offer["offer_id"],
                name="Teste controlado",
                channel="paid_ads",
                planned_budget_brl=50.0,
            )
            self.assertEqual(camp["status"], "planned_blocked_by_gates")
            self.assertEqual(camp["gates_required"], ["W05", "W07"])

            ev1 = store.record_tracking_event(
                idempotency_key="clk-1",
                event_type="click",
                network="hotmart",
                offer_id=offer["offer_id"],
                amount_brl=0.0,
            )
            self.assertFalse(ev1["deduplicated"])
            ev1_dup = store.record_tracking_event(
                idempotency_key="clk-1",
                event_type="click",
                network="hotmart",
                offer_id=offer["offer_id"],
                amount_brl=0.0,
            )
            self.assertTrue(ev1_dup["deduplicated"])

            store.record_tracking_event(
                idempotency_key="sale-1",
                event_type="sale",
                network="hotmart",
                offer_id=offer["offer_id"],
                amount_brl=400.0,
            )
            store.record_tracking_event(
                idempotency_key="comm-1",
                event_type="commission",
                network="hotmart",
                offer_id=offer["offer_id"],
                amount_brl=100.0,
            )
            store.record_tracking_event(
                idempotency_key="ref-1",
                event_type="refund",
                network="hotmart",
                offer_id=offer["offer_id"],
                amount_brl=20.0,
            )

            analytics = store.analytics()
            self.assertEqual(analytics["clicks"], 1)
            self.assertEqual(analytics["sales"], 1)
            self.assertEqual(analytics["conversion_rate_pct"], 100.0)
            self.assertEqual(analytics["gross_sales_brl"], 400.0)
            self.assertEqual(analytics["gross_commissions_brl"], 100.0)
            self.assertEqual(analytics["refunds_brl"], 20.0)
            self.assertEqual(analytics["net_commissions_brl"], 80.0)
            self.assertTrue(analytics["has_real_transactions"])

    def test_cli_blocks_gate_with_403_payload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = {"EDA_COMMERCE_DB_PATH": str(Path(tmp) / "cli.sqlite3")}
            with mock.patch.dict(os.environ, env, clear=False):
                buf = io.StringIO()
                payload = json.dumps({"gate_id": "W07", "action": "activate_ads"})
                with mock.patch("sys.stdin", io.StringIO(payload)), redirect_stdout(buf):
                    rc = cli.main(["attempt-gate"])
                self.assertEqual(rc, 1)
                resp = json.loads(buf.getvalue())
                self.assertTrue(resp["blocked"])
                self.assertEqual(resp["status_code"], 403)
                self.assertEqual(resp["gate_id"], "W07")


if __name__ == "__main__":
    unittest.main()
