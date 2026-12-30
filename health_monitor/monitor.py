"""Motor sob demanda do GX IA Health Monitor.

Garantias:
- Estritamente sob demanda: ZERO threads de fundo, ZERO cron/polling autonomo.
- Zero persistencia nao aprovada (somente memoria de sessao).
- Zero troca real de provedores, zero chamadas de rede, zero custos.
- Ciclo de entrega separado explicitamente em 5 estados distintos:
  1. event_generated   — evento criado pelo motor.
  2. received_by_inbox — aceito no inbox em memoria do servidor (com receipt_id).
  3. delivered_to_ui   — entregue a uma interface autenticada via HTTP.
  4. rendered_in_ui    — confirmado pelo componente visual apos montagem no DOM.
  5. acknowledged      — fundador deu ciencia explicitamente.
- Simples read-back de Map no servidor NAO e considerado confirmacao de exibicao
  no navegador, e exibicao NAO equivale a ciencia do fundador.
- Reutiliza `kaggle_worker.safety.redact_text`/`redact_mapping` para auditoria sanitizada.
"""

from __future__ import annotations

import hashlib
import sys
import time
from collections import deque
from pathlib import Path
from typing import Any, Protocol

_REPO_ROOT = Path(__file__).resolve().parents[1]
_WORKER_SRC = _REPO_ROOT / "kaggle_worker" / "src"
if str(_WORKER_SRC) not in sys.path:
    sys.path.insert(0, str(_WORKER_SRC))

from kaggle_worker.safety import redact_mapping, redact_text  # noqa: E402

from .models import (
    AuditEntry,
    CircuitBreakerSnapshot,
    CircuitState,
    DeliveryReceipt,
    DeliveryStatus,
    HealthAlert,
    HealthDimension,
    HealthThresholdConfig,
    ProviderHealthSample,
    Severity,
)


class PanelNotificationSink(Protocol):
    """Contrato do canal de exibicao do Painel Soberano."""

    def deliver(self, alert: HealthAlert) -> DeliveryReceipt: ...

    def confirm_visible(self, alert_id: str) -> bool: ...


class _SimulatedFailingSink:
    """Sink descartavel usado exclusivamente para reproduzir falha real de entrega."""

    def deliver(self, alert: HealthAlert) -> DeliveryReceipt:
        return DeliveryReceipt(
            alert_id=alert.alert_id,
            accepted=False,
            displayed_surface=None,
            receipt_id=None,
            error="simulated_panel_delivery_failure",
        )

    def confirm_visible(self, alert_id: str) -> bool:
        return False


class SanitizedAuditLedger:
    """Audit Ledger em memoria (limitado, append-only e sempre sanitizado)."""

    def __init__(self, max_entries: int = 500) -> None:
        self._max_entries = max(10, int(max_entries))
        self._entries: deque[AuditEntry] = deque(maxlen=self._max_entries)
        self._seq = 0

    def record(
        self,
        *,
        event: str,
        provider_id: str,
        component: str,
        severity: str,
        summary: str,
        alert_id: str | None = None,
        circuit_state: str | None = None,
        fallback_decision: str | None = None,
        delivery_status: str | None = None,
        details: dict[str, Any] | None = None,
        timestamp_epoch: float | None = None,
    ) -> AuditEntry:
        self._seq += 1
        entry = AuditEntry(
            seq=self._seq,
            timestamp_epoch=round(float(timestamp_epoch if timestamp_epoch is not None else time.time()), 3),
            event=redact_text(event)[:80],
            provider_id=redact_text(provider_id)[:80],
            component=redact_text(component)[:80],
            severity=redact_text(severity)[:24],
            alert_id=redact_text(alert_id)[:80] if alert_id else None,
            circuit_state=redact_text(circuit_state)[:32] if circuit_state else None,
            fallback_decision=redact_text(fallback_decision)[:80] if fallback_decision else None,
            delivery_status=redact_text(delivery_status)[:40] if delivery_status else None,
            summary=redact_text(summary)[:320],
            details=redact_mapping(details or {}),
        )
        self._entries.append(entry)
        return entry

    def entries(self, limit: int = 100) -> list[AuditEntry]:
        items = list(self._entries)
        return items[-max(1, int(limit)) :]

    def __len__(self) -> int:
        return len(self._entries)


class ProviderCircuitBreaker:
    """Circuit Breaker por provedor (somente decisao registrada — nunca troca provedor real)."""

    def __init__(
        self,
        provider_id: str,
        *,
        failure_threshold: int = 3,
        cooldown_seconds: float = 60.0,
    ) -> None:
        self.provider_id = provider_id
        self.failure_threshold = max(1, int(failure_threshold))
        self.cooldown_seconds = max(0.0, float(cooldown_seconds))
        self.state: CircuitState = CircuitState.CLOSED
        self.consecutive_failures: int = 0
        self.opened_at_epoch: float | None = None
        self.last_transition_reason: str = "estado inicial saudavel"
        self.fallback_decision: str = "none"

    def _recommended_fallback(self) -> str:
        if self.provider_id.lower().startswith("ollama"):
            return "halt_provider_await_founder"
        return "recommend_local_qwen_only_no_auto_switch"

    def record_failure(self, *, count_delta: int = 1, force_open: bool = False, reason: str, now_epoch: float) -> bool:
        prev = self.state
        self.consecutive_failures += max(1, int(count_delta))
        if force_open or self.consecutive_failures >= self.failure_threshold:
            self.state = CircuitState.OPEN
            self.opened_at_epoch = now_epoch
            self.last_transition_reason = redact_text(reason)[:160]
            self.fallback_decision = self._recommended_fallback()
        else:
            self.last_transition_reason = redact_text(reason)[:160]
            self.fallback_decision = "monitor_await_threshold"
        return self.state != prev

    def record_healthy(self, *, now_epoch: float) -> bool:
        prev = self.state
        if self.state == CircuitState.OPEN:
            elapsed = now_epoch - (self.opened_at_epoch or now_epoch)
            if elapsed >= self.cooldown_seconds:
                self.state = CircuitState.CLOSED
                self.consecutive_failures = 0
                self.opened_at_epoch = None
                self.last_transition_reason = "cooldown concluido; recuperacao observada em sondagem sob demanda"
                self.fallback_decision = "none"
            else:
                self.state = CircuitState.HALF_OPEN
                self.last_transition_reason = "amostra saudavel antes do fim do cooldown (meio-aberto)"
                self.fallback_decision = "verify_next_on_demand_check"
            return self.state != prev
        self.state = CircuitState.CLOSED
        self.consecutive_failures = 0
        self.opened_at_epoch = None
        self.last_transition_reason = "provedor saudavel"
        self.fallback_decision = "none"
        return self.state != prev

    def snapshot(self) -> CircuitBreakerSnapshot:
        return CircuitBreakerSnapshot(
            provider_id=self.provider_id,
            state=self.state.value,
            consecutive_failures=self.consecutive_failures,
            opened_at_epoch=self.opened_at_epoch,
            last_transition_reason=self.last_transition_reason,
            fallback_decision=self.fallback_decision,
        )


class SovereignPanelInbox:
    """Caixa de avisos em memoria do Painel Soberano com 5 estagios distintos.

    `deliver()` apenas registra `received_by_inbox`. Somente `mark_delivered_to_ui()`
    e `confirm_rendered()` (apos montagem no DOM) avancam a entrega ate a exibicao
    real no navegador; e somente `acknowledge()` registra ciencia do fundador.
    """

    def __init__(self, *, surface_name: str = "painel_soberano_saude", max_alerts: int = 200) -> None:
        self.surface_name = surface_name
        self._max_alerts = max(10, int(max_alerts))
        self._alerts: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []
        self._receipt_seq = 0

    def _trim(self) -> None:
        while len(self._order) > self._max_alerts:
            oldest = self._order.pop(0)
            self._alerts.pop(oldest, None)

    def deliver(self, alert: HealthAlert, *, now_epoch: float | None = None) -> DeliveryReceipt:
        self._receipt_seq += 1
        ts = round(float(now_epoch if now_epoch is not None else time.time()), 3)
        receipt_id = f"pnl-{self._receipt_seq:05d}"
        sanitized = redact_mapping(alert.to_dict())
        sanitized["event_generated"] = True
        sanitized["inbox_received"] = True
        sanitized["inbox_received_at_epoch"] = ts
        sanitized["delivered_to_ui"] = False
        sanitized["delivered_to_ui_at_epoch"] = None
        sanitized["rendered_in_ui"] = False
        sanitized["rendered_in_ui_at_epoch"] = None
        sanitized["rendered_surface"] = None
        sanitized["delivery_status"] = DeliveryStatus.RECEIVED_BY_INBOX.value
        sanitized["lifecycle_stage"] = DeliveryStatus.RECEIVED_BY_INBOX.value
        sanitized["notification_delivered"] = False
        sanitized["displayed_surface"] = self.surface_name
        sanitized["receipt_id"] = receipt_id
        sanitized["delivery_error"] = None
        if alert.alert_id not in self._alerts:
            self._order.append(alert.alert_id)
        self._alerts[alert.alert_id] = sanitized
        self._trim()
        return DeliveryReceipt(
            alert_id=alert.alert_id,
            accepted=True,
            displayed_surface=self.surface_name,
            receipt_id=receipt_id,
            error=None,
        )

    def sync_duplicate(self, alert: HealthAlert) -> bool:
        entry = self._alerts.get(alert.alert_id)
        if not entry:
            return False
        entry["occurrence_count"] = int(alert.occurrence_count)
        entry["last_seen_epoch"] = float(alert.last_seen_epoch)
        entry["circuit_state"] = alert.circuit_state
        entry["fallback_decision"] = alert.fallback_decision
        return True

    def confirm_visible(self, alert_id: str) -> bool:
        """Mantido por compatibilidade com o contrato PanelNotificationSink.

        Verifica apenas presenca no inbox do servidor — NAO comprova renderizacao
        no navegador (essa etapa exige `confirm_rendered`).
        """
        entry = self._alerts.get(alert_id)
        return bool(entry and entry.get("inbox_received") and entry.get("displayed_surface") == self.surface_name)

    def mark_delivered_to_ui(self, *, now_epoch: float | None = None) -> list[str]:
        ts = round(float(now_epoch if now_epoch is not None else time.time()), 3)
        transitioned: list[str] = []
        for aid in self._order:
            entry = self._alerts.get(aid)
            if not entry or not entry.get("inbox_received"):
                continue
            if entry.get("delivered_to_ui"):
                continue
            entry["delivered_to_ui"] = True
            entry["delivered_to_ui_at_epoch"] = ts
            if not entry.get("rendered_in_ui") and not entry.get("acknowledged"):
                entry["delivery_status"] = DeliveryStatus.DELIVERED_TO_UI.value
                entry["lifecycle_stage"] = DeliveryStatus.DELIVERED_TO_UI.value
            transitioned.append(aid)
        return transitioned

    def confirm_rendered(
        self,
        confirmations: list[dict[str, Any]],
        *,
        surface: str | None = None,
        now_epoch: float | None = None,
    ) -> dict[str, Any]:
        ts = round(float(now_epoch if now_epoch is not None else time.time()), 3)
        clean_surface = redact_text((surface or self.surface_name).strip())[:80] or self.surface_name
        confirmed: list[dict[str, Any]] = []
        rejected: list[dict[str, str]] = []
        newly_confirmed_ids: list[str] = []

        for item in confirmations:
            if not isinstance(item, dict):
                rejected.append({"alert_id": "", "reason": "invalid_confirmation_item"})
                continue
            alert_id = str(item.get("alert_id") or "").strip()
            receipt_id = str(item.get("receipt_id") or "").strip()
            entry = self._alerts.get(alert_id)
            if not entry or not entry.get("inbox_received"):
                rejected.append({"alert_id": alert_id, "reason": "alert_not_in_inbox"})
                continue
            expected_receipt = str(entry.get("receipt_id") or "")
            if not receipt_id or receipt_id != expected_receipt:
                rejected.append({"alert_id": alert_id, "reason": "receipt_id_mismatch"})
                continue
            if not entry.get("delivered_to_ui"):
                rejected.append({"alert_id": alert_id, "reason": "alert_not_delivered_to_ui_yet"})
                continue

            if not entry.get("rendered_in_ui"):
                entry["rendered_in_ui"] = True
                entry["rendered_in_ui_at_epoch"] = ts
                entry["rendered_surface"] = clean_surface
                entry["notification_delivered"] = True
                if not entry.get("acknowledged"):
                    entry["delivery_status"] = DeliveryStatus.RENDERED_IN_UI.value
                    entry["lifecycle_stage"] = DeliveryStatus.RENDERED_IN_UI.value
                newly_confirmed_ids.append(alert_id)
            confirmed.append(dict(entry))

        return {
            "confirmed": confirmed,
            "newly_confirmed_ids": newly_confirmed_ids,
            "rejected": rejected,
        }

    def acknowledge(self, alert_id: str, *, now_epoch: float | None = None) -> dict[str, Any] | None:
        entry = self._alerts.get(alert_id)
        if not entry:
            return None
        ts = round(float(now_epoch if now_epoch is not None else time.time()), 3)
        entry["acknowledged"] = True
        entry["acknowledged_at_epoch"] = ts
        entry["delivery_status"] = DeliveryStatus.ACKNOWLEDGED.value
        entry["lifecycle_stage"] = DeliveryStatus.ACKNOWLEDGED.value
        return dict(entry)

    def get_alert(self, alert_id: str) -> dict[str, Any] | None:
        entry = self._alerts.get(alert_id)
        return dict(entry) if entry else None

    def list_alerts(self, *, only_unacknowledged: bool = False) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for aid in reversed(self._order):
            item = self._alerts.get(aid)
            if not item:
                continue
            if only_unacknowledged and item.get("acknowledged"):
                continue
            out.append(dict(item))
        return out


class GXHealthMonitor:
    """Monitor de saude operacional sob demanda do GX IA (zero monitoramento continuo)."""

    def __init__(
        self,
        *,
        thresholds: HealthThresholdConfig | None = None,
        audit_ledger: SanitizedAuditLedger | None = None,
        panel_sink: PanelNotificationSink | None = None,
    ) -> None:
        self.thresholds = thresholds or HealthThresholdConfig()
        self.audit_ledger = audit_ledger or SanitizedAuditLedger()
        self.panel_sink = panel_sink
        self._breakers: dict[str, ProviderCircuitBreaker] = {}
        self._active_incidents: dict[str, HealthAlert] = {}
        self._history: list[HealthAlert] = []
        self._failed_alerts: dict[str, HealthAlert] = {}
        self._failed_order: list[str] = []
        self._event_seq = 0
        self.last_evaluated_at_epoch: float | None = None

    def _get_breaker(self, provider_id: str) -> ProviderCircuitBreaker:
        if provider_id not in self._breakers:
            self._breakers[provider_id] = ProviderCircuitBreaker(
                provider_id,
                failure_threshold=self.thresholds.circuit_open_failure_threshold,
                cooldown_seconds=self.thresholds.circuit_recovery_cooldown_seconds,
            )
        return self._breakers[provider_id]

    def _make_alert_id(self, fingerprint: str, now_epoch: float, event_type: str) -> str:
        self._event_seq += 1
        raw = f"{self._event_seq}:{event_type}:{fingerprint}:{now_epoch:.3f}"
        return f"hlth-{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:12]}"

    def _evaluate_findings(self, sample: ProviderHealthSample) -> list[tuple[HealthDimension, str, Severity, str, str, bool]]:
        """Retorna lista de `(dimensao, alert_code, severity, title, message, force_open_cb)`."""
        t = self.thresholds
        findings: list[tuple[HealthDimension, str, Severity, str, str, bool]] = []
        prov = redact_text(sample.provider_id)
        comp = redact_text(sample.component)

        if not sample.available:
            findings.append(
                (
                    HealthDimension.AVAILABILITY,
                    "provider_unavailable",
                    Severity.CRITICAL,
                    f"Provedor indisponivel: {prov}",
                    f"O provedor '{prov}' no componente '{comp}' nao esta disponivel.",
                    True,
                )
            )

        if sample.quota_used_ratio is not None:
            q = float(sample.quota_used_ratio)
            if q >= t.quota_critical_ratio:
                findings.append(
                    (
                        HealthDimension.QUOTA,
                        "quota_exhausted_critical",
                        Severity.CRITICAL,
                        f"Limite critico de cota: {prov}",
                        f"Consumo de cota em {q * 100:.1f}% no componente '{comp}' (limite critico {t.quota_critical_ratio * 100:.0f}%).",
                        True,
                    )
                )
            elif q >= t.quota_warning_ratio:
                findings.append(
                    (
                        HealthDimension.QUOTA,
                        "quota_high_warning",
                        Severity.WARNING,
                        f"Cota elevada: {prov}",
                        f"Consumo de cota em {q * 100:.1f}% no componente '{comp}' (aviso {t.quota_warning_ratio * 100:.0f}%).",
                        False,
                    )
                )

        if sample.latency_ms is not None:
            lat = float(sample.latency_ms)
            if lat >= t.latency_critical_ms:
                findings.append(
                    (
                        HealthDimension.LATENCY,
                        "latency_critical",
                        Severity.CRITICAL,
                        f"Latencia critica: {prov}",
                        f"Latencia medida de {lat:.0f} ms no componente '{comp}' (limite critico {t.latency_critical_ms:.0f} ms).",
                        False,
                    )
                )
            elif lat >= t.latency_warning_ms:
                findings.append(
                    (
                        HealthDimension.LATENCY,
                        "latency_excessive",
                        Severity.WARNING,
                        f"Latencia excessiva: {prov}",
                        f"Latencia medida de {lat:.0f} ms no componente '{comp}' (aviso {t.latency_warning_ms:.0f} ms).",
                        False,
                    )
                )

        err_rate = float(sample.error_rate) if sample.error_rate is not None else 0.0
        err_cnt = int(sample.consecutive_errors)
        if err_cnt >= t.error_count_critical or err_rate >= t.error_rate_critical:
            findings.append(
                (
                    HealthDimension.ERROR_RATE,
                    "recurring_errors_critical",
                    Severity.CRITICAL,
                    f"Erros recorrentes criticos: {prov}",
                    f"{err_cnt} erros consecutivos / taxa {err_rate * 100:.1f}% no componente '{comp}'.",
                    True,
                )
            )
        elif err_cnt >= t.error_count_warning or err_rate >= t.error_rate_warning:
            findings.append(
                (
                    HealthDimension.ERROR_RATE,
                    "recurring_errors_warning",
                    Severity.WARNING,
                    f"Erros recorrentes: {prov}",
                    f"{err_cnt} erros consecutivos / taxa {err_rate * 100:.1f}% no componente '{comp}'.",
                    False,
                )
            )

        if sample.cost_usd is not None:
            cost = float(sample.cost_usd)
            if cost >= t.cost_critical_usd:
                findings.append(
                    (
                        HealthDimension.COST,
                        "cost_critical",
                        Severity.CRITICAL,
                        f"Custo critico: {prov}",
                        f"Custo acumulado de US$ {cost:.2f} no componente '{comp}' (limite critico US$ {t.cost_critical_usd:.2f}).",
                        True,
                    )
                )
            elif cost >= t.cost_warning_usd:
                findings.append(
                    (
                        HealthDimension.COST,
                        "cost_elevated",
                        Severity.WARNING,
                        f"Custo elevado: {prov}",
                        f"Custo acumulado de US$ {cost:.2f} no componente '{comp}' (aviso US$ {t.cost_warning_usd:.2f}).",
                        False,
                    )
                )

        if sample.quality_score is not None:
            qs = float(sample.quality_score)
            if qs <= t.quality_critical_min:
                findings.append(
                    (
                        HealthDimension.QUALITY,
                        "quality_degraded_critical",
                        Severity.CRITICAL,
                        f"Qualidade critica de resposta: {prov}",
                        f"Qualidade avaliada em {qs:.2f} no componente '{comp}' (minimo critico {t.quality_critical_min:.2f}).",
                        False,
                    )
                )
            elif qs <= t.quality_warning_min:
                findings.append(
                    (
                        HealthDimension.QUALITY,
                        "quality_degraded_warning",
                        Severity.WARNING,
                        f"Queda de qualidade: {prov}",
                        f"Qualidade avaliada em {qs:.2f} no componente '{comp}' (aviso {t.quality_warning_min:.2f}).",
                        False,
                    )
                )

        return findings

    def _record_failed(self, alert: HealthAlert) -> None:
        if alert.alert_id not in self._failed_alerts:
            self._failed_order.append(alert.alert_id)
        self._failed_alerts[alert.alert_id] = alert
        while len(self._failed_order) > 200:
            oldest = self._failed_order.pop(0)
            self._failed_alerts.pop(oldest, None)

    def _deliver_to_inbox(self, alert: HealthAlert, sink: PanelNotificationSink | None, *, now_epoch: float) -> None:
        if sink is None:
            alert.delivery_status = DeliveryStatus.DELIVERY_FAILED.value
            alert.lifecycle_stage = DeliveryStatus.DELIVERY_FAILED.value
            alert.inbox_received = False
            alert.notification_delivered = False
            alert.delivery_error = "painel_sink_unavailable"
            self._record_failed(alert)
            return
        try:
            receipt = sink.deliver(alert)
        except Exception as exc:  # noqa: BLE001
            alert.delivery_status = DeliveryStatus.DELIVERY_FAILED.value
            alert.lifecycle_stage = DeliveryStatus.DELIVERY_FAILED.value
            alert.inbox_received = False
            alert.notification_delivered = False
            alert.delivery_error = redact_text(f"delivery_exception: {type(exc).__name__}: {exc}")[:200]
            self._record_failed(alert)
            return

        if not isinstance(receipt, DeliveryReceipt) or not receipt.accepted:
            alert.delivery_status = DeliveryStatus.DELIVERY_FAILED.value
            alert.lifecycle_stage = DeliveryStatus.DELIVERY_FAILED.value
            alert.inbox_received = False
            alert.notification_delivered = False
            alert.delivery_error = redact_text(receipt.error or "panel_rejected_alert")[:200]
            self._record_failed(alert)
            return

        if receipt.alert_id != alert.alert_id or not (receipt.displayed_surface or "").strip():
            alert.delivery_status = DeliveryStatus.DELIVERY_FAILED.value
            alert.lifecycle_stage = DeliveryStatus.DELIVERY_FAILED.value
            alert.inbox_received = False
            alert.notification_delivered = False
            alert.delivery_error = "invalid_delivery_receipt"
            self._record_failed(alert)
            return

        try:
            in_inbox = bool(sink.confirm_visible(alert.alert_id))
        except Exception as exc:  # noqa: BLE001
            alert.delivery_status = DeliveryStatus.DELIVERY_FAILED.value
            alert.lifecycle_stage = DeliveryStatus.DELIVERY_FAILED.value
            alert.inbox_received = False
            alert.notification_delivered = False
            alert.delivery_error = redact_text(f"visibility_check_exception: {type(exc).__name__}")[:200]
            self._record_failed(alert)
            return

        if not in_inbox:
            alert.delivery_status = DeliveryStatus.DELIVERY_FAILED.value
            alert.lifecycle_stage = DeliveryStatus.DELIVERY_FAILED.value
            alert.inbox_received = False
            alert.notification_delivered = False
            alert.delivery_error = "alert_not_confirmed_in_server_inbox"
            self._record_failed(alert)
            return

        # Confirmacao de inbox NAO equivale a exibicao no navegador nem ciencia do fundador.
        alert.inbox_received = True
        alert.inbox_received_at_epoch = round(float(now_epoch), 3)
        alert.delivery_status = DeliveryStatus.RECEIVED_BY_INBOX.value
        alert.lifecycle_stage = DeliveryStatus.RECEIVED_BY_INBOX.value
        alert.delivered_to_ui = False
        alert.rendered_in_ui = False
        alert.notification_delivered = False
        alert.displayed_surface = receipt.displayed_surface
        alert.receipt_id = receipt.receipt_id
        alert.delivery_error = None

    def _sync_duplicate_to_sink(self, alert: HealthAlert, sink: PanelNotificationSink | None) -> None:
        if sink is not None and hasattr(sink, "sync_duplicate"):
            sink.sync_duplicate(alert)  # type: ignore[attr-defined]
        elif alert.alert_id in self._failed_alerts:
            self._failed_alerts[alert.alert_id] = alert

    def evaluate_on_demand(
        self,
        samples: list[ProviderHealthSample],
        *,
        sink: PanelNotificationSink | None = None,
        simulate_delivery_failure: bool = False,
        now_epoch: float | None = None,
    ) -> dict[str, Any]:
        active_sink: PanelNotificationSink | None = (
            _SimulatedFailingSink() if simulate_delivery_failure else (sink if sink is not None else self.panel_sink)
        )
        emitted_alerts: list[HealthAlert] = []
        suppressed_duplicates: list[dict[str, Any]] = []
        recoveries: list[HealthAlert] = []
        inbox_failures: list[str] = []
        pending_ui_render: list[str] = []

        for sample in samples:
            ts = float(
                sample.observed_at_epoch
                if sample.observed_at_epoch is not None
                else (now_epoch if now_epoch is not None else time.time())
            )
            self.last_evaluated_at_epoch = round(ts, 3)
            provider = redact_text(sample.provider_id.strip() or "unknown_provider")
            component = redact_text(sample.component.strip() or "brain_runtime")
            breaker = self._get_breaker(provider)
            findings = self._evaluate_findings(sample)

            if not findings:
                changed = breaker.record_healthy(now_epoch=ts)
                self.audit_ledger.record(
                    event="health_check_ok",
                    provider_id=provider,
                    component=component,
                    severity=Severity.INFO.value,
                    circuit_state=breaker.state.value,
                    fallback_decision=breaker.fallback_decision,
                    summary=f"Verificacao sob demanda saudavel para '{provider}' ({component}).",
                    details={"circuit_transitioned": changed, "note": sample.note},
                    timestamp_epoch=ts,
                )
            else:
                cb_critical = any(f[5] for f in findings)
                cb_failure_count = max(1, int(sample.consecutive_errors)) if sample.consecutive_errors > 0 else 1
                cb_changed = breaker.record_failure(
                    count_delta=cb_failure_count,
                    force_open=cb_critical,
                    reason=findings[0][4],
                    now_epoch=ts,
                )
                if cb_changed:
                    self.audit_ledger.record(
                        event="circuit_breaker_transition",
                        provider_id=provider,
                        component=component,
                        severity=Severity.CRITICAL.value if breaker.state == CircuitState.OPEN else Severity.WARNING.value,
                        circuit_state=breaker.state.value,
                        fallback_decision=breaker.fallback_decision,
                        summary=f"Circuit Breaker de '{provider}' mudou para '{breaker.state.value}'. Decisao: {breaker.fallback_decision}.",
                        timestamp_epoch=ts,
                    )

            active_codes_for_sample = {
                f"{provider}:{component}:{dim.value}:{code}" for dim, code, *_ in findings
            }

            # Recuperacao de incidentes ativos para o mesmo provedor/componente que desapareceram.
            to_recover = [
                fp
                for fp, existing in self._active_incidents.items()
                if existing.provider_id == provider
                and existing.component == component
                and fp not in active_codes_for_sample
            ]
            for fp in to_recover:
                prev = self._active_incidents.pop(fp)
                rec_alert = HealthAlert(
                    alert_id=self._make_alert_id(fp, ts, "recovery"),
                    fingerprint=fp,
                    event_type="recovery",
                    provider_id=provider,
                    component=component,
                    dimension=prev.dimension,
                    alert_code=f"{prev.alert_code}_recovered",
                    severity=Severity.INFO.value,
                    title=f"Recuperacao detectada: {provider}",
                    message=f"A condicao '{prev.alert_code}' no componente '{component}' voltou ao normal.",
                    circuit_state=breaker.state.value,
                    fallback_decision=breaker.fallback_decision,
                    occurrence_count=prev.occurrence_count,
                    first_seen_epoch=prev.first_seen_epoch,
                    last_seen_epoch=ts,
                    metadata={"recovered_alert_id": prev.alert_id},
                )
                self._deliver_to_inbox(rec_alert, active_sink, now_epoch=ts)
                if not rec_alert.inbox_received:
                    inbox_failures.append(rec_alert.alert_id)
                else:
                    pending_ui_render.append(rec_alert.alert_id)
                self._history.append(rec_alert)
                recoveries.append(rec_alert)
                self.audit_ledger.record(
                    event="incident_recovered" if rec_alert.inbox_received else "recovery_delivery_failed",
                    provider_id=provider,
                    component=component,
                    severity=Severity.INFO.value,
                    alert_id=rec_alert.alert_id,
                    circuit_state=breaker.state.value,
                    fallback_decision=breaker.fallback_decision,
                    delivery_status=rec_alert.delivery_status,
                    summary=rec_alert.message,
                    details={"delivery_error": rec_alert.delivery_error},
                    timestamp_epoch=ts,
                )

            # Emissao com deduplicacao por fingerprint (sem ocultar novos incidentes distintos).
            for dim, code, sev, title, msg, _force_open in findings:
                fp = f"{provider}:{component}:{dim.value}:{code}"
                if fp in self._active_incidents:
                    existing = self._active_incidents[fp]
                    existing.occurrence_count += 1
                    existing.last_seen_epoch = ts
                    existing.circuit_state = breaker.state.value
                    existing.fallback_decision = breaker.fallback_decision
                    self._sync_duplicate_to_sink(existing, active_sink)
                    suppressed_duplicates.append(
                        {
                            "fingerprint": fp,
                            "alert_id": existing.alert_id,
                            "occurrence_count": existing.occurrence_count,
                            "delivery_status": DeliveryStatus.SUPPRESSED_DUPLICATE.value,
                        }
                    )
                    self.audit_ledger.record(
                        event="alert_deduplicated",
                        provider_id=provider,
                        component=component,
                        severity=sev.value,
                        alert_id=existing.alert_id,
                        circuit_state=breaker.state.value,
                        fallback_decision=breaker.fallback_decision,
                        delivery_status=DeliveryStatus.SUPPRESSED_DUPLICATE.value,
                        summary=f"Alerta duplicado suprimido ({existing.occurrence_count} ocorrencias): {code}.",
                        timestamp_epoch=ts,
                    )
                    continue

                alert = HealthAlert(
                    alert_id=self._make_alert_id(fp, ts, "incident"),
                    fingerprint=fp,
                    event_type="incident",
                    provider_id=provider,
                    component=component,
                    dimension=dim.value,
                    alert_code=code,
                    severity=sev.value,
                    title=redact_text(title)[:140],
                    message=redact_text(f"{msg} {sample.note}".strip())[:400],
                    circuit_state=breaker.state.value,
                    fallback_decision=breaker.fallback_decision,
                    occurrence_count=1,
                    first_seen_epoch=ts,
                    last_seen_epoch=ts,
                    metadata={
                        "latency_ms": sample.latency_ms,
                        "quota_used_ratio": sample.quota_used_ratio,
                        "consecutive_errors": sample.consecutive_errors,
                        "error_rate": sample.error_rate,
                        "cost_usd": sample.cost_usd,
                        "quality_score": sample.quality_score,
                    },
                )
                self._deliver_to_inbox(alert, active_sink, now_epoch=ts)
                if not alert.inbox_received:
                    inbox_failures.append(alert.alert_id)
                else:
                    pending_ui_render.append(alert.alert_id)
                self._active_incidents[fp] = alert
                self._history.append(alert)
                emitted_alerts.append(alert)
                self.audit_ledger.record(
                    event="alert_received_by_inbox" if alert.inbox_received else "alert_delivery_failed",
                    provider_id=provider,
                    component=component,
                    severity=sev.value,
                    alert_id=alert.alert_id,
                    circuit_state=breaker.state.value,
                    fallback_decision=breaker.fallback_decision,
                    delivery_status=alert.delivery_status,
                    summary=alert.title,
                    details={
                        "dimension": dim.value,
                        "alert_code": code,
                        "inbox_received": alert.inbox_received,
                        "notification_delivered": alert.notification_delivered,
                        "delivery_error": alert.delivery_error,
                        "displayed_surface": alert.displayed_surface,
                    },
                    timestamp_epoch=ts,
                )

        return {
            "ok": True,
            "mode": "on_demand_in_memory",
            "continuous_monitoring": False,
            "auto_provider_switch": False,
            "samples_evaluated": len(samples),
            "alerts_emitted": [a.to_dict() for a in emitted_alerts],
            "recoveries": [r.to_dict() for r in recoveries],
            "suppressed_duplicates": suppressed_duplicates,
            "delivery_failures": inbox_failures,
            "pending_ui_render": pending_ui_render,
            "all_inbox_received": len(inbox_failures) == 0,
            # Enquanto o componente visual nao confirmar renderizacao no DOM, nao ha entrega final ao usuario.
            "all_notifications_delivered": False,
            "active_incidents_count": len(self._active_incidents),
            "circuit_breakers": {pid: cb.snapshot().to_dict() for pid, cb in self._breakers.items()},
            "audit_entries": [e.to_dict() for e in self.audit_ledger.entries(limit=50)],
        }

    def mark_delivered_to_ui(self, *, now_epoch: float | None = None) -> list[str]:
        if not isinstance(self.panel_sink, SovereignPanelInbox):
            return []
        ts = round(float(now_epoch if now_epoch is not None else time.time()), 3)
        transitioned = self.panel_sink.mark_delivered_to_ui(now_epoch=ts)
        for aid in transitioned:
            rec = self.panel_sink.get_alert(aid)
            if rec:
                self.audit_ledger.record(
                    event="alert_delivered_to_ui",
                    provider_id=str(rec.get("provider_id", "unknown")),
                    component=str(rec.get("component", "unknown")),
                    severity=str(rec.get("severity", "info")),
                    alert_id=aid,
                    circuit_state=str(rec.get("circuit_state") or ""),
                    fallback_decision=str(rec.get("fallback_decision") or ""),
                    delivery_status=DeliveryStatus.DELIVERED_TO_UI.value,
                    summary=f"Alerta entregue a interface autenticada: {rec.get('title', aid)}.",
                    timestamp_epoch=ts,
                )
        return transitioned

    def confirm_rendered_in_ui(
        self,
        confirmations: list[dict[str, Any]],
        *,
        surface: str | None = None,
        now_epoch: float | None = None,
    ) -> dict[str, Any]:
        if not isinstance(self.panel_sink, SovereignPanelInbox):
            return {"ok": False, "error_code": "inbox_unavailable", "confirmed": [], "rejected": []}
        ts = round(float(now_epoch if now_epoch is not None else time.time()), 3)
        result = self.panel_sink.confirm_rendered(confirmations, surface=surface, now_epoch=ts)
        for aid in result["newly_confirmed_ids"]:
            rec = self.panel_sink.get_alert(aid)
            if rec:
                self.audit_ledger.record(
                    event="alert_rendered_in_ui",
                    provider_id=str(rec.get("provider_id", "unknown")),
                    component=str(rec.get("component", "unknown")),
                    severity=str(rec.get("severity", "info")),
                    alert_id=aid,
                    circuit_state=str(rec.get("circuit_state") or ""),
                    fallback_decision=str(rec.get("fallback_decision") or ""),
                    delivery_status=DeliveryStatus.RENDERED_IN_UI.value,
                    summary=f"Renderizacao confirmada no componente visual ({rec.get('rendered_surface')}): {rec.get('title', aid)}.",
                    details={"receipt_id": rec.get("receipt_id")},
                    timestamp_epoch=ts,
                )
        return {
            "ok": True,
            "confirmed_count": len(result["confirmed"]),
            "newly_confirmed_ids": result["newly_confirmed_ids"],
            "confirmed": result["confirmed"],
            "rejected": result["rejected"],
            **self._counts_summary(),
        }

    def acknowledge_alert(self, alert_id: str, *, now_epoch: float | None = None) -> dict[str, Any] | None:
        if not isinstance(self.panel_sink, SovereignPanelInbox):
            return None
        ts = round(float(now_epoch if now_epoch is not None else time.time()), 3)
        entry = self.panel_sink.acknowledge(alert_id, now_epoch=ts)
        if entry:
            self.audit_ledger.record(
                event="alert_acknowledged",
                provider_id=str(entry.get("provider_id", "unknown")),
                component=str(entry.get("component", "unknown")),
                severity=str(entry.get("severity", "info")),
                alert_id=alert_id,
                circuit_state=str(entry.get("circuit_state") or ""),
                fallback_decision=str(entry.get("fallback_decision") or ""),
                delivery_status=DeliveryStatus.ACKNOWLEDGED.value,
                summary=f"Fundador deu ciencia ao alerta: {entry.get('title', alert_id)}.",
                timestamp_epoch=ts,
            )
            return entry
        failed = self._failed_alerts.get(alert_id)
        if failed:
            failed.acknowledged = True
            failed.acknowledged_at_epoch = ts
            self.audit_ledger.record(
                event="alert_acknowledged",
                provider_id=failed.provider_id,
                component=failed.component,
                severity=failed.severity,
                alert_id=alert_id,
                circuit_state=failed.circuit_state,
                fallback_decision=failed.fallback_decision,
                delivery_status=failed.delivery_status,
                summary=f"Fundador deu ciencia ao alerta com falha de entrega: {failed.title}.",
                timestamp_epoch=ts,
            )
            return failed.to_dict()
        return None

    def _combined_alerts(self) -> list[dict[str, Any]]:
        inbox_items = self.panel_sink.list_alerts() if isinstance(self.panel_sink, SovereignPanelInbox) else []
        failed_items = [
            redact_mapping(self._failed_alerts[aid].to_dict())
            for aid in reversed(self._failed_order)
            if aid in self._failed_alerts
        ]
        combined = inbox_items + failed_items
        combined.sort(key=lambda item: float(item.get("last_seen_epoch") or 0.0), reverse=True)
        return combined

    def _counts_summary(self) -> dict[str, int]:
        alerts = self._combined_alerts()
        return {
            "unacknowledged_count": sum(1 for a in alerts if not a.get("acknowledged")),
            "inbox_received_count": sum(1 for a in alerts if a.get("inbox_received")),
            "delivered_to_ui_count": sum(1 for a in alerts if a.get("delivered_to_ui")),
            "rendered_in_ui_count": sum(1 for a in alerts if a.get("rendered_in_ui")),
            "render_pending_count": sum(1 for a in alerts if a.get("inbox_received") and not a.get("rendered_in_ui")),
            "delivery_failed_count": sum(1 for a in alerts if a.get("delivery_status") == DeliveryStatus.DELIVERY_FAILED.value),
        }

    def overview(self) -> dict[str, Any]:
        surface = (
            self.panel_sink.surface_name
            if isinstance(self.panel_sink, SovereignPanelInbox)
            else "painel_soberano_saude"
        )
        return {
            "ok": True,
            "mode": "on_demand_in_memory",
            "continuous_monitoring": False,
            "auto_provider_switch": False,
            "persistence": "in_memory_session_only",
            "panel_surface": surface,
            "last_evaluated_at_epoch": self.last_evaluated_at_epoch,
            **self._counts_summary(),
            "alerts": self._combined_alerts(),
            "active_incidents_count": len(self._active_incidents),
            "history_count": len(self._history),
            "circuit_breakers": {pid: cb.snapshot().to_dict() for pid, cb in self._breakers.items()},
            "audit_entries": [e.to_dict() for e in self.audit_ledger.entries(limit=100)],
        }

    def snapshot(self) -> dict[str, Any]:
        return {
            "mode": "on_demand_in_memory",
            "continuous_monitoring": False,
            "auto_provider_switch": False,
            "active_incidents": [a.to_dict() for a in self._active_incidents.values()],
            "active_incidents_count": len(self._active_incidents),
            "history_count": len(self._history),
            "circuit_breakers": {pid: cb.snapshot().to_dict() for pid, cb in self._breakers.items()},
            "audit_entries": [e.to_dict() for e in self.audit_ledger.entries(limit=100)],
        }
