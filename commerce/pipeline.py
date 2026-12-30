"""Pipeline comercial provisorio em SQLite (zero vendas simuladas, gates W05/W06/W07).

Substituicao futura prevista por DBOS Transact + PostgreSQL quando disponivel.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

_REPO_ROOT = Path(__file__).resolve().parents[1]
_WORKER_SRC = _REPO_ROOT / "kaggle_worker" / "src"
if str(_WORKER_SRC) not in sys.path:
    sys.path.insert(0, str(_WORKER_SRC))

from commerce.connectors import list_connector_statuses  # noqa: E402
from commerce.gates import GateBlockedError, enforce_gate_closed, list_gates  # noqa: E402
from commerce.models import (  # noqa: E402
    ALLOWED_CHANNELS,
    ALLOWED_EVENT_TYPES,
    ALLOWED_NETWORKS,
    compute_explainable_score,
)
from kaggle_worker.safety import redact_text  # noqa: E402


def _utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _safe_url(raw: str) -> str:
    val = (raw or "").strip()
    if not val:
        return ""
    parsed = urlparse(val)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.username or parsed.password:
        raise ValueError("URL de referencia invalida (use http:// ou https:// sem credenciais).")
    return val[:500]


class SQLiteCommerceStore:
    """Repositorio comercial provisorio com queries parametrizadas e idempotencia."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        try:
            self.db_path.chmod(0o600)
        except OSError:
            pass

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS offers (
                    offer_id TEXT PRIMARY KEY,
                    network TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL,
                    price_brl REAL NOT NULL,
                    commission_rate_pct REAL NOT NULL,
                    cookie_days INTEGER NOT NULL,
                    refund_risk_pct REAL NOT NULL,
                    demand_signal REAL NOT NULL,
                    source_url TEXT NOT NULL,
                    notes TEXT NOT NULL,
                    is_real_feed_data INTEGER NOT NULL DEFAULT 0,
                    score REAL NOT NULL,
                    score_tier TEXT NOT NULL,
                    score_breakdown_json TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS content_drafts (
                    draft_id TEXT PRIMARY KEY,
                    offer_id TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    headline TEXT NOT NULL,
                    body TEXT NOT NULL,
                    cta TEXT NOT NULL,
                    status TEXT NOT NULL,
                    gate_required TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    FOREIGN KEY (offer_id) REFERENCES offers(offer_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS campaigns (
                    campaign_id TEXT PRIMARY KEY,
                    offer_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    planned_budget_brl REAL NOT NULL,
                    status TEXT NOT NULL,
                    gates_required_json TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    FOREIGN KEY (offer_id) REFERENCES offers(offer_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS tracking_events (
                    event_id TEXT PRIMARY KEY,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    event_type TEXT NOT NULL,
                    network TEXT NOT NULL,
                    offer_id TEXT,
                    amount_brl REAL NOT NULL,
                    recorded_source TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    FOREIGN KEY (offer_id) REFERENCES offers(offer_id) ON DELETE SET NULL
                );
                """
            )

    def add_offer(
        self,
        *,
        network: str,
        title: str,
        category: str = "geral",
        price_brl: float,
        commission_rate_pct: float,
        cookie_days: int = 30,
        refund_risk_pct: float = 10.0,
        demand_signal: float = 50.0,
        source_url: str = "",
        external_id: str = "",
        notes: str = "",
        is_real_feed_data: bool = False,
    ) -> dict[str, Any]:
        net = (network or "manual_research").strip().lower()
        if net not in ALLOWED_NETWORKS:
            raise ValueError(f"Rede invalida: {net}")
        safe_title = redact_text((title or "").strip())[:160]
        if not safe_title:
            raise ValueError("Titulo da oferta e obrigatorio.")
        price = float(price_brl)
        comm = float(commission_rate_pct)
        cookie = int(cookie_days)
        refund_risk = float(refund_risk_pct)
        demand = float(demand_signal)
        if price < 0 or price > 1_000_000:
            raise ValueError("Preco fora da faixa permitida.")
        if comm < 0 or comm > 100:
            raise ValueError("Taxa de comissao deve estar entre 0 e 100%.")
        if cookie < 0 or cookie > 365:
            raise ValueError("Cookie deve estar entre 0 e 365 dias.")
        if refund_risk < 0 or refund_risk > 100:
            raise ValueError("Risco de reembolso deve estar entre 0 e 100%.")
        if demand < 0 or demand > 100:
            raise ValueError("Sinal de demanda deve estar entre 0 e 100.")

        safe_source_url = _safe_url(source_url)
        score, tier, breakdown = compute_explainable_score(
            price_brl=price,
            commission_rate_pct=comm,
            cookie_days=cookie,
            refund_risk_pct=refund_risk,
            demand_signal=demand,
        )
        offer_id = f"off-{secrets.token_hex(5)}"
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO offers (
                    offer_id, network, external_id, title, category, price_brl,
                    commission_rate_pct, cookie_days, refund_risk_pct, demand_signal,
                    source_url, notes, is_real_feed_data, score, score_tier,
                    score_breakdown_json, created_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    offer_id,
                    net,
                    redact_text(external_id.strip())[:80],
                    safe_title,
                    redact_text(category.strip())[:80] or "geral",
                    price,
                    comm,
                    cookie,
                    refund_risk,
                    demand,
                    safe_source_url,
                    redact_text(notes.strip())[:500],
                    1 if is_real_feed_data else 0,
                    score,
                    tier,
                    json.dumps(breakdown, ensure_ascii=False),
                    now,
                ),
            )
        return self.get_offer(offer_id)

    def get_offer(self, offer_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM offers WHERE offer_id = ?", (offer_id,)).fetchone()
        if row is None:
            raise ValueError("Oferta nao encontrada.")
        return self._row_to_offer(row)

    @staticmethod
    def _row_to_offer(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "offer_id": row["offer_id"],
            "network": row["network"],
            "external_id": row["external_id"],
            "title": row["title"],
            "category": row["category"],
            "price_brl": float(row["price_brl"]),
            "commission_rate_pct": float(row["commission_rate_pct"]),
            "cookie_days": int(row["cookie_days"]),
            "refund_risk_pct": float(row["refund_risk_pct"]),
            "demand_signal": float(row["demand_signal"]),
            "source_url": row["source_url"],
            "notes": row["notes"],
            "is_real_feed_data": bool(row["is_real_feed_data"]),
            "score": float(row["score"]),
            "score_tier": row["score_tier"],
            "score_breakdown": json.loads(row["score_breakdown_json"]),
            "created_at_utc": row["created_at_utc"],
        }

    def list_offers(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM offers ORDER BY score DESC, created_at_utc DESC").fetchall()
        return [self._row_to_offer(r) for r in rows]

    def create_draft(
        self,
        *,
        offer_id: str,
        channel: str,
        headline: str,
        body: str,
        cta: str = "",
    ) -> dict[str, Any]:
        self.get_offer(offer_id)
        ch = (channel or "blog").strip().lower()
        if ch not in ALLOWED_CHANNELS:
            raise ValueError(f"Canal invalido: {ch}")
        safe_headline = redact_text((headline or "").strip())[:160]
        safe_body = redact_text((body or "").strip())[:4000]
        if not safe_headline or not safe_body:
            raise ValueError("Titulo e corpo do rascunho sao obrigatorios.")
        draft_id = f"drf-{secrets.token_hex(5)}"
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO content_drafts (
                    draft_id, offer_id, channel, headline, body, cta, status, gate_required, created_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    draft_id,
                    offer_id,
                    ch,
                    safe_headline,
                    safe_body,
                    redact_text((cta or "").strip())[:160],
                    "draft_awaiting_w05",
                    "W05",
                    now,
                ),
            )
        return {
            "draft_id": draft_id,
            "offer_id": offer_id,
            "channel": ch,
            "headline": safe_headline,
            "body": safe_body,
            "cta": redact_text((cta or "").strip())[:160],
            "status": "draft_awaiting_w05",
            "gate_required": "W05",
            "created_at_utc": now,
        }

    def list_drafts(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM content_drafts ORDER BY created_at_utc DESC").fetchall()
        return [dict(r) for r in rows]

    def create_campaign(
        self,
        *,
        offer_id: str,
        name: str,
        channel: str,
        planned_budget_brl: float = 0.0,
    ) -> dict[str, Any]:
        self.get_offer(offer_id)
        ch = (channel or "blog").strip().lower()
        if ch not in ALLOWED_CHANNELS:
            raise ValueError(f"Canal invalido: {ch}")
        safe_name = redact_text((name or "").strip())[:140]
        if not safe_name:
            raise ValueError("Nome da campanha e obrigatorio.")
        budget = float(planned_budget_brl)
        if budget < 0 or budget > 1_000_000:
            raise ValueError("Orcamento planejado invalido.")
        gates_required = ["W05"]
        if ch == "email":
            gates_required.append("W06")
        if ch == "paid_ads" or budget > 0:
            gates_required.append("W07")

        campaign_id = f"cmp-{secrets.token_hex(5)}"
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO campaigns (
                    campaign_id, offer_id, name, channel, planned_budget_brl, status, gates_required_json, created_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    campaign_id,
                    offer_id,
                    safe_name,
                    ch,
                    round(budget, 2),
                    "planned_blocked_by_gates",
                    json.dumps(gates_required),
                    now,
                ),
            )
        return {
            "campaign_id": campaign_id,
            "offer_id": offer_id,
            "name": safe_name,
            "channel": ch,
            "planned_budget_brl": round(budget, 2),
            "status": "planned_blocked_by_gates",
            "gates_required": gates_required,
            "created_at_utc": now,
        }

    def list_campaigns(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM campaigns ORDER BY created_at_utc DESC").fetchall()
        return [
            {
                "campaign_id": r["campaign_id"],
                "offer_id": r["offer_id"],
                "name": r["name"],
                "channel": r["channel"],
                "planned_budget_brl": float(r["planned_budget_brl"]),
                "status": r["status"],
                "gates_required": json.loads(r["gates_required_json"]),
                "created_at_utc": r["created_at_utc"],
            }
            for r in rows
        ]

    def record_tracking_event(
        self,
        *,
        idempotency_key: str,
        event_type: str,
        network: str,
        amount_brl: float = 0.0,
        offer_id: str | None = None,
        recorded_source: str = "manual_ledger_entry",
    ) -> dict[str, Any]:
        idem = (idempotency_key or "").strip()
        if not idem or len(idem) > 128:
            raise ValueError("idempotency_key obrigatoria (ate 128 caracteres).")
        ev_type = (event_type or "").strip().lower()
        if ev_type not in ALLOWED_EVENT_TYPES:
            raise ValueError(f"Tipo de evento invalido: {ev_type}")
        net = (network or "manual_research").strip().lower()
        if net not in ALLOWED_NETWORKS:
            raise ValueError(f"Rede invalida: {net}")
        amt = float(amount_brl)
        if amt < 0 or amt > 1_000_000:
            raise ValueError("Valor do evento fora da faixa permitida.")
        if offer_id:
            self.get_offer(offer_id)

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM tracking_events WHERE idempotency_key = ?",
                (idem,),
            ).fetchone()
            if existing is not None:
                out = dict(existing)
                out["amount_brl"] = float(out["amount_brl"])
                out["deduplicated"] = True
                return out

            event_id = f"evt-{secrets.token_hex(5)}"
            now = _utc_now()
            conn.execute(
                """
                INSERT INTO tracking_events (
                    event_id, idempotency_key, event_type, network, offer_id, amount_brl, recorded_source, created_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    idem,
                    ev_type,
                    net,
                    offer_id,
                    round(amt, 2),
                    redact_text(recorded_source.strip())[:80] or "manual_ledger_entry",
                    now,
                ),
            )
            return {
                "event_id": event_id,
                "idempotency_key": idem,
                "event_type": ev_type,
                "network": net,
                "offer_id": offer_id,
                "amount_brl": round(amt, 2),
                "recorded_source": redact_text(recorded_source.strip())[:80] or "manual_ledger_entry",
                "created_at_utc": now,
                "deduplicated": False,
            }

    def list_events(self, limit: int = 50) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tracking_events ORDER BY created_at_utc DESC LIMIT ?",
                (safe_limit,),
            ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["amount_brl"] = float(item["amount_brl"])
            out.append(item)
        return out

    def analytics(self) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT event_type, COUNT(*) AS cnt, COALESCE(SUM(amount_brl), 0.0) AS total
                FROM tracking_events
                GROUP BY event_type
                """
            ).fetchall()
        totals: dict[str, dict[str, float]] = {
            k: {"count": 0.0, "amount_brl": 0.0} for k in ("click", "sale", "commission", "refund")
        }
        for r in rows:
            key = str(r["event_type"])
            if key in totals:
                totals[key] = {"count": float(r["cnt"]), "amount_brl": float(r["total"])}

        clicks = int(totals["click"]["count"])
        sales = int(totals["sale"]["count"])
        gross_sales_brl = round(totals["sale"]["amount_brl"], 2)
        gross_comm_brl = round(totals["commission"]["amount_brl"], 2)
        refunds_brl = round(totals["refund"]["amount_brl"], 2)
        net_comm_brl = round(max(0.0, gross_comm_brl - refunds_brl), 2)
        conversion_rate_pct = round((sales / clicks) * 100.0, 2) if clicks > 0 else 0.0

        recommendations: list[str] = []
        offers = self.list_offers()
        if not offers:
            recommendations.append("Cadastre ou importe ofertas reais antes de planejar rascunhos e campanhas.")
        if clicks == 0 and sales == 0:
            recommendations.append("Sem eventos reais de tráfego ou venda registrados ainda (zero receita presumida).")
        elif refunds_brl > 0 and gross_comm_brl > 0 and (refunds_brl / gross_comm_brl) > 0.2:
            recommendations.append("Taxa de reembolso acima de 20% das comissões: revisar qualidade das ofertas.")
        if offers and offers[0]["score_tier"] == "A":
            recommendations.append(
                f"Priorize revisão editorial da oferta '{offers[0]['title']}' (score {offers[0]['score']}/100, faixa A)."
            )

        return {
            "clicks": clicks,
            "sales": sales,
            "refund_count": int(totals["refund"]["count"]),
            "conversion_rate_pct": conversion_rate_pct,
            "gross_sales_brl": gross_sales_brl,
            "gross_commissions_brl": gross_comm_brl,
            "refunds_brl": refunds_brl,
            "net_commissions_brl": net_comm_brl,
            "has_real_transactions": (clicks + sales + int(totals["commission"]["count"])) > 0,
            "recommendations": recommendations,
        }

    def attempt_gate_action(self, gate_id: str, action: str) -> dict[str, Any]:
        enforce_gate_closed(gate_id, action=action)
        return {"allowed": True}  # pragma: no cover

    def overview(self) -> dict[str, Any]:
        offers = self.list_offers()
        drafts = self.list_drafts()
        campaigns = self.list_campaigns()
        events = self.list_events(limit=30)
        return {
            "storage_backend": "SQLiteCommerceStore (provisorio)",
            "durable_production_backend_ready": False,
            "simulated_revenue_enabled": False,
            "connectors": list_connector_statuses(),
            "gates": list_gates(),
            "offers": offers,
            "drafts": drafts,
            "campaigns": campaigns,
            "events": events,
            "analytics": self.analytics(),
            "total_planned_budget_brl": round(sum(c["planned_budget_brl"] for c in campaigns), 2),
        }
