"""Conectores modulares para redes de afiliacao: Awin, Hotmart, Admitad e Lomadee.

Regras:
- Nunca inventar contas conectadas, credenciais, cliques ou vendas.
- Ler apenas nomes de variaveis de ambiente esperados (nunca expor valores).
- Fornecer normalizadores puros para payloads oficiais reais quando conectados.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import urlparse


@dataclass(frozen=True)
class ConnectorStatus:
    network: str
    display_name: str
    auth_scheme: str
    api_base_url: str
    env_vars_required: list[str]
    env_vars_present: list[str]
    env_vars_missing: list[str]
    configured: bool
    live_verified: bool
    status: str  # "not_configured" | "configured_unverified"
    notes: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _safe_https_url(raw: str | None) -> str:
    candidate = (raw or "").strip()
    if not candidate:
        return ""
    parsed = urlparse(candidate)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        return ""
    return candidate


class BaseAffiliateConnector:
    network: str = ""
    display_name: str = ""
    auth_scheme: str = ""
    api_base_url: str = ""
    env_vars_required: tuple[str, ...] = ()
    notes: str = ""

    def status(self) -> ConnectorStatus:
        present = [k for k in self.env_vars_required if bool(os.environ.get(k, "").strip())]
        missing = [k for k in self.env_vars_required if k not in present]
        configured = len(missing) == 0 and len(self.env_vars_required) > 0
        return ConnectorStatus(
            network=self.network,
            display_name=self.display_name,
            auth_scheme=self.auth_scheme,
            api_base_url=self.api_base_url,
            env_vars_required=list(self.env_vars_required),
            env_vars_present=present,
            env_vars_missing=missing,
            configured=configured,
            live_verified=False,
            status="configured_unverified" if configured else "not_configured",
            notes=self.notes,
        )

    def normalize_offer(self, raw: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


class AwinConnector(BaseAffiliateConnector):
    network = "awin"
    display_name = "Awin"
    auth_scheme = "Bearer API Token (https://api.awin.com)"
    api_base_url = "https://api.awin.com"
    env_vars_required = ("AWIN_API_TOKEN", "AWIN_PUBLISHER_ID")
    notes = "Suporta /publishers/{id}/commissiongroups, transacoes e product feeds via Bearer token."

    def normalize_offer(self, raw: dict[str, Any]) -> dict[str, Any]:
        return {
            "network": self.network,
            "external_id": str(raw.get("id") or raw.get("advertiserId") or "").strip(),
            "title": str(raw.get("name") or raw.get("programmeName") or "").strip()[:160],
            "category": str(raw.get("primarySector") or "geral").strip()[:80],
            "price_brl": float(raw.get("price_brl") or 0.0),
            "commission_rate_pct": float(raw.get("percentage") or raw.get("commission_rate_pct") or 0.0),
            "cookie_days": int(raw.get("cookieDuration") or raw.get("cookie_days") or 30),
            "refund_risk_pct": float(raw.get("refund_risk_pct") or 10.0),
            "demand_signal": float(raw.get("demand_signal") or 50.0),
            "source_url": _safe_https_url(str(raw.get("displayUrl") or raw.get("source_url") or "")),
            "is_real_feed_data": True,
        }


class HotmartConnector(BaseAffiliateConnector):
    network = "hotmart"
    display_name = "Hotmart"
    auth_scheme = "OAuth2 Client Credentials (api-sec-vlc.hotmart.com)"
    api_base_url = "https://developers.hotmart.com/payments/api/v1"
    env_vars_required = ("HOTMART_CLIENT_ID", "HOTMART_CLIENT_SECRET")
    notes = "Troca client_id/client_secret por Bearer token; suporta /products/api/v1/products e webhooks."

    def normalize_offer(self, raw: dict[str, Any]) -> dict[str, Any]:
        return {
            "network": self.network,
            "external_id": str(raw.get("id") or raw.get("ucode") or "").strip(),
            "title": str(raw.get("name") or "").strip()[:160],
            "category": str(raw.get("format") or "infoproduto").strip()[:80],
            "price_brl": float(raw.get("price_brl") or (raw.get("price", {}) or {}).get("value") or 0.0),
            "commission_rate_pct": float(raw.get("commission_rate_pct") or 0.0),
            "cookie_days": int(raw.get("cookie_days") or 60),
            "refund_risk_pct": float(raw.get("refund_risk_pct") or 15.0),
            "demand_signal": float(raw.get("demand_signal") or 50.0),
            "source_url": _safe_https_url(str(raw.get("source_url") or "")),
            "is_real_feed_data": True,
        }


class AdmitadConnector(BaseAffiliateConnector):
    network = "admitad"
    display_name = "Admitad"
    auth_scheme = "OAuth2 (client_id + client_secret)"
    api_base_url = "https://api.admitad.com"
    env_vars_required = ("ADMITAD_CLIENT_ID", "ADMITAD_CLIENT_SECRET")
    notes = "Suporta deep-links, cupons, product feeds e relatorios de cliques/transacoes."

    def normalize_offer(self, raw: dict[str, Any]) -> dict[str, Any]:
        return {
            "network": self.network,
            "external_id": str(raw.get("id") or "").strip(),
            "title": str(raw.get("name") or "").strip()[:160],
            "category": str(raw.get("category") or "ecommerce").strip()[:80],
            "price_brl": float(raw.get("price_brl") or 0.0),
            "commission_rate_pct": float(raw.get("action_reward_pct") or raw.get("commission_rate_pct") or 0.0),
            "cookie_days": int(raw.get("cookie_days") or 30),
            "refund_risk_pct": float(raw.get("refund_risk_pct") or 12.0),
            "demand_signal": float(raw.get("demand_signal") or 50.0),
            "source_url": _safe_https_url(str(raw.get("site_url") or raw.get("source_url") or "")),
            "is_real_feed_data": True,
        }


class LomadeeConnector(BaseAffiliateConnector):
    network = "lomadee"
    display_name = "Lomadee"
    auth_scheme = "API Key via header x-api-key"
    api_base_url = "https://api.lomadee.com.br"
    env_vars_required = ("LOMADEE_API_KEY",)
    notes = "Suporta /affiliate/brands e /affiliate/orders (pending, approved, canceled, reproved)."

    def normalize_offer(self, raw: dict[str, Any]) -> dict[str, Any]:
        return {
            "network": self.network,
            "external_id": str(raw.get("id") or raw.get("brandId") or "").strip(),
            "title": str(raw.get("name") or raw.get("brandName") or "").strip()[:160],
            "category": str(raw.get("category") or "varejo_br").strip()[:80],
            "price_brl": float(raw.get("price_brl") or 0.0),
            "commission_rate_pct": float(raw.get("commission_rate_pct") or raw.get("commission") or 0.0),
            "cookie_days": int(raw.get("cookie_days") or 30),
            "refund_risk_pct": float(raw.get("refund_risk_pct") or 10.0),
            "demand_signal": float(raw.get("demand_signal") or 50.0),
            "source_url": _safe_https_url(str(raw.get("url") or raw.get("source_url") or "")),
            "is_real_feed_data": True,
        }


CONNECTOR_REGISTRY: dict[str, BaseAffiliateConnector] = {
    "awin": AwinConnector(),
    "hotmart": HotmartConnector(),
    "admitad": AdmitadConnector(),
    "lomadee": LomadeeConnector(),
}


def list_connector_statuses() -> list[dict[str, Any]]:
    return [CONNECTOR_REGISTRY[k].status().to_dict() for k in ("awin", "hotmart", "admitad", "lomadee")]
