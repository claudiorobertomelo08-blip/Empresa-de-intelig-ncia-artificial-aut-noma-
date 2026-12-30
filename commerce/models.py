"""Modelos estruturados e score explicavel para operacoes comerciais."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

ALLOWED_NETWORKS: frozenset[str] = frozenset({"awin", "hotmart", "admitad", "lomadee", "manual_research"})
ALLOWED_EVENT_TYPES: frozenset[str] = frozenset({"click", "sale", "commission", "refund"})
ALLOWED_CHANNELS: frozenset[str] = frozenset({"blog", "email", "social", "paid_ads", "direct"})


@dataclass(frozen=True)
class OfferRecord:
    offer_id: str
    network: str
    external_id: str
    title: str
    category: str
    price_brl: float
    commission_rate_pct: float
    cookie_days: int
    refund_risk_pct: float
    demand_signal: float  # 0.0 to 100.0 (documented research estimate or feed metric)
    source_url: str
    notes: str = ""
    is_real_feed_data: bool = False
    score: float = 0.0
    score_tier: str = "C"
    score_breakdown: dict[str, Any] = field(default_factory=dict)
    created_at_utc: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def compute_explainable_score(
    *,
    price_brl: float,
    commission_rate_pct: float,
    cookie_days: int,
    refund_risk_pct: float,
    demand_signal: float,
) -> tuple[float, str, dict[str, Any]]:
    """Calcula score deterministico (0–100) com decomposicao auditavel."""
    estimated_commission_brl = max(0.0, price_brl) * max(0.0, commission_rate_pct) / 100.0

    # 1) Potencial de comissao unitaria (0-35 pts): satura em R$ 140
    commission_pts = round(min(35.0, (estimated_commission_brl / 140.0) * 35.0), 2)
    # 2) Sinal de demanda informado (0-30 pts)
    clamped_demand = max(0.0, min(100.0, demand_signal))
    demand_pts = round((clamped_demand / 100.0) * 30.0, 2)
    # 3) Duracao de cookie/atribuicao (0-20 pts): satura em 60 dias
    clamped_cookie = max(0, min(180, cookie_days))
    cookie_pts = round(min(20.0, (clamped_cookie / 60.0) * 20.0), 2)
    # 4) Seguranca de margem / baixo risco de reembolso (0-15 pts)
    clamped_refund = max(0.0, min(100.0, refund_risk_pct))
    safety_pts = round((1.0 - clamped_refund / 100.0) * 15.0, 2)

    total = round(min(100.0, commission_pts + demand_pts + cookie_pts + safety_pts), 2)
    if total >= 75.0:
        tier = "A"
    elif total >= 55.0:
        tier = "B"
    else:
        tier = "C"

    breakdown: dict[str, Any] = {
        "estimated_commission_brl": round(estimated_commission_brl, 2),
        "components": {
            "commission_potential": {"points": commission_pts, "max": 35.0},
            "demand_signal": {"points": demand_pts, "max": 30.0},
            "cookie_window": {"points": cookie_pts, "max": 20.0},
            "refund_safety": {"points": safety_pts, "max": 15.0},
        },
        "formula": "commission_potential(35) + demand_signal(30) + cookie_window(20) + refund_safety(15)",
    }
    return total, tier, breakdown
