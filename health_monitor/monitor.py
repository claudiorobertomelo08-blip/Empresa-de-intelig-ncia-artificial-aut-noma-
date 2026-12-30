"""Motor sob demanda do GX IA Health Monitor.

Garantias:
- Estritamente sob demanda: ZERO threads de fundo, ZERO cron/polling autonomo.
- Zero persistencia nao aprovada (somente memoria de sessao).
- Zero troca real de provedores, zero chamadas de rede, zero custos.
- Entrega ao Painel Soberano SO e considerada bem-sucedida apos recibo valido
  E confirmacao de visibilidade no componente de exibicao.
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
                self.state = CircuitState.HALF_OPEN
                self.last_transition_reason = "cooldown concluido; recuperacao observada em sondagem sob demanda"
                self.state = CircuitState.CLOSED
                self.consecutive_failures = 0
                self.opened_at_epoch = None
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
    """Caixa de avisos em memoria do Painel Soberano com confirmacao explicita de exibicao."""

    def __init__(self, *, surface_name: str = "painel_soberano_saude") -> None:
        self.surface_name = surface_name
        self._alerts: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []
        self._receipt_seq = 0

    def deliver(self, alert: HealthAlert) -> DeliveryReceipt:
        self._receipt_seq += 1
        receipt_id = f"pnl-{self._receipt_seq:05d}"
        sanitized = redact_mapping(alert.to_dict())
        sanitized["delivery_status"] = DeliveryStatus.DELIVERED_TO_PANEL.value
        sanitized["notification_delivered"] = True
        sanitized["displayed_surface"] = self.surface_name
        sanitized["receipt_id"] = receipt_id
        sanitized["delivery_error"] = None
        if alert.alert_id not in self._alerts:
            self._order.append(alert.alert_id)
        self._alerts[alert.alert_id] = sanitized
        return DeliveryReceipt(
            alert_id=alert.alert_id,
            accepted=True,
            displayed_surface=self.surface_name,
            receipt_id=receipt_id,
            error=None,
        )

    def confirm_visible(self, alert_id: str) -> bool:
        entry = self._alerts.get(alert_id)
        return bool(entry and entry.get("displayed_surface") == self.surface_name)

    def acknowledge(self, alert_id: str, *, now_epoch: float | None = None) -> dict[str, Any] | None:
        entry = self._alerts.get(alert_id)
        if not entry:
            return None
        entry["acknowledged"] = True
        entry["acknowledged_at_epoch"] = round(float(now_epoch if now_epoch is not None else time.time()), 3)
        return dict(entry)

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
        self._event_seq = 0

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

    def _deliver_and_verify(self, alert: HealthAlert, sink: PanelNotificationSink | None) -> None:
        if sink is None:
            alert.delivery_status = DeliveryStatus.DELIVERY_FAILED.value
            alert.notification_delivered = False
            alert.delivery_error = "painel_sink_unavailable"
            return
        try:
            receipt = sink.deliver(alert)
        except Exception as exc:  # noqa: BLE001
            alert.delivery_status = DeliveryStatus.DELIVERY_FAILED.value
            alert.notification_delivered = False
            alert.delivery_error = redact_text(f"delivery_exception: {type(exc).__name__}: {exc}")[:200]
            return

        if not isinstance(receipt, DeliveryReceipt) or not receipt.accepted:
            alert.delivery_status = DeliveryStatus.DELIVERY_FAILED.value
            alert.notification_delivered = False
            alert.delivery_error = redact_text(receipt.error or "panel_rejected_alert")[:200]
            return

        if receipt.alert_id != alert.alert_id or not (receipt.displayed_surface or "").strip():
            alert.delivery_status = DeliveryStatus.DELIVERY_FAILED.value
            alert.notification_delivered = False
            alert.delivery_error = "invalid_delivery_receipt"
            return

        try:
            visible = bool(sink.confirm_visible(alert.alert_id))
        except Exception as exc:  # noqa: BLE001
            alert.delivery_status = DeliveryStatus.DELIVERY_FAILED.value
            alert.notification_delivered = False
            alert.delivery_error = redact_text(f"visibility_check_exception: {type(exc).__name__}")[:200]
            return

        if not visible:
            alert.delivery_status = DeliveryStatus.DELIVERY_FAILED.value
            alert.notification_delivered = False
            alert.delivery_error = "alert_not_confirmed_visible_in_panel"
            return

        alert.delivery_status = DeliveryStatus.DELIVERED_TO_PANEL.value
        alert.notification_delivered = True
        alert.displayed_surface = receipt.displayed_surface
        alert.receipt_id = receipt.receipt_id
        alert.delivery_error = None

    def evaluate_on_demand(
        self,
        samples: list[ProviderHealthSample],
        *,
        sink: PanelNotificationSink | None = None,
        now_epoch: float | None = None,
    ) -> dict[str, Any]:
        active_sink = sink if sink is not None else self.panel_sink
        emitted_alerts: list[HealthAlert] = []
        suppressed_duplicates: list[dict[str, Any]] = []
        recoveries: list[HealthAlert] = []
        delivery_failures: list[str] = []

        for sample in samples:
            ts = float(sample.observed_at_epoch if sample.observed_at_epoch is not None else (now_epoch if now_epoch is not None else time.time()))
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

            # Recuperacao de incidentes ativos para o mesmo provedor/componente que sumiram.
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
                self._deliver_and_verify(rec_alert, active_sink)
                if not rec_alert.notification_delivered:
                    delivery_failures.append(rec_alert.alert_id)
                self._history.append(rec_alert)
                recoveries.append(rec_alert)
                self.audit_ledger.record(
                    event="incident_recovered",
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

            # Emissao com deduplicacao por fingerprint (sem ocultar novos incidentes).
            for dim, code, sev, title, msg, _force_open in findings:
                fp = f"{provider}:{component}:{dim.value}:{code}"
                if fp in self._active_incidents:
                    existing = self._active_incidents[fp]
                    existing.occurrence_count += 1
                    existing.last_seen_epoch = ts
                    existing.circuit_state = breaker.state.value
                    existing.fallback_decision = breaker.fallback_decision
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
                self._deliver_and_verify(alert, active_sink)
                if not alert.notification_delivered:
                    delivery_failures.append(alert.alert_id)
                self._active_incidents[fp] = alert
                self._history.append(alert)
                emitted_alerts.append(alert)
                self.audit_ledger.record(
                    event="alert_emitted" if alert.notification_delivered else "alert_delivery_failed",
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
            "delivery_failures": delivery_failures,
            "all_notifications_delivered": len(delivery_failures) == 0,
            "active_incidents_count": len(self._active_incidents),
            "circuit_breakers": {pid: cb.snapshot().to_dict() for pid, cb in self._breakers.items()},
            "audit_entries": [e.to_dict() for e in self.audit_ledger.entries(limit=50)],
        }

    def snapshot(self) -> dict[str, Any]:
        return {
            "mode": "on_demand_in_memory",
            "continuous_monitoring": False,
            "auto_provider_switch": False,
            "active_incidents": [a.to_dict() for a in self._active_incidents.values()],
            "history_count": len(self._history),
            "circuit_breakers": {pid: cb.snapshot().to_dict() for pid, cb in self._breakers.items()},
            "audit_entries": [e.to_dict() for e in self.audit_ledger.entries(limit=50)],
        }
