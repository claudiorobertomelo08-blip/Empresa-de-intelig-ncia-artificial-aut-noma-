import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Loader2,
  LogOut,
  RefreshCw,
  Send,
  Trash2,
} from 'lucide-react';
import { AuthGateCard, type AuthStatus } from './AuthGateCard';
import { OfflineIndicator } from './OfflineIndicator';
import { PWAInstallButton } from './PWAInstallButton';

interface BrainChatMessage {
  id: string;
  role: 'founder' | 'brain';
  mode: string;
  status: 'working' | 'replied' | 'failed' | 'unavailable';
  queuedForResume?: boolean;
  text: string;
  provider?: string | null;
  model?: string | null;
  latencyMs?: number | null;
  createdAt: string;
}

interface BrainChatStatusResponse {
  ok: boolean;
  availability: 'online_live' | 'kaggle_busy' | 'kaggle_session_idle' | 'degraded' | 'unavailable';
  liveOnline: boolean;
  detail: string;
  sessionId: string;
  messageCount: number;
  queuedCount: number;
  kaggleKernelId: number;
  kaggleStatus: string | null;
  kagglePolledAt: string | null;
  publicExposure: boolean;
  simulatedRepliesEnabled: boolean;
}

interface BrainChatViewProps {
  adminToken: string | null;
  authStatus: AuthStatus | null;
  authLoading: boolean;
  onAuthenticated: (token: string, nextStatus: AuthStatus) => void;
  onUnauthorized: () => void;
  onLogout: () => void;
}

const MODES = [
  { id: 'conversation', label: 'Conversa' },
  { id: 'planning', label: 'Planejamento' },
  { id: 'proposal', label: 'Proposta' },
] as const;

const AVAILABILITY_META: Record<
  BrainChatStatusResponse['availability'],
  { label: string; toneClass: string }
> = {
  online_live: { label: 'Cérebro online', toneClass: 'text-emerald-800' },
  kaggle_busy: { label: 'Sessão Kaggle em execução', toneClass: 'text-[#0f4c5c]' },
  kaggle_session_idle: { label: 'Aguardando sessão ativa', toneClass: 'text-slate-700' },
  degraded: { label: 'Serviço parcial', toneClass: 'text-amber-800' },
  unavailable: { label: 'Indisponível no momento', toneClass: 'text-amber-800' },
};

function formatTimePt(iso: string): string {
  try {
    return new Date(iso).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
  } catch {
    return '';
  }
}

export function BrainChatView({
  adminToken,
  authStatus,
  authLoading,
  onAuthenticated,
  onUnauthorized,
  onLogout,
}: BrainChatViewProps) {
  const [status, setStatus] = useState<BrainChatStatusResponse | null>(null);
  const [messages, setMessages] = useState<BrainChatMessage[]>([]);
  const [sessionId, setSessionId] = useState<string>('');
  const [mode, setMode] = useState<(typeof MODES)[number]['id']>('conversation');
  const [draft, setDraft] = useState('');
  const [loading, setLoading] = useState(false);
  const [sending, setSending] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const endOfListRef = useRef<HTMLDivElement | null>(null);

  const authHeaders = useCallback((): Record<string, string> => {
    const h: Record<string, string> = { 'X-Requested-With': 'eda-console' };
    if (adminToken) h.Authorization = `Bearer ${adminToken}`;
    return h;
  }, [adminToken]);

  const loadChat = useCallback(async () => {
    if (!authStatus?.authenticated || !adminToken) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const [statusRes, msgsRes] = await Promise.all([
        fetch('/api/brain-chat/status', { headers: authHeaders() }),
        fetch('/api/brain-chat/messages', { headers: authHeaders() }),
      ]);
      if (statusRes.status === 401 || msgsRes.status === 401) {
        onUnauthorized();
        return;
      }
      if (statusRes.ok) {
        const s = (await statusRes.json()) as BrainChatStatusResponse;
        setStatus(s);
        setSessionId(s.sessionId);
      }
      if (msgsRes.ok) {
        const m = (await msgsRes.json()) as { sessionId: string; messages: BrainChatMessage[] };
        setMessages(Array.isArray(m.messages) ? m.messages : []);
        if (m.sessionId) setSessionId(m.sessionId);
      }
    } catch {
      setErrorMsg('Não foi possível atualizar o histórico agora. Verifique sua conexão.');
    } finally {
      setLoading(false);
    }
  }, [adminToken, authHeaders, authStatus?.authenticated, onUnauthorized]);

  useEffect(() => {
    void loadChat();
  }, [loadChat]);

  useEffect(() => {
    endOfListRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages.length, sending]);

  if (!authStatus?.authenticated) {
    return (
      <div className="space-y-4">
        <OfflineIndicator />
        <div className="flex items-center justify-end">
          <PWAInstallButton />
        </div>
        <AuthGateCard
          authStatus={authStatus}
          loading={authLoading}
          contextTitle="Entrar no Chat do Cérebro"
          onAuthenticated={onAuthenticated}
        />
      </div>
    );
  }

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = draft.trim();
    if (!text || sending) return;

    setErrorMsg(null);
    setSending(true);
    const tempFounderId = `temp-f-${Date.now()}`;
    const tempBrainId = `temp-b-${Date.now()}`;
    const nowIso = new Date().toISOString();

    setMessages((prev) => [
      ...prev,
      {
        id: tempFounderId,
        role: 'founder',
        mode,
        status: 'replied',
        text,
        createdAt: nowIso,
      },
      {
        id: tempBrainId,
        role: 'brain',
        mode,
        status: 'working',
        text: 'Trabalhando na sua mensagem...',
        createdAt: nowIso,
      },
    ]);
    setDraft('');

    try {
      const res = await fetch('/api/brain-chat/send', {
        method: 'POST',
        headers: {
          ...authHeaders(),
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ message: text, mode }),
      });

      if (res.status === 401) {
        onUnauthorized();
        return;
      }

      const json = (await res.json()) as {
        ok?: boolean;
        message?: string;
        founderMessage?: BrainChatMessage;
        replyMessage?: BrainChatMessage;
        sessionId?: string;
      };

      if (!res.ok || !json.founderMessage || !json.replyMessage) {
        setMessages((prev) => prev.filter((m) => m.id !== tempFounderId && m.id !== tempBrainId));
        setDraft(text);
        setErrorMsg(json.message || 'Não foi possível enviar a mensagem.');
        return;
      }

      setMessages((prev) => [
        ...prev.filter((m) => m.id !== tempFounderId && m.id !== tempBrainId),
        json.founderMessage!,
        json.replyMessage!,
      ]);
      if (json.sessionId) setSessionId(json.sessionId);
      void fetch('/api/brain-chat/status', { headers: authHeaders() })
        .then((r) => (r.ok ? r.json() : null))
        .then((data) => {
          if (data) setStatus(data as BrainChatStatusResponse);
        })
        .catch(() => {});
    } catch {
      setMessages((prev) => prev.filter((m) => m.id !== tempFounderId && m.id !== tempBrainId));
      setDraft(text);
      setErrorMsg('Falha de rede ao enviar. Sua mensagem continua no campo abaixo.');
    } finally {
      setSending(false);
    }
  };

  const handleClear = async () => {
    setClearing(true);
    setErrorMsg(null);
    try {
      const res = await fetch('/api/brain-chat/clear', {
        method: 'POST',
        headers: authHeaders(),
      });
      if (res.status === 401) {
        onUnauthorized();
        return;
      }
      if (!res.ok) {
        setErrorMsg('Não foi possível iniciar nova conversa agora.');
        return;
      }
      const data = (await res.json()) as { sessionId: string; messages: BrainChatMessage[] };
      setSessionId(data.sessionId);
      setMessages([]);
      setConfirmClear(false);
      void loadChat();
    } catch {
      setErrorMsg('Erro de conexão ao limpar o histórico.');
    } finally {
      setClearing(false);
    }
  };

  const availMeta = status ? AVAILABILITY_META[status.availability] : AVAILABILITY_META.unavailable;

  return (
    <section
      aria-label="Chat com o cérebro da Empresa Digital Autônoma"
      className="max-w-3xl mx-auto flex flex-col gap-4"
    >
      <OfflineIndicator />

      <div className="bg-white border border-slate-200 rounded-md p-4 sm:p-5 space-y-3">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 space-y-1">
            <h1 className="text-lg sm:text-xl font-semibold tracking-tight text-slate-900">
              Conversar com o Cérebro
            </h1>
            <p className={`text-xs font-medium ${availMeta.toneClass}`}>
              {availMeta.label}
              {status?.queuedCount ? ` · ${status.queuedCount} na fila privada` : ''}
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <PWAInstallButton />
            <button
              type="button"
              onClick={() => void loadChat()}
              disabled={loading}
              className="inline-flex items-center justify-center min-h-[44px] min-w-[44px] text-slate-600 bg-white border border-slate-200 rounded-md hover:bg-slate-50 active:bg-slate-100 cursor-pointer disabled:opacity-50"
              aria-label="Atualizar estado e mensagens"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            </button>
            <button
              type="button"
              onClick={onLogout}
              className="inline-flex items-center justify-center min-h-[44px] min-w-[44px] text-slate-600 bg-white border border-slate-200 rounded-md hover:bg-slate-50 active:bg-slate-100 cursor-pointer"
              aria-label="Encerrar sessão"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </div>

        <p className="text-xs leading-relaxed text-slate-600">
          {status?.detail ||
            'Acesso autenticado e privado. Nenhuma resposta é simulada: se o cérebro estiver fora de execução, sua mensagem fica salva para retomada.'}
        </p>

        <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100 text-[11px] text-slate-500">
          <span className="font-mono truncate">
            Sessão: {sessionId || 'carregando...'}
          </span>
          {!confirmClear ? (
            <button
              type="button"
              onClick={() => setConfirmClear(true)}
              disabled={messages.length === 0 || clearing}
              className="inline-flex items-center gap-1.5 min-h-[36px] px-2 text-slate-600 hover:text-red-700 disabled:opacity-40 cursor-pointer"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>Nova conversa</span>
            </button>
          ) : (
            <div className="flex items-center gap-2">
              <span className="text-red-700 font-medium">Limpar histórico?</span>
              <button
                type="button"
                onClick={() => void handleClear()}
                disabled={clearing}
                className="min-h-[36px] px-2.5 text-xs font-medium text-white bg-red-700 rounded-md cursor-pointer disabled:opacity-50"
              >
                {clearing ? 'Limpando...' : 'Confirmar'}
              </button>
              <button
                type="button"
                onClick={() => setConfirmClear(false)}
                className="min-h-[36px] px-2.5 text-xs font-medium text-slate-700 border border-slate-200 rounded-md cursor-pointer"
              >
                Cancelar
              </button>
            </div>
          )}
        </div>
      </div>

      {errorMsg && (
        <div
          role="alert"
          className="flex items-start gap-2.5 px-4 py-3 text-xs text-red-800 bg-red-50 border border-red-200 rounded-md"
        >
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{errorMsg}</span>
        </div>
      )}

      <div
        className="bg-white border border-slate-200 rounded-md p-4 sm:p-5 min-h-[340px] max-h-[58vh] overflow-y-auto space-y-4"
        aria-live="polite"
      >
        {loading && messages.length === 0 ? (
          <div className="py-12 flex flex-col items-center justify-center gap-2 text-xs text-slate-500">
            <Loader2 className="w-5 h-5 animate-spin text-[#0f4c5c]" />
            <span>Carregando histórico salvo...</span>
          </div>
        ) : messages.length === 0 ? (
          <div className="py-10 space-y-3 text-center max-w-md mx-auto">
            <p className="text-sm font-medium text-slate-800">
              Nenhuma mensagem nesta conversa ainda
            </p>
            <p className="text-xs leading-relaxed text-slate-500">
              Escreva uma pergunta, pedido de planejamento ou proposta abaixo. Não envie senhas,
              chaves ou tokens pelo chat.
            </p>
          </div>
        ) : (
          messages.map((msg) => {
            const isFounder = msg.role === 'founder';
            return (
              <div
                key={msg.id}
                className={`flex flex-col ${isFounder ? 'items-end' : 'items-start'}`}
              >
                <div
                  className={`max-w-[90%] sm:max-w-[82%] rounded-md px-4 py-3 text-sm leading-relaxed whitespace-pre-wrap break-words ${
                    isFounder
                      ? 'bg-[#0f4c5c] text-white'
                      : msg.status === 'failed'
                        ? 'bg-red-50 text-red-900 border border-red-200'
                        : msg.status === 'unavailable'
                          ? 'bg-amber-50 text-amber-950 border border-amber-200'
                          : 'bg-slate-50 text-slate-900 border border-slate-200'
                  }`}
                >
                  {msg.status === 'working' ? (
                    <span className="inline-flex items-center gap-2 text-slate-600">
                      <Loader2 className="w-4 h-4 animate-spin text-[#0f4c5c]" />
                      <span>{msg.text}</span>
                    </span>
                  ) : (
                    msg.text
                  )}
                </div>

                <div className="mt-1 px-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-slate-500">
                  <span>{isFounder ? 'Você' : 'Cérebro'}</span>
                  <span>·</span>
                  <span>{formatTimePt(msg.createdAt)}</span>
                  {!isFounder && msg.status === 'replied' && (
                    <>
                      <span>·</span>
                      <span className="inline-flex items-center gap-1 text-emerald-700">
                        <CheckCircle2 className="w-3 h-3" />
                        Respondeu
                      </span>
                      {msg.model && (
                        <>
                          <span>·</span>
                          <span className="font-mono">{msg.model}</span>
                        </>
                      )}
                      {typeof msg.latencyMs === 'number' && (
                        <>
                          <span>·</span>
                          <span className="tabular-nums">{Math.round(msg.latencyMs / 1000)}s</span>
                        </>
                      )}
                    </>
                  )}
                  {!isFounder && msg.status === 'unavailable' && (
                    <>
                      <span>·</span>
                      <span className="inline-flex items-center gap-1 text-amber-800">
                        <Clock className="w-3 h-3" />
                        Salva para retomada
                      </span>
                    </>
                  )}
                  {!isFounder && msg.status === 'failed' && (
                    <>
                      <span>·</span>
                      <span className="inline-flex items-center gap-1 text-red-700">
                        <AlertCircle className="w-3 h-3" />
                        Falha
                      </span>
                    </>
                  )}
                </div>
              </div>
            );
          })
        )}
        <div ref={endOfListRef} />
      </div>

      <form
        onSubmit={(e) => void handleSend(e)}
        className="bg-white border border-slate-200 rounded-md p-3 sm:p-4 space-y-3"
      >
        <div className="flex flex-wrap items-center gap-2" role="radiogroup" aria-label="Modo da mensagem">
          {MODES.map((m) => (
            <button
              key={m.id}
              type="button"
              role="radio"
              aria-checked={mode === m.id}
              onClick={() => setMode(m.id)}
              className={`min-h-[44px] px-3.5 text-xs font-medium rounded-md border transition-colors cursor-pointer ${
                mode === m.id
                  ? 'bg-[#0f4c5c] text-white border-[#0f4c5c]'
                  : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-50'
              }`}
            >
              {m.label}
            </button>
          ))}
        </div>

        <div className="flex flex-col sm:flex-row gap-2">
          <label className="sr-only" htmlFor="brain-chat-input">
            Mensagem para o cérebro
          </label>
          <textarea
            id="brain-chat-input"
            rows={2}
            maxLength={2000}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                void handleSend(e);
              }
            }}
            placeholder="Escreva sua mensagem para o cérebro..."
            className="flex-1 min-h-[56px] px-3.5 py-2.5 text-base sm:text-sm text-slate-900 bg-white border border-slate-200 rounded-md focus:outline-none focus:ring-2 focus:ring-[#0f4c5c]/30 focus:border-[#0f4c5c] resize-none"
          />
          <button
            type="submit"
            disabled={sending || !draft.trim()}
            className="inline-flex items-center justify-center gap-2 min-h-[48px] sm:min-w-[116px] px-4 py-2.5 text-sm font-medium text-white bg-[#0f4c5c] rounded-md hover:bg-[#0a3642] active:bg-[#082a33] disabled:opacity-45 transition-colors cursor-pointer shrink-0"
          >
            {sending ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" />
                <span>Enviando</span>
              </>
            ) : (
              <>
                <Send className="w-4 h-4" />
                <span>Enviar</span>
              </>
            )}
          </button>
        </div>

        <div className="flex items-center justify-between text-[11px] text-slate-500">
          <span>Proteção ativa contra envio acidental de senhas ou tokens.</span>
          <span className="tabular-nums">{draft.length}/2000</span>
        </div>
      </form>
    </section>
  );
}
