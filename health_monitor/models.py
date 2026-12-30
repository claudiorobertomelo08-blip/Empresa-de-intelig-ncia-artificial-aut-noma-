"""Modelos e contratos do GX IA Health Monitor (stdlib pura, sem persistencia externa)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class HealthDimension(str, Enum):
    AVAILABILITY = "availability"
    QUOTA = "quota"
    LATENCY = "latency"
    ERROR_RATE = "error_rate"
    COST = "cost"
    QUALITY = "quality"


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class DeliveryStatus(str, Enum):
    EVENT_GENERATED = "event_generated"
    RECEIVED_BY_INBOX = "received_by_inbox"
    DELIVERED_TO_UI = "delivered_to_ui"
    RENDERED_IN_UI = "rendered_in_ui"
    ACKNOWLEDGED = "acknowledged"
    PENDING_PANEL = "pending_panel"
    DELIVERY_FAILED = "delivery_failed"
    SUPPRESSED_DUPLICATE = "suppressed_duplicate"
    DELIVERED_TO_PANEL = "delivered_to_panel"


@dataclass(frozen=True)
class HealthThresholdConfig:
    quota_warning_ratio: float = 0.80
    quota_critical_ratio: float = 0.95
    latency_warning_ms: float = 2_500.0
    latency_critical_ms: float = 5_000.0
    error_count_warning: int = 3
    error_count_critical: int = 5
    error_rate_warning: float = 0.15
    error_rate_critical: float = 0.30
    cost_warning_usd: float = 5.0
    cost_critical_usd: float = 10.0
    quality_warning_min: float = 0.70
    quality_critical_min: float = 0.50
    circuit_open_failure_threshold: int = 3
    circuit_recovery_cooldown_seconds: float = 60.0


@dataclass(frozen=True)
class ProviderHealthSample:
    provider_id: str
    component: str = "brain_runtime"
    available: bool = True
    quota_used_ratio: float | None = None
    latency_ms: float | None = None
    consecutive_errors: int = 0
    error_rate: float | None = None
    cost_usd: float | None = None
    quality_score: float | None = None
    note: str = ""
    observed_at_epoch: float | None = None


@dataclass(frozen=True)
class DeliveryReceipt:
    alert_id: str
    accepted: bool
    displayed_surface: str | None = None
    receipt_id: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class HealthAlert:
    alert_id: str
    fingerprint: str
    event_type: str  # "incident" | "recovery"
    provider_id: str
    component: str
    dimension: str
    alert_code: str
    severity: str
    title: str
    message: str
    circuit_state: str
    fallback_decision: str
    occurrence_count: int
    first_seen_epoch: float
    last_seen_epoch: float
    delivery_status: str = DeliveryStatus.EVENT_GENERATED.value
    lifecycle_stage: str = DeliveryStatus.EVENT_GENERATED.value
    event_generated: bool = True
    inbox_received: bool = False
    inbox_received_at_epoch: float | None = None
    delivered_to_ui: bool = False
    delivered_to_ui_at_epoch: float | None = None
    rendered_in_ui: bool = False
    rendered_in_ui_at_epoch: float | None = None
    rendered_surface: str | None = None
    notification_delivered: bool = False
    delivery_error: str | None = None
    displayed_surface: str | None = None
    receipt_id: str | None = None
    acknowledged: bool = False
    acknowledged_at_epoch: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CircuitBreakerSnapshot:
    provider_id: str
    state: str
    consecutive_failures: int
    opened_at_epoch: float | None
    last_transition_reason: str
    fallback_decision: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AuditEntry:
    seq: int
    timestamp_epoch: float
    event: str
    provider_id: str
    component: str
    severity: str
    alert_id: str | None
    circuit_state: str | None
    fallback_decision: str | None
    delivery_status: str | None
    summary: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
