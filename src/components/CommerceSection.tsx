import { useCallback, useEffect, useState } from 'react';
import { RefreshCw, ShieldAlert, Lock, LogOut } from 'lucide-react';
import { AuthGateCard, type AuthStatus } from './AuthGateCard';

interface ConnectorStatus {
  network: string;
  display_name: string;
  auth_scheme: string;
  api_base_url: string;
  env_vars_required: string[];
  env_vars_present: string[];
  env_vars_missing: string[];
  configured: boolean;
  live_verified: boolean;
  status: string;
  notes: string;
}

interface GatePolicy {
  gate_id: string;
  title: string;
  scope: string;
  status: string;
  allows_execution: boolean;
  required_authority: string;
}

interface OfferRecord {
  offer_id: string;
  network: string;
  title: string;
  category: string;
  price_brl: number;
  commission_rate_pct: number;
  cookie_days: number;
  refund_risk_pct: number;
  demand_signal: number;
  score: number;
  score_tier: string;
  score_breakdown: {
    estimated_commission_brl: number;
    formula: string;
  };
}

interface DraftRecord {
  draft_id: string;
  offer_id: string;
  channel: string;
  headline: string;
  status: string;
  gate_required: string;
}

interface CampaignRecord {
  campaign_id: string;
  offer_id: string;
  name: string;
  channel: string;
  planned_budget_brl: number;
  status: string;
  gates_required: string[];
}

interface TrackingEvent {
  event_id: string;
  idempotency_key: string;
  event_type: string;
  network: string;
  amount_brl: number;
  recorded_source: string;
  created_at_utc: string;
}

interface CommerceOverview {
  storage_backend: string;
  durable_production_backend_ready: boolean;
  simulated_revenue_enabled: boolean;
  connectors: ConnectorStatus[];
  gates: GatePolicy[];
  offers: OfferRecord[];
  drafts: DraftRecord[];
  campaigns: CampaignRecord[];
  events: TrackingEvent[];
  analytics: {
    clicks: number;
    sales: number;
    refund_count: number;
    conversion_rate_pct: number;
    gross_sales_brl: number;
    gross_commissions_brl: number;
    refunds_brl: number;
    net_commissions_brl: number;
    has_real_transactions: boolean;
    recommendations: string[];
  };
  total_planned_budget_brl: number;
}

interface CommerceSectionProps {
  adminToken: string | null;
  authStatus: AuthStatus | null;
  authLoading: boolean;
  onAuthenticated: (token: string, nextStatus: AuthStatus) => void;
  onUnauthorized: () => void;
  onLogout: () => void;
}

function formatBrl(value: number): string {
  return value.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
}

export function CommerceSection({
  adminToken,
  authStatus,
  authLoading,
  onAuthenticated,
  onUnauthorized,
  onLogout,
}: CommerceSectionProps) {
  const [data, setData] = useState<CommerceOverview | null>(null);
  const [loading, setLoading] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [gateResult, setGateResult] = useState<string | null>(null);

  const [offerTitle, setOfferTitle] = useState('');
  const [offerNetwork, setOfferNetwork] = useState('hotmart');
  const [offerPrice, setOfferPrice] = useState('197');
  const [offerComm, setOfferComm] = useState('30');
  const [offerCookie, setOfferCookie] = useState('60');
  const [offerRefund, setOfferRefund] = useState('10');
  const [offerDemand, setOfferDemand] = useState('65');

  const [draftOfferId, setDraftOfferId] = useState('');
  const [draftHeadline, setDraftHeadline] = useState('');
  const [draftBody, setDraftBody] = useState('');

  const [campOfferId, setCampOfferId] = useState('');
  const [campName, setCampName] = useState('');
  const [campChannel, setCampChannel] = useState('blog');
  const [campBudget, setCampBudget] = useState('0');

  const [evtType, setEvtType] = useState('click');
  const [evtNetwork, setEvtNetwork] = useState('hotmart');
  const [evtAmount, setEvtAmount] = useState('0');
  const [evtIdemKey, setEvtIdemKey] = useState('');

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
      const res = await fetch('/api/commerce/overview', { headers: authHeaders() });
      if (res.status === 401) {
        onUnauthorized();
        return;
      }
      if (res.ok) {
        const json = (await res.json()) as CommerceOverview;
        setData(json);
        if (json.offers.length > 0) {
          setDraftOfferId((prev) => prev || json.offers[0].offer_id);
          setCampOfferId((prev) => prev || json.offers[0].offer_id);
        }
      }
    } finally {
      setLoading(false);
    }
  }, [adminToken, authHeaders, onUnauthorized]);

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
        contextTitle="Entrar para acessar Operações Comerciais"
        onAuthenticated={onAuthenticated}
      />
    );
  }

  const postJson = async (url: string, body: Record<string, unknown>, successMsg: string) => {
    setFeedback(null);
    const res = await fetch(url, {
      method: 'POST',
      headers: authHeaders(true),
      body: JSON.stringify(body),
    });
    if (res.status === 401) {
      onUnauthorized();
      return false;
    }
    const json = await res.json();
    if (!res.ok || json.ok === false) {
      setFeedback(json.message || 'Operação recusada.');
      return false;
    }
    setFeedback(successMsg);
    await loadOverview();
    return true;
  };

  const testGate = async (gateId: string) => {
    setGateResult(null);
    const res = await fetch(`/api/commerce/gates/${encodeURIComponent(gateId)}/attempt`, {
      method: 'POST',
      headers: authHeaders(true),
      body: JSON.stringify({ action: `verify_gate_${gateId.toLowerCase()}` }),
    });
    if (res.status === 401) {
      onUnauthorized();
      return;
    }
    const json = await res.json();
    setGateResult(`HTTP ${res.status} · ${json.message || 'Bloqueado (fail-closed).'}`);
  };

  const analytics = data?.analytics;

  return (
    <div className="space-y-8">
      <section className="flex flex-col lg:flex-row lg:items-end lg:justify-between gap-6 pb-6 border-b border-slate-200">
        <div className="space-y-2 max-w-2xl">
          <p className="text-xs font-medium text-slate-500">
            SQLiteCommerceStore (provisório) · Zero vendas simuladas · Gates W05/W06/W07 bloqueados
          </p>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-slate-900">
            Operações Comerciais e Afiliados
          </h1>
          <p className="text-sm leading-relaxed text-slate-600">
            Fundação modular para pesquisa e scoring explicável de ofertas, rascunhos, campanhas e
            tracking de cliques, vendas, comissões e reembolsos. Publicação, mensagens e mídia paga
            permanecem travadas por fail-closed.
          </p>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => void loadOverview()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-md hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            Atualizar
          </button>
          <button
            type="button"
            onClick={onLogout}
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-600 bg-white border border-slate-200 rounded-md hover:bg-slate-50 cursor-pointer"
          >
            <LogOut className="w-3.5 h-3.5" />
            Sair
          </button>
        </div>
      </section>

      <section className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white border border-slate-200 rounded-md p-5 space-y-1">
          <p className="text-xs font-medium text-slate-500">Cliques registrados</p>
          <p className="text-2xl font-semibold tabular-nums text-slate-900">
            {analytics?.clicks ?? 0}
          </p>
          <p className="text-xs text-slate-500">
            Conversão: {(analytics?.conversion_rate_pct ?? 0).toFixed(2)}%
          </p>
        </div>
        <div className="bg-white border border-slate-200 rounded-md p-5 space-y-1">
          <p className="text-xs font-medium text-slate-500">Vendas registradas</p>
          <p className="text-2xl font-semibold tabular-nums text-slate-900">
            {analytics?.sales ?? 0}
          </p>
          <p className="text-xs text-slate-500 tabular-nums">
            Bruto: {formatBrl(analytics?.gross_sales_brl ?? 0)}
          </p>
        </div>
        <div className="bg-white border border-slate-200 rounded-md p-5 space-y-1">
          <p className="text-xs font-medium text-slate-500">Comissão líquida</p>
          <p className="text-2xl font-semibold tabular-nums text-slate-900">
            {formatBrl(analytics?.net_commissions_brl ?? 0)}
          </p>
          <p className="text-xs text-slate-500 tabular-nums">
            Reembolsos: {formatBrl(analytics?.refunds_brl ?? 0)}
          </p>
        </div>
        <div className="bg-white border border-slate-200 rounded-md p-5 space-y-1">
          <p className="text-xs font-medium text-slate-500">Orçamento planejado</p>
          <p className="text-2xl font-semibold tabular-nums text-slate-900">
            {formatBrl(data?.total_planned_budget_brl ?? 0)}
          </p>
          <p className="text-xs text-slate-500">Gasto real autorizado: R$ 0,00 (W07)</p>
        </div>
      </section>

      {feedback && (
        <p className="text-xs text-slate-800 bg-white border border-slate-200 rounded-md p-3">
          {feedback}
        </p>
      )}

      <section className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white border border-slate-200 rounded-md overflow-hidden">
          <div className="p-5 border-b border-slate-200">
            <h2 className="text-base font-semibold text-slate-900">
              Conectores de afiliação
            </h2>
            <p className="text-xs text-slate-500">
              Nenhuma conta conectada ou credencial criada. Valores de segredo nunca chegam ao navegador.
            </p>
          </div>
          <div className="divide-y divide-slate-100">
            {(data?.connectors ?? []).map((c) => (
              <div key={c.network} className="p-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 text-xs">
                <div className="space-y-0.5">
                  <div className="font-semibold text-slate-900">{c.display_name}</div>
                  <div className="text-slate-500">{c.auth_scheme}</div>
                  <div className="font-mono text-[11px] text-slate-500">
                    Env: {c.env_vars_required.join(', ')}
                  </div>
                </div>
                <span
                  className={`font-medium whitespace-nowrap ${
                    c.configured ? 'text-amber-700' : 'text-slate-600'
                  }`}
                >
                  {c.configured ? 'Env presente (não validado)' : 'Não configurado'}
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="bg-white border border-slate-200 rounded-md overflow-hidden">
          <div className="p-5 border-b border-slate-200 flex items-center gap-2">
            <ShieldAlert className="w-4 h-4 text-[#0f4c5c]" />
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Gates obrigatórios (fail-closed)
              </h2>
              <p className="text-xs text-slate-500">
                Teste a recusa real HTTP 403 antes de autorizar qualquer ação externa.
              </p>
            </div>
          </div>
          <div className="divide-y divide-slate-100">
            {(data?.gates ?? []).map((g) => (
              <div key={g.gate_id} className="p-4 flex items-center justify-between gap-3 text-xs">
                <div className="space-y-0.5">
                  <div className="font-semibold text-slate-900 flex items-center gap-1.5">
                    <Lock className="w-3 h-3 text-slate-500" />
                    {g.gate_id} — {g.title}
                  </div>
                  <p className="text-slate-600">{g.scope}</p>
                </div>
                <button
                  type="button"
                  onClick={() => void testGate(g.gate_id)}
                  className="px-2.5 py-1.5 text-xs font-medium text-slate-700 bg-slate-50 border border-slate-200 rounded-md hover:bg-slate-100 whitespace-nowrap cursor-pointer shrink-0"
                >
                  Testar bloqueio
                </button>
              </div>
            ))}
          </div>
          {gateResult && (
            <div className="p-3 bg-slate-50 border-t border-slate-200 text-xs font-mono text-slate-700">
              {gateResult}
            </div>
          )}
        </div>
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void postJson(
              '/api/commerce/offers',
              {
                network: offerNetwork,
                title: offerTitle,
                price_brl: Number(offerPrice),
                commission_rate_pct: Number(offerComm),
                cookie_days: Number(offerCookie),
                refund_risk_pct: Number(offerRefund),
                demand_signal: Number(offerDemand),
              },
              'Oferta registrada e pontuada com fórmula explicável.',
            ).then((ok) => {
              if (ok) setOfferTitle('');
            });
          }}
          className="bg-white border border-slate-200 rounded-md p-5 space-y-3"
        >
          <h2 className="text-sm font-semibold text-slate-900">1. Pesquisa e scoring de oferta</h2>
          <select
            value={offerNetwork}
            onChange={(e) => setOfferNetwork(e.target.value)}
            className="w-full px-3 py-1.5 text-xs border border-slate-200 rounded-md bg-white"
          >
            <option value="hotmart">Hotmart</option>
            <option value="awin">Awin</option>
            <option value="admitad">Admitad</option>
            <option value="lomadee">Lomadee</option>
            <option value="manual_research">Pesquisa manual</option>
          </select>
          <input
            type="text"
            value={offerTitle}
            onChange={(e) => setOfferTitle(e.target.value)}
            placeholder="Nome da oferta / produto"
            required
            className="w-full px-3 py-1.5 text-xs border border-slate-200 rounded-md"
          />
          <div className="grid grid-cols-2 gap-2 text-xs">
            <label className="space-y-1">
              <span className="text-slate-500">Preço (R$)</span>
              <input
                type="number"
                step="0.01"
                value={offerPrice}
                onChange={(e) => setOfferPrice(e.target.value)}
                className="w-full px-2.5 py-1.5 border border-slate-200 rounded-md tabular-nums"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-500">Comissão (%)</span>
              <input
                type="number"
                step="0.1"
                value={offerComm}
                onChange={(e) => setOfferComm(e.target.value)}
                className="w-full px-2.5 py-1.5 border border-slate-200 rounded-md tabular-nums"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-500">Cookie (dias)</span>
              <input
                type="number"
                value={offerCookie}
                onChange={(e) => setOfferCookie(e.target.value)}
                className="w-full px-2.5 py-1.5 border border-slate-200 rounded-md tabular-nums"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-500">Risco reemb. (%)</span>
              <input
                type="number"
                step="0.1"
                value={offerRefund}
                onChange={(e) => setOfferRefund(e.target.value)}
                className="w-full px-2.5 py-1.5 border border-slate-200 rounded-md tabular-nums"
              />
            </label>
          </div>
          <label className="block space-y-1 text-xs">
            <span className="text-slate-500">Sinal de demanda (0–100)</span>
            <input
              type="number"
              min="0"
              max="100"
              value={offerDemand}
              onChange={(e) => setOfferDemand(e.target.value)}
              className="w-full px-2.5 py-1.5 border border-slate-200 rounded-md tabular-nums"
            />
          </label>
          <button
            type="submit"
            className="w-full px-3 py-2 text-xs font-medium text-white bg-[#0f4c5c] rounded-md hover:bg-[#0a3642] cursor-pointer"
          >
            Cadastrar e pontuar
          </button>
        </form>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            void postJson(
              '/api/commerce/drafts',
              {
                offer_id: draftOfferId,
                channel: 'blog',
                headline: draftHeadline,
                body: draftBody,
              },
              'Rascunho salvo em fila aguardando gate W05 (não publicado).',
            ).then((ok) => {
              if (ok) {
                setDraftHeadline('');
                setDraftBody('');
              }
            });
          }}
          className="bg-white border border-slate-200 rounded-md p-5 space-y-3"
        >
          <h2 className="text-sm font-semibold text-slate-900">2. Rascunho de conteúdo (W05)</h2>
          <select
            value={draftOfferId}
            onChange={(e) => setDraftOfferId(e.target.value)}
            required
            className="w-full px-3 py-1.5 text-xs border border-slate-200 rounded-md bg-white"
          >
            <option value="">Selecione uma oferta...</option>
            {(data?.offers ?? []).map((o) => (
              <option key={o.offer_id} value={o.offer_id}>
                {o.title} (score {o.score})
              </option>
            ))}
          </select>
          <input
            type="text"
            value={draftHeadline}
            onChange={(e) => setDraftHeadline(e.target.value)}
            placeholder="Título do artigo ou criativo"
            required
            className="w-full px-3 py-1.5 text-xs border border-slate-200 rounded-md"
          />
          <textarea
            value={draftBody}
            onChange={(e) => setDraftBody(e.target.value)}
            placeholder="Corpo do rascunho editorial (não será publicado automaticamente)"
            rows={4}
            required
            className="w-full px-3 py-1.5 text-xs border border-slate-200 rounded-md resize-none"
          />
          <button
            type="submit"
            disabled={!draftOfferId}
            className="w-full px-3 py-2 text-xs font-medium text-[#0f4c5c] bg-slate-50 border border-slate-200 rounded-md hover:bg-slate-100 disabled:opacity-50 cursor-pointer"
          >
            Salvar rascunho (aguarda W05)
          </button>
        </form>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            void postJson(
              '/api/commerce/campaigns',
              {
                offer_id: campOfferId,
                name: campName,
                channel: campChannel,
                planned_budget_brl: Number(campBudget),
              },
              'Campanha registrada como planejada e bloqueada pelos gates.',
            ).then((ok) => {
              if (ok) {
                setCampName('');
                setCampBudget('0');
              }
            });
          }}
          className="bg-white border border-slate-200 rounded-md p-5 space-y-3"
        >
          <h2 className="text-sm font-semibold text-slate-900">3. Plano de campanha + tracking</h2>
          <select
            value={campOfferId}
            onChange={(e) => setCampOfferId(e.target.value)}
            required
            className="w-full px-3 py-1.5 text-xs border border-slate-200 rounded-md bg-white"
          >
            <option value="">Selecione uma oferta...</option>
            {(data?.offers ?? []).map((o) => (
              <option key={o.offer_id} value={o.offer_id}>
                {o.title}
              </option>
            ))}
          </select>
          <input
            type="text"
            value={campName}
            onChange={(e) => setCampName(e.target.value)}
            placeholder="Nome do plano de campanha"
            required
            className="w-full px-3 py-1.5 text-xs border border-slate-200 rounded-md"
          />
          <div className="grid grid-cols-2 gap-2 text-xs">
            <select
              value={campChannel}
              onChange={(e) => setCampChannel(e.target.value)}
              className="px-2.5 py-1.5 border border-slate-200 rounded-md bg-white"
            >
              <option value="blog">Blog (W05)</option>
              <option value="email">E-mail (W05+W06)</option>
              <option value="paid_ads">Anúncios (W05+W07)</option>
              <option value="social">Social (W05)</option>
            </select>
            <input
              type="number"
              min="0"
              step="0.01"
              value={campBudget}
              onChange={(e) => setCampBudget(e.target.value)}
              placeholder="Orçamento (R$)"
              className="px-2.5 py-1.5 border border-slate-200 rounded-md tabular-nums"
            />
          </div>
          <button
            type="submit"
            disabled={!campOfferId}
            className="w-full px-3 py-2 text-xs font-medium text-[#0f4c5c] bg-slate-50 border border-slate-200 rounded-md hover:bg-slate-100 disabled:opacity-50 cursor-pointer"
          >
            Planejar campanha (bloqueada)
          </button>
        </form>
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 bg-white border border-slate-200 rounded-md overflow-hidden">
          <div className="p-5 border-b border-slate-200">
            <h2 className="text-base font-semibold text-slate-900">Ranking explicável de ofertas</h2>
            <p className="text-xs text-slate-500">
              Fórmula determinística: comissão (35) + demanda (30) + cookie (20) + segurança reembolso (15).
            </p>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                  <th className="py-2.5 px-4 font-medium">Oferta</th>
                  <th className="py-2.5 px-4 font-medium">Rede</th>
                  <th className="py-2.5 px-4 font-medium">Comissão est.</th>
                  <th className="py-2.5 px-4 font-medium">Score</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(data?.offers ?? []).length === 0 ? (
                  <tr>
                    <td colSpan={4} className="py-6 px-4 text-center text-slate-500">
                      Nenhuma oferta cadastrada ainda.
                    </td>
                  </tr>
                ) : (
                  (data?.offers ?? []).map((o) => (
                    <tr key={o.offer_id}>
                      <td className="py-3 px-4 font-medium text-slate-900">{o.title}</td>
                      <td className="py-3 px-4 text-slate-600 uppercase">{o.network}</td>
                      <td className="py-3 px-4 text-slate-700 tabular-nums">
                        {formatBrl(o.score_breakdown.estimated_commission_brl)} ({o.commission_rate_pct}%)
                      </td>
                      <td className="py-3 px-4 font-semibold text-[#0f4c5c] tabular-nums">
                        {o.score.toFixed(1)} · Faixa {o.score_tier}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            void postJson(
              '/api/commerce/events',
              {
                idempotency_key: evtIdemKey,
                event_type: evtType,
                network: evtNetwork,
                amount_brl: Number(evtAmount),
              },
              'Evento registrado no livro de tracking idempotente.',
            ).then((ok) => {
              if (ok) {
                setEvtIdemKey('');
                setEvtAmount('0');
              }
            });
          }}
          className="bg-white border border-slate-200 rounded-md p-5 space-y-3"
        >
          <h2 className="text-sm font-semibold text-slate-900">Registrar evento real (tracking)</h2>
          <p className="text-xs text-slate-500">
            Use chave de idempotência para evitar duplicação de cliques, vendas ou reembolsos.
          </p>
          <input
            type="text"
            value={evtIdemKey}
            onChange={(e) => setEvtIdemKey(e.target.value)}
            placeholder="idempotency_key (ex.: awin-tx-123)"
            required
            className="w-full px-3 py-1.5 text-xs font-mono border border-slate-200 rounded-md"
          />
          <div className="grid grid-cols-2 gap-2 text-xs">
            <select
              value={evtType}
              onChange={(e) => setEvtType(e.target.value)}
              className="px-2.5 py-1.5 border border-slate-200 rounded-md bg-white"
            >
              <option value="click">Clique</option>
              <option value="sale">Venda</option>
              <option value="commission">Comissão</option>
              <option value="refund">Reembolso</option>
            </select>
            <select
              value={evtNetwork}
              onChange={(e) => setEvtNetwork(e.target.value)}
              className="px-2.5 py-1.5 border border-slate-200 rounded-md bg-white"
            >
              <option value="hotmart">Hotmart</option>
              <option value="awin">Awin</option>
              <option value="admitad">Admitad</option>
              <option value="lomadee">Lomadee</option>
            </select>
          </div>
          <input
            type="number"
            min="0"
            step="0.01"
            value={evtAmount}
            onChange={(e) => setEvtAmount(e.target.value)}
            placeholder="Valor (R$)"
            className="w-full px-3 py-1.5 text-xs border border-slate-200 rounded-md tabular-nums"
          />
          <button
            type="submit"
            className="w-full px-3 py-2 text-xs font-medium text-white bg-[#0f4c5c] rounded-md hover:bg-[#0a3642] cursor-pointer"
          >
            Registrar no ledger
          </button>
        </form>
      </section>

      {analytics && analytics.recommendations.length > 0 && (
        <section className="bg-white border border-slate-200 rounded-md p-5 space-y-2">
          <h2 className="text-sm font-semibold text-slate-900">Recomendações analíticas</h2>
          <ul className="space-y-1 text-xs text-slate-600 list-disc pl-5">
            {analytics.recommendations.map((rec) => (
              <li key={rec}>{rec}</li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
