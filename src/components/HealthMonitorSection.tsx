import { useCallback, useEffect, useState } from 'react';
import { Activity, AlertTriangle, CheckCircle2, RefreshCw, ShieldAlert } from 'lucide-react';
import { AuthGateCard, type AuthStatus } from './AuthGateCard';

interface HealthAlertItem {
  alert_id: string;
  event_type: string;
  provider_id: string;
  component: string;
  dimension: string;
  alert_code: string;
  severity: 'info' | 'warning' | 'critical' | string;
  title: string;
  message: string;
  circuit_state: string;
  fallback_decision: string;
  occurrence_count: number;
  delivery_status: string;
  notification_delivered: boolean;
  displayed_surface: string | null;
  receipt_id: string | null;
  delivery_error: string | null;
  acknowledged: boolean;
}

interface CircuitBreakerItem {
  provider_id: string;
  state: string;
  consecutive_failures: number;
  last_transition_reason: string;
  fallback_decision: string;
}

interface AuditEntryItem {
  seq: number;
  timestamp_epoch: number;
  event: string;
  provider_id: string;
  component: string;
  severity: string;
  delivery_status: string | null;
  circuit_state: string | null;
  fallback_decision: string | null;
  summary: string;
}

interface HealthOverviewResponse {
  ok: boolean;
  mode: string;
  continuous_monitoring: boolean;
  auto_provider_switch: boolean;
  persistence: string;
  panel_surface: string;
  last_evaluated_at: string | null;
  unacknowledged_count: number;
  alerts: HealthAlertItem[];
  circuit_breakers: Record<string, CircuitBreakerItem>;
  audit_entries: AuditEntryItem[];
}

interface HealthMonitorSectionProps {
  adminToken: string | null;
  authStatus: AuthStatus | null;
  authLoading: boolean;
  onAuthenticated: (token: string, nextStatus: AuthStatus) => void;
  onUnauthorized: () => void;
  onUnackCountChange?: (count: number) => void;
}

const SEVERITY_STYLE: Record<string, { label: string; text: string; border: string; bg: string }> = {
  critical: {
    label: 'Crítico',
    text: 'text-red-800',
    border: 'border-red-200',
    bg: 'bg-red-50/70',
  },
  warning: {
    label: 'Atenção',
    text: 'text-amber-800',
    border: 'border-amber-200',
    bg: 'bg-amber-50/70',
  },
  info: {
    label: 'Informativo',
    text: 'text-slate-700',
    border: 'border-slate-200',
    bg: 'bg-slate-50',
  },
};

export function HealthMonitorSection({
  adminToken,
  authStatus,
  authLoading,
  onAuthenticated,
  onUnauthorized,
  onUnackCountChange,
}: HealthMonitorSectionProps) {
  const [overview, setOverview] = useState<HealthOverviewResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  const authHeaders = useCallback(
    (includeJson = false): Record<string, string> => {
      const h: Record<string, string> = { 'X-Requested-With': 'eda-console' };
      if (adminToken) h.Authorization = `Bearer ${adminToken}`;
      if (includeJson) h['Content-Type'] = 'application/json';
      return h;
    },
    [adminToken],
  );

  const loadOverview = useCallback(async () => {
    if (!adminToken) return;
    setLoading(true);
    try {
      const res = await fetch('/api/health-monitor/overview', { headers: authHeaders() });
      if (res.status === 401) {
        onUnauthorized();
        return;
      }
      if (res.ok) {
        const data = (await res.json()) as HealthOverviewResponse;
        setOverview(data);
        onUnackCountChange?.(data.unacknowledged_count ?? 0);
      }
    } finally {
      setLoading(false);
    }
  }, [adminToken, authHeaders, onUnauthorized, onUnackCountChange]);

  useEffect(() => {
    if (adminToken) {
      void loadOverview();
    }
  }, [adminToken, loadOverview]);

  if (!adminToken) {
    return (
      <AuthGateCard
        authStatus={authStatus}
        loading={authLoading}
        contextTitle="Entrar para acessar o GX IA Health Monitor"
        onAuthenticated={onAuthenticated}
      />
    );
  }

  const runSimulation = async (payload: Record<string, unknown>, label: string) => {
    setBusy(true);
    setFeedback(null);
    try {
      const res = await fetch('/api/health-monitor/evaluate', {
        method: 'POST',
        headers: authHeaders(true),
        body: JSON.stringify(payload),
      });
      if (res.status === 401) {
        onUnauthorized();
        return;
      }
      const data = await res.json();
      if (!res.ok || data.ok === false) {
        setFeedback(`Falha na avaliação (${label}): ${data.message || 'erro desconhecido'}.`);
      } else {
        const emitted = Array.isArray(data.alerts_emitted) ? data.alerts_emitted.length : 0;
        const failed = Array.isArray(data.delivery_failures) ? data.delivery_failures.length : 0;
        setFeedback(
          failed > 0
            ? `${label}: ${emitted} evento(s) gerado(s), ${failed} falha(s) de entrega (não declarado como entregue).`
            : `${label}: ${emitted} aviso(s) entregue(s) e confirmado(s) no Painel Soberano.`,
        );
      }
      await loadOverview();
    } finally {
      setBusy(false);
    }
  };

  const handleAcknowledge = async (alertId: string) => {
    const res = await fetch('/api/health-monitor/acknowledge', {
      method: 'POST',
      headers: authHeaders(true),
      body: JSON.stringify({ alert_id: alertId }),
    });
    if (res.status === 401) {
      onUnauthorized();
      return;
    }
    if (res.ok) {
      await loadOverview();
    }
  };

  const alerts = overview?.alerts ?? [];
  const breakers = Object.values(overview?.circuit_breakers ?? {});
  const entries = overview?.audit_entries ?? [];

  return (
    <div className="space-y-8">
      <section className="flex flex-col lg:flex-row lg:items-end lg:justify-between gap-6 pb-6 border-b border-slate-200">
        <div className="space-y-2 max-w-2xl">
          <p className="text-xs font-medium text-slate-500">
            GX IA Health Monitor · Sob demanda · Somente memória de sessão · Zero troca automática de provedor
          </p>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-slate-900">
            Saúde Operacional e Avisos ao Fundador
          </h1>
          <p className="text-sm leading-relaxed text-slate-600">
            Avalia disponibilidade, cota, latência, erros recorrentes, custo e qualidade sob demanda.
            Um aviso só é marcado como entregue após confirmação de leitura no inbox do Painel Soberano.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadOverview()}
          disabled={loading}
          className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-md hover:bg-slate-50 disabled:opacity-50 cursor-pointer shrink-0"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          Atualizar painel
        </button>
      </section>

      <section className="bg-white border border-slate-200 rounded-md p-5 space-y-3">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <h2 className="text-sm font-semibold text-slate-900">
            Verificações simuladas sob demanda (reproduzíveis, sem chamadas externas)
          </h2>
          <span className="text-[11px] font-mono text-slate-500">
            Superfície: {overview?.panel_surface ?? 'painel_soberano_saude'}
          </span>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void runSimulation(
                {
                  provider_id: 'ollama/qwen3-1.7b-32k',
                  component: 'brain_runtime',
                  available: true,
                  quota_used_ratio: 0.2,
                  latency_ms: 450,
                  consecutive_errors: 0,
                  error_rate: 0,
                  cost_usd: 0,
                  quality_score: 0.9,
                },
                'Provedor saudável',
              )
            }
            className="px-3 py-1.5 text-xs font-medium text-slate-700 bg-slate-50 border border-slate-200 rounded-md hover:bg-slate-100 disabled:opacity-50 cursor-pointer"
          >
            Simular saudável
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void runSimulation(
                {
                  provider_id: 'external_llm_sim',
                  component: 'brain_runtime',
                  available: false,
                  consecutive_errors: 3,
                  latency_ms: 6200,
                },
                'Indisponibilidade + latência crítica',
              )
            }
            className="px-3 py-1.5 text-xs font-medium text-white bg-[#0f4c5c] rounded-md hover:bg-[#0a3642] disabled:opacity-50 cursor-pointer"
          >
            Simular indisponibilidade
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void runSimulation(
                {
                  provider_id: 'external_llm_sim',
                  component: 'gateway',
                  available: true,
                  quota_used_ratio: 0.96,
                  cost_usd: 11.2,
                  quality_score: 0.45,
                },
                'Cota/custo/qualidade críticos',
              )
            }
            className="px-3 py-1.5 text-xs font-medium text-slate-700 bg-slate-50 border border-slate-200 rounded-md hover:bg-slate-100 disabled:opacity-50 cursor-pointer"
          >
            Simular cota/custo/qualidade
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void runSimulation(
                {
                  provider_id: 'external_llm_sim',
                  component: 'gateway',
                  available: false,
                  simulate_delivery_failure: true,
                },
                'Falha na entrega ao Painel',
              )
            }
            className="px-3 py-1.5 text-xs font-medium text-red-700 bg-red-50 border border-red-200 rounded-md hover:bg-red-100 disabled:opacity-50 cursor-pointer"
          >
            Simular falha de entrega
          </button>
        </div>
        {feedback && (
          <p className="text-xs text-slate-700 bg-slate-50 border border-slate-200 rounded-md p-2.5">
            {feedback}
          </p>
        )}
      </section>

      <section className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <ShieldAlert className="w-4 h-4 text-[#0f4c5c]" />
            <h2 className="text-base font-semibold text-slate-900">
              Avisos exibidos no Painel Soberano ({alerts.length})
            </h2>
          </div>
          <span className="text-xs text-slate-500 tabular-nums">
            Pendentes de ciência: {overview?.unacknowledged_count ?? 0}
          </span>
        </div>

        {alerts.length === 0 ? (
          <div className="bg-white border border-slate-200 rounded-md p-6 text-xs text-slate-500 flex items-center gap-2">
            <Activity className="w-4 h-4 text-slate-400 shrink-0" />
            <span>
              Nenhum aviso ativo nesta sessão. O monitoramento é estritamente sob demanda (zero alertas fabricados na inicialização).
            </span>
          </div>
        ) : (
          <div className="space-y-3">
            {alerts.map((alert) => {
              const sev = SEVERITY_STYLE[alert.severity] ?? SEVERITY_STYLE.info;
              return (
                <article
                  key={alert.alert_id}
                  data-testid="sovereign-health-alert"
                  className={`border rounded-md p-4 space-y-2 ${sev.border} ${sev.bg}`}
                >
                  <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-2">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2 text-xs font-semibold">
                        <AlertTriangle className={`w-3.5 h-3.5 ${sev.text}`} />
                        <span className={sev.text}>{sev.label}</span>
                        <span className="text-slate-900">{alert.title}</span>
                      </div>
                      <p className="text-xs text-slate-700 leading-relaxed">{alert.message}</p>
                    </div>
                    {!alert.acknowledged ? (
                      <button
                        type="button"
                        onClick={() => void handleAcknowledge(alert.alert_id)}
                        className="px-2.5 py-1 text-xs font-medium text-slate-700 bg-white border border-slate-300 rounded hover:bg-slate-50 cursor-pointer shrink-0"
                      >
                        Dar ciência
                      </button>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-[11px] font-medium text-emerald-700 shrink-0">
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        Ciente
                      </span>
                    )}
                  </div>
                  <div className="text-[11px] font-mono text-slate-600 flex flex-wrap gap-x-4 gap-y-1">
                    <span>componente={alert.component}</span>
                    <span>dimensão={alert.dimension}</span>
                    <span>cb={alert.circuit_state}</span>
                    <span>fallback={alert.fallback_decision}</span>
                    <span>
                      entrega={alert.notification_delivered ? `confirmado (${alert.receipt_id})` : `falha (${alert.delivery_error || 'não entregue'})`}
                    </span>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white border border-slate-200 rounded-md overflow-hidden">
          <div className="p-4 border-b border-slate-200">
            <h2 className="text-sm font-semibold text-slate-900">Circuit Breakers (sessão)</h2>
          </div>
          {breakers.length === 0 ? (
            <p className="p-4 text-xs text-slate-500">Nenhum provedor avaliado ainda.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-200 text-slate-600">
                    <th className="py-2 px-3 font-medium">Provedor</th>
                    <th className="py-2 px-3 font-medium">Estado</th>
                    <th className="py-2 px-3 font-medium">Decisão fallback</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {breakers.map((cb) => (
                    <tr key={cb.provider_id}>
                      <td className="py-2 px-3 font-mono text-slate-900">{cb.provider_id}</td>
                      <td className="py-2 px-3 font-medium text-slate-700">{cb.state}</td>
                      <td className="py-2 px-3 font-mono text-slate-600">{cb.fallback_decision}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="bg-white border border-slate-200 rounded-md overflow-hidden">
          <div className="p-4 border-b border-slate-200">
            <h2 className="text-sm font-semibold text-slate-900">Audit Ledger sanitizado (em memória)</h2>
          </div>
          {entries.length === 0 ? (
            <p className="p-4 text-xs text-slate-500">Nenhum evento registrado ainda.</p>
          ) : (
            <div className="max-h-[260px] overflow-y-auto divide-y divide-slate-100 text-xs">
              {[...entries].reverse().map((ev, idx) => (
                <div key={`${ev.seq}-${idx}`} className="p-3 space-y-0.5">
                  <div className="flex items-center justify-between gap-2 font-mono text-[11px] text-slate-500">
                    <span>{ev.event} · {ev.provider_id}</span>
                    <span>{ev.severity}</span>
                  </div>
                  <p className="text-slate-700">{ev.summary}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
