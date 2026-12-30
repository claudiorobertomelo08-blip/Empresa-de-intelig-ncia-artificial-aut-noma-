import { useCallback, useEffect, useState } from 'react';
import { RefreshCw, Send, Database, BookOpen, LogOut } from 'lucide-react';
import { AuthGateCard, type AuthStatus } from './AuthGateCard';

type BrainMode = 'conversation' | 'planning' | 'execution_proposal';

interface MemoryBackend {
  name: string;
  role: string;
  license: string;
  package_installed: boolean;
  backend_reachable: boolean;
  operational: boolean;
  mode: string;
  pending_requirements: string[];
}

interface GraphOption {
  id: string;
  name: string;
  license: string;
  local_install: string;
  resource_footprint: string;
  multi_tenancy: string;
  maintenance: string;
  caveat: string;
}

interface BrainStatusResponse {
  orchestrator: string;
  config_file: string;
  modelfile: string;
  connection_state: string;
  real_connection: boolean;
  end_to_end_verified?: boolean;
  model_verified?: boolean;
  verification_detail?: string;
  paid_external_provider_required: boolean;
  simulated_replies_enabled: boolean;
  opencode: {
    url: string;
    reachable: boolean;
    healthy: boolean;
    version: string | null;
    auth_configured: boolean;
    error_code: string | null;
    detail: string;
  };
  ollama: {
    url: string;
    reachable: boolean;
    models: string[];
    target_model: string;
    fallback_model: string;
    model_available: boolean;
    fallback_model_available: boolean;
    error_code: string | null;
    detail: string;
  };
  memory?: {
    persistent_memory_operational: boolean;
    durable_production_backend_ready: boolean;
    markdown_episodes_count: number;
    backends: MemoryBackend[];
    graph_backend_comparison: {
      decision_status: string;
      options: GraphOption[];
      recommendation: {
        preferred_backend: string;
        rationale: string;
      };
    };
  };
}

interface EpisodeItem {
  filename: string;
  title: string;
  mode: string;
  tags: string[];
  sha256: string;
  preview: string;
}

interface ChatEntry {
  id: string;
  role: 'founder' | 'opencode' | 'error';
  mode: BrainMode;
  text: string;
  sessionId?: string | null;
  verificationStatus?: string | null;
  providerReported?: string | null;
  modelReported?: string | null;
  timestamp: string;
}

type LiveVerificationState =
  | 'unverified'
  | 'opencode_responded_model_unverified'
  | 'verified_end_to_end_qwen';

interface BrainSectionProps {
  adminToken: string | null;
  authStatus: AuthStatus | null;
  authLoading: boolean;
  onAuthenticated: (token: string, nextStatus: AuthStatus) => void;
  onUnauthorized: () => void;
  onLogout: () => void;
}

const MODE_LABELS: { id: BrainMode; label: string; hint: string }[] = [
  {
    id: 'conversation',
    label: 'Conversa',
    hint: 'Diálogo direto sem alterar arquivos nem disparar ações.',
  },
  {
    id: 'planning',
    label: 'Planejamento',
    hint: 'Estrutura etapas, riscos e dependências para revisão.',
  },
  {
    id: 'execution_proposal',
    label: 'Proposta de execução',
    hint: 'Gera apenas contrato de tarefa para autorização humana (gates W05/W06/W07).',
  },
];

const CONNECTION_LABEL: Record<string, { label: string; color: string }> = {
  services_available_unverified: {
    label: 'Serviços disponíveis · ponta a ponta não verificado',
    color: 'text-amber-700',
  },
  opencode_only_model_missing: {
    label: 'OpenCode ativo · modelo Qwen3 ausente no Ollama',
    color: 'text-amber-700',
  },
  ollama_only_opencode_offline: {
    label: 'Ollama ativo · OpenCode server indisponível',
    color: 'text-amber-700',
  },
  configured_offline: {
    label: 'Configurado · aguardando runtime local (Ollama + OpenCode)',
    color: 'text-slate-700',
  },
};

export function BrainSection({
  adminToken,
  authStatus,
  authLoading,
  onAuthenticated,
  onUnauthorized,
  onLogout,
}: BrainSectionProps) {
  const [status, setStatus] = useState<BrainStatusResponse | null>(null);
  const [episodes, setEpisodes] = useState<EpisodeItem[]>([]);
  const [loadingStatus, setLoadingStatus] = useState(false);
  const [mode, setMode] = useState<BrainMode>('conversation');
  const [messageInput, setMessageInput] = useState('');
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [chatBusy, setChatBusy] = useState(false);
  const [chatLog, setChatLog] = useState<ChatEntry[]>([]);
  const [liveVerification, setLiveVerification] = useState<{
    state: LiveVerificationState;
    detail: string | null;
  }>({ state: 'unverified', detail: null });

  const [epTitle, setEpTitle] = useState('');
  const [epContent, setEpContent] = useState('');
  const [epTags, setEpTags] = useState('decisao, arquitetura');
  const [epBusy, setEpBusy] = useState(false);
  const [epFeedback, setEpFeedback] = useState<string | null>(null);

  const authHeaders = useCallback(
    (includeJson = false): Record<string, string> => {
      const h: Record<string, string> = { 'X-Requested-With': 'eda-console' };
      if (adminToken) h.Authorization = `Bearer ${adminToken}`;
      if (includeJson) h['Content-Type'] = 'application/json';
      return h;
    },
    [adminToken],
  );

  const loadBrain = useCallback(async () => {
    if (!adminToken) return;
    setLoadingStatus(true);
    try {
      const [stRes, epRes] = await Promise.all([
        fetch('/api/brain/status', { headers: authHeaders() }),
        fetch('/api/brain/memory/episodes', { headers: authHeaders() }),
      ]);
      if (stRes.status === 401 || epRes.status === 401) {
        onUnauthorized();
        return;
      }
      if (stRes.ok) {
        const stData = (await stRes.json()) as BrainStatusResponse;
        setStatus(stData);
      }
      if (epRes.ok) {
        const epData = await epRes.json();
        setEpisodes(Array.isArray(epData.episodes) ? epData.episodes : []);
      }
    } finally {
      setLoadingStatus(false);
    }
  }, [adminToken, authHeaders, onUnauthorized]);

  useEffect(() => {
    if (adminToken) {
      void loadBrain();
    }
  }, [adminToken, loadBrain]);

  if (!adminToken) {
    return (
      <AuthGateCard
        authStatus={authStatus}
        loading={authLoading}
        contextTitle="Entrar para acessar o Cérebro OpenCode"
        onAuthenticated={onAuthenticated}
      />
    );
  }

  const sendMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = messageInput.trim();
    if (!trimmed) return;
    const now = new Date().toLocaleTimeString('pt-BR', { hour12: false });
    const reqId = `f-${Date.now()}`;
    setChatLog((prev) => [
      ...prev,
      { id: reqId, role: 'founder', mode, text: trimmed, timestamp: now },
    ]);
    setMessageInput('');
    setChatBusy(true);
    try {
      const res = await fetch('/api/brain/chat', {
        method: 'POST',
        headers: authHeaders(true),
        body: JSON.stringify({
          message: trimmed,
          mode,
          session_id: sessionId || undefined,
        }),
      });
      if (res.status === 401) {
        onUnauthorized();
        return;
      }
      const data = await res.json();
      const respTime = new Date().toLocaleTimeString('pt-BR', { hour12: false });
      if (!res.ok || data.ok === false) {
        setChatLog((prev) => [
          ...prev,
          {
            id: `e-${Date.now()}`,
            role: 'error',
            mode,
            text:
              data.message ||
              'OpenCode indisponível. Nenhuma resposta simulada foi gerada.',
            timestamp: respTime,
          },
        ]);
      } else {
        if (data.session_id) setSessionId(String(data.session_id));
        const vStatus: LiveVerificationState =
          data.verification_status === 'verified_end_to_end_qwen'
            ? 'verified_end_to_end_qwen'
            : 'opencode_responded_model_unverified';
        setLiveVerification({
          state: vStatus,
          detail: typeof data.verification_detail === 'string' ? data.verification_detail : null,
        });
        setChatLog((prev) => [
          ...prev,
          {
            id: `o-${Date.now()}`,
            role: 'opencode',
            mode,
            text: String(data.reply || ''),
            sessionId: data.session_id ? String(data.session_id) : null,
            verificationStatus: vStatus,
            providerReported: typeof data.provider_reported === 'string' ? data.provider_reported : null,
            modelReported: typeof data.model_reported === 'string' ? data.model_reported : null,
            timestamp: respTime,
          },
        ]);
      }
    } catch (err) {
      setChatLog((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: 'error',
          mode,
          text:
            err instanceof Error
              ? err.message
              : 'Falha de rede ao consultar OpenCode.',
          timestamp: new Date().toLocaleTimeString('pt-BR', { hour12: false }),
        },
      ]);
    } finally {
      setChatBusy(false);
    }
  };

  const handleAddEpisode = async (e: React.FormEvent) => {
    e.preventDefault();
    setEpFeedback(null);
    setEpBusy(true);
    try {
      const res = await fetch('/api/brain/memory/episodes', {
        method: 'POST',
        headers: authHeaders(true),
        body: JSON.stringify({
          title: epTitle,
          content: epContent,
          mode,
          tags: epTags
            .split(',')
            .map((t) => t.trim())
            .filter(Boolean),
        }),
      });
      if (res.status === 401) {
        onUnauthorized();
        return;
      }
      const data = await res.json();
      if (!res.ok || !data.ok) {
        setEpFeedback(data.message || 'Erro ao registrar episódio.');
        return;
      }
      setEpTitle('');
      setEpContent('');
      setEpFeedback(
        data.episode?.deduplicated
          ? 'Episódio idêntico já registrado (SHA-256 deduplicado).'
          : `Episódio Markdown salvo (${data.episode?.filename}). Índice vetorial ainda não ativo.`,
      );
      await loadBrain();
    } catch (err) {
      setEpFeedback(err instanceof Error ? err.message : 'Erro ao salvar episódio.');
    } finally {
      setEpBusy(false);
    }
  };

  const conn =
    liveVerification.state === 'verified_end_to_end_qwen'
      ? { label: 'OpenCode + Qwen verificado ponta a ponta', color: 'text-emerald-700' }
      : liveVerification.state === 'opencode_responded_model_unverified'
        ? { label: 'OpenCode respondeu · modelo não verificado', color: 'text-amber-700' }
        : status
          ? CONNECTION_LABEL[status.connection_state] || {
              label: status.connection_state,
              color: 'text-slate-700',
            }
          : { label: 'Verificando...', color: 'text-slate-500' };
  const connDetail = liveVerification.detail ?? status?.verification_detail ?? null;
  const activeModeMeta = MODE_LABELS.find((m) => m.id === mode) ?? MODE_LABELS[0];
  const memory = status?.memory;
  const comparison = memory?.graph_backend_comparison;

  return (
    <div className="space-y-8">
      <section className="flex flex-col lg:flex-row lg:items-end lg:justify-between gap-6 pb-6 border-b border-slate-200">
        <div className="space-y-2 max-w-2xl">
          <p className="text-xs font-medium text-slate-500">
            OpenCode (único orquestrador) · Qwen3-1.7B via Ollama local · Zero respostas simuladas
          </p>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-slate-900">
            Cérebro Operacional e Memória
          </h1>
          <p className="text-sm leading-relaxed text-slate-600">
            Comunicação direta com a API HTTP oficial do OpenCode server. Quando Ollama ou OpenCode
            estiverem offline, o painel informa o estado real sem inventar respostas nem acionar
            provedores pagos.
          </p>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => void loadBrain()}
            disabled={loadingStatus}
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-md hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loadingStatus ? 'animate-spin' : ''}`} />
            Verificar runtime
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

      <section className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="bg-white border border-slate-200 rounded-md p-5 space-y-1.5">
          <p className="text-xs font-medium text-slate-500">Estado da ligação real</p>
          <p className={`text-sm font-semibold ${conn.color}`}>{conn.label}</p>
          {connDetail && (
            <p className="text-[11px] text-slate-600 leading-relaxed">{connDetail}</p>
          )}
          <p className="text-xs text-slate-500 font-mono">
            {status?.config_file ?? 'opencode.json'} · {status?.modelfile ?? 'Modelfile.qwen3-1.7b-32k'}
          </p>
        </div>

        <div className="bg-white border border-slate-200 rounded-md p-5 space-y-1.5">
          <p className="text-xs font-medium text-slate-500">OpenCode server</p>
          <p
            className={`text-sm font-semibold ${
              status?.opencode.healthy ? 'text-emerald-700' : 'text-amber-700'
            }`}
          >
            {status?.opencode.healthy
              ? `Saudável${status.opencode.version ? ` (${status.opencode.version})` : ''}`
              : 'Offline / não iniciado'}
          </p>
          <p className="text-xs text-slate-500 font-mono truncate">
            {status?.opencode.url ?? 'http://127.0.0.1:4096'}
          </p>
        </div>

        <div className="bg-white border border-slate-200 rounded-md p-5 space-y-1.5">
          <p className="text-xs font-medium text-slate-500">Ollama + Qwen3-1.7B</p>
          <p
            className={`text-sm font-semibold ${
              status?.ollama.model_available || status?.ollama.fallback_model_available
                ? 'text-emerald-700'
                : 'text-amber-700'
            }`}
          >
            {status?.ollama.model_available
              ? `Pronto (${status.ollama.target_model})`
              : status?.ollama.fallback_model_available
                ? `Base presente (${status.ollama.fallback_model})`
                : 'Offline / modelo ausente'}
          </p>
          <p className="text-xs text-slate-500 font-mono truncate">
            {status?.ollama.url ?? 'http://127.0.0.1:11434'}
          </p>
        </div>
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 bg-white border border-slate-200 rounded-md flex flex-col">
          <div className="p-5 border-b border-slate-200 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Conversa com o fundador
              </h2>
              <p className="text-xs text-slate-500">{activeModeMeta.hint}</p>
            </div>
            <div className="inline-flex bg-slate-100 p-1 rounded-md border border-slate-200 shrink-0">
              {MODE_LABELS.map((m) => (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => setMode(m.id)}
                  className={`px-2.5 py-1 text-xs font-medium rounded transition-colors cursor-pointer whitespace-nowrap ${
                    mode === m.id
                      ? 'bg-white text-[#0f4c5c] border border-slate-200'
                      : 'text-slate-600 hover:text-slate-900 border border-transparent'
                  }`}
                >
                  {m.label}
                </button>
              ))}
            </div>
          </div>

          <div className="p-5 min-h-[260px] max-h-[420px] overflow-y-auto space-y-3 bg-[#f8fafc]/60">
            {chatLog.length === 0 ? (
              <div className="text-xs text-slate-500 leading-relaxed space-y-2 py-8 text-center">
                <p>Nenhuma mensagem enviada nesta sessão.</p>
                <p>
                  {liveVerification.state === 'verified_end_to_end_qwen'
                    ? 'OpenCode respondeu confirmando o provedor Ollama e o modelo Qwen esperado.'
                    : liveVerification.state === 'opencode_responded_model_unverified'
                      ? 'OpenCode respondeu nesta sessão, mas sem confirmar o modelo efetivamente utilizado.'
                      : status?.connection_state === 'services_available_unverified'
                        ? 'Serviços acessíveis separadamente. Envie uma mensagem para testar a comunicação real com o OpenCode.'
                        : 'Para respostas reais, execute localmente: brain/scripts/setup_local_brain.sh (com DRY_RUN=0 quando autorizado) e inicie ollama serve + opencode serve.'}
                </p>
              </div>
            ) : (
              chatLog.map((entry) => (
                <div
                  key={entry.id}
                  className={`p-3.5 rounded-md border text-xs leading-relaxed space-y-1 ${
                    entry.role === 'founder'
                      ? 'bg-white border-slate-200 ml-8'
                      : entry.role === 'error'
                        ? 'bg-amber-50 border-amber-200 text-amber-900 mr-8'
                        : 'bg-white border-[#0f4c5c]/30 mr-8'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 text-[11px] font-medium text-slate-500">
                    <span>
                      {entry.role === 'founder'
                        ? 'Fundador'
                        : entry.role === 'error'
                          ? 'Sem resposta real (offline / erro)'
                          : entry.verificationStatus === 'verified_end_to_end_qwen'
                            ? `OpenCode (${entry.providerReported}/${entry.modelReported})`
                            : 'OpenCode (modelo não verificado)'}{' '}
                      · {MODE_LABELS.find((m) => m.id === entry.mode)?.label}
                    </span>
                    <span className="tabular-nums font-mono">{entry.timestamp}</span>
                  </div>
                  <p className="whitespace-pre-wrap text-slate-800">{entry.text}</p>
                </div>
              ))
            )}
          </div>

          <form onSubmit={(e) => void sendMessage(e)} className="p-4 border-t border-slate-200 flex gap-2">
            <input
              type="text"
              value={messageInput}
              onChange={(e) => setMessageInput(e.target.value)}
              placeholder={`Escreva em modo ${activeModeMeta.label}...`}
              maxLength={4000}
              className="flex-1 px-3 py-2 text-xs border border-slate-200 rounded-md bg-white text-slate-900 focus:outline-none focus:ring-2 focus:ring-[#0f4c5c]/30 focus:border-[#0f4c5c]"
            />
            <button
              type="submit"
              disabled={chatBusy || !messageInput.trim()}
              className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-[#0f4c5c] rounded-md hover:bg-[#0a3642] disabled:opacity-50 cursor-pointer shrink-0"
            >
              <Send className="w-3.5 h-3.5" />
              {chatBusy ? 'Enviando...' : 'Enviar'}
            </button>
          </form>
        </div>

        <div className="bg-white border border-slate-200 rounded-md p-5 space-y-4">
          <div className="flex items-center gap-2">
            <BookOpen className="w-4 h-4 text-[#0f4c5c]" />
            <h2 className="text-base font-semibold text-slate-900">
              Episódios Markdown (provisório)
            </h2>
          </div>
          <p className="text-xs text-slate-500 leading-relaxed">
            Formato compatível com MemSearch (source of truth em Markdown). Busca vetorial Milvus
            Lite permanece desativada até instalação real.
          </p>

          <form onSubmit={(e) => void handleAddEpisode(e)} className="space-y-2.5">
            <input
              type="text"
              value={epTitle}
              onChange={(e) => setEpTitle(e.target.value)}
              placeholder="Título da decisão ou episódio"
              required
              className="w-full px-3 py-1.5 text-xs border border-slate-200 rounded-md"
            />
            <textarea
              value={epContent}
              onChange={(e) => setEpContent(e.target.value)}
              placeholder="Conteúdo auditável (tokens são redigidos automaticamente)"
              rows={3}
              required
              className="w-full px-3 py-1.5 text-xs border border-slate-200 rounded-md resize-none"
            />
            <input
              type="text"
              value={epTags}
              onChange={(e) => setEpTags(e.target.value)}
              placeholder="Tags separadas por vírgula"
              className="w-full px-3 py-1.5 text-xs border border-slate-200 rounded-md"
            />
            <button
              type="submit"
              disabled={epBusy}
              className="w-full px-3 py-2 text-xs font-medium text-[#0f4c5c] bg-slate-50 border border-slate-200 rounded-md hover:bg-slate-100 disabled:opacity-50 cursor-pointer"
            >
              {epBusy ? 'Salvando...' : 'Registrar episódio Markdown'}
            </button>
          </form>

          {epFeedback && (
            <p className="text-xs text-slate-700 bg-slate-50 border border-slate-200 rounded-md p-2.5">
              {epFeedback}
            </p>
          )}

          <div className="border-t border-slate-100 pt-3 space-y-2 max-h-[200px] overflow-y-auto">
            {episodes.length === 0 ? (
              <p className="text-xs text-slate-500">Nenhum episódio salvo ainda.</p>
            ) : (
              episodes.map((ep) => (
                <div key={ep.sha256} className="p-2.5 border border-slate-200 rounded-md space-y-1">
                  <div className="text-xs font-medium text-slate-900">{ep.title}</div>
                  <div className="text-[11px] font-mono text-slate-500 truncate">
                    {ep.filename} · {ep.sha256.slice(0, 12)}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </section>

      <section className="bg-white border border-slate-200 rounded-md overflow-hidden">
        <div className="p-5 border-b border-slate-200 flex items-center gap-2">
          <Database className="w-4 h-4 text-[#0f4c5c]" />
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              Estado real da memória e persistência
            </h2>
            <p className="text-xs text-slate-500">
              Memória vetorial, grafo temporal e DBOS/PostgreSQL NÃO estão operacionais neste sandbox.
            </p>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                <th className="py-2.5 px-4 font-medium">Camada</th>
                <th className="py-2.5 px-4 font-medium">Papel</th>
                <th className="py-2.5 px-4 font-medium">Licença</th>
                <th className="py-2.5 px-4 font-medium">Estado real</th>
                <th className="py-2.5 px-4 font-medium">Pendências</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(memory?.backends ?? []).map((b) => (
                <tr key={b.name}>
                  <td className="py-3 px-4 font-medium text-slate-900 whitespace-nowrap">{b.name}</td>
                  <td className="py-3 px-4 text-slate-600">{b.role}</td>
                  <td className="py-3 px-4 text-slate-600 whitespace-nowrap">{b.license}</td>
                  <td className="py-3 px-4 font-medium text-amber-700 whitespace-nowrap">
                    {b.operational ? 'Operacional' : 'Não operacional (contrato/provisório)'}
                  </td>
                  <td className="py-3 px-4 text-slate-600">{b.pending_requirements.join(' ')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {comparison && (
        <section className="bg-white border border-slate-200 rounded-md overflow-hidden">
          <div className="p-5 border-b border-slate-200 space-y-1">
            <h2 className="text-base font-semibold text-slate-900">
              Comparação para Graphiti: FalkorDB vs Neo4j
            </h2>
            <p className="text-xs text-slate-600 leading-relaxed">
              Recomendação técnica:{' '}
              <span className="font-semibold text-slate-900">
                {comparison.recommendation.preferred_backend === 'falkordb' ? 'FalkorDB' : 'Neo4j'}
              </span>{' '}
              — {comparison.recommendation.rationale}
            </p>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                  <th className="py-2.5 px-4 font-medium">Banco de grafo</th>
                  <th className="py-2.5 px-4 font-medium">Licença</th>
                  <th className="py-2.5 px-4 font-medium">Consumo / instalação</th>
                  <th className="py-2.5 px-4 font-medium">Multi-tenancy</th>
                  <th className="py-2.5 px-4 font-medium">Ressalva</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {comparison.options.map((opt) => (
                  <tr key={opt.id}>
                    <td className="py-3 px-4 font-medium text-slate-900 whitespace-nowrap">{opt.name}</td>
                    <td className="py-3 px-4 text-slate-600">{opt.license}</td>
                    <td className="py-3 px-4 text-slate-600">{opt.resource_footprint}</td>
                    <td className="py-3 px-4 text-slate-600">{opt.multi_tenancy}</td>
                    <td className="py-3 px-4 text-slate-600">{opt.caveat}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
