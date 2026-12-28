import { useCallback, useEffect, useState } from 'react';
import {
  Play,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldCheck,
  CheckSquare,
  Lock,
  LogOut,
  Globe,
  Square,
  Copy,
  Check,
} from 'lucide-react';

interface TaskItem {
  task_id: string;
  workflow_id: string;
  idempotency_key: string;
  task_kind: string;
  instruction: string;
  status: string;
  attempt: number;
  lease_generation: number;
  lease_owner: string | null;
  checkpoint_count: number;
  classification: string | null;
  reason: string | null;
  updated_at_epoch: number;
}

interface AuditEvent {
  timestamp_epoch: number;
  event: string;
  actor: string;
  route: string;
  status_code: number;
  outcome: string;
  task_id: string | null;
  reason: string;
}

interface TunnelStatus {
  binaryAvailable: boolean;
  running: boolean;
  pid: number | null;
  publicUrl: string | null;
  previousPublicUrl?: string | null;
  urlChanged?: boolean;
  registered: boolean;
  tlsVerifiedOrigin: boolean;
  protocol: string;
  startedAt: string | null;
  restartCount: number;
  targetPort: number | null;
  lastError: string | null;
}

interface OverviewResponse {
  gateway: {
    running: boolean;
    pid: number | null;
    loopbackUrl: string | null;
    startedAt: string | null;
    restartCount: number;
    lastError: string | null;
    tlsMode: string;
    tokenSource: { admin: string; opencode: string; worker: string };
  };
  tunnel: TunnelStatus;
  storage: {
    backend: string;
    exists: boolean;
    sizeBytes: number;
    walSizeBytes: number;
    fileMode: string | null;
    relativePath: string;
  };
  tasks: TaskItem[];
  auditEvents: AuditEvent[];
  auditTotalCount: number;
}

interface CheckpointRow {
  attempt: number;
  lease_id: string;
  lease_generation: number;
  payload: Record<string, unknown>;
  payload_sha256: string;
  created_at_epoch: number;
}

interface ActionResult {
  title: string;
  ok: boolean;
  data: unknown;
}

interface AuthStatus {
  configured: boolean;
  mode: 'env' | 'unconfigured' | 'claimed' | 'unclaimed';
  setupEnabled?: boolean;
  authenticated: boolean;
  role: 'admin' | null;
}

const STATUS_LABEL: Record<string, { label: string; color: string }> = {
  queued: { label: 'Na fila', color: 'text-amber-700' },
  leased: { label: 'Em execução', color: 'text-[#0f4c5c]' },
  completed: { label: 'Concluída', color: 'text-emerald-700' },
  failed: { label: 'Falhou', color: 'text-red-700' },
  blocked: { label: 'Bloqueada', color: 'text-red-700' },
  released: { label: 'Liberada', color: 'text-slate-600' },
};

function formatTime(epoch: number): string {
  try {
    return new Date(epoch * 1000).toLocaleTimeString('pt-BR', { hour12: false });
  } catch {
    return '-';
  }
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  return `${(bytes / 1024).toFixed(1)} KB`;
}

export function LiveConsoleSection() {
  // Admin session token held strictly in JS/React memory (never localStorage or sessionStorage).
  const [adminToken, setAdminToken] = useState<string | null>(null);
  const [authStatus, setAuthStatus] = useState<AuthStatus | null>(null);
  const [passwordInput, setPasswordInput] = useState('');
  const [passwordConfirm, setPasswordConfirm] = useState('');
  const [authBusy, setAuthBusy] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);

  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [instruction, setInstruction] = useState(
    'Validar comunicacao OpenCode -> Gateway HTTPS -> Worker sem acoes externas.',
  );
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [checkpoints, setCheckpoints] = useState<CheckpointRow[]>([]);
  const [actionResult, setActionResult] = useState<ActionResult | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [panelTab, setPanelTab] = useState<'tasks' | 'audit'>('tasks');
  const [copiedTunnel, setCopiedTunnel] = useState(false);

  const authHeaders = useCallback(
    (includeJson = false): Record<string, string> => {
      const h: Record<string, string> = { 'X-Requested-With': 'eda-console' };
      if (adminToken) h.Authorization = `Bearer ${adminToken}`;
      if (includeJson) h['Content-Type'] = 'application/json';
      return h;
    },
    [adminToken],
  );

  const checkAuthStatus = useCallback(async () => {
    try {
      const headers: Record<string, string> = {};
      if (adminToken) headers.Authorization = `Bearer ${adminToken}`;
      const res = await fetch('/api/auth/status', { headers });
      if (res.ok) {
        const data = (await res.json()) as AuthStatus;
        setAuthStatus(data);
        if (!data.authenticated && adminToken) {
          setAdminToken(null);
        }
      }
    } catch {
      // Keep current state cleanly.
    } finally {
      setLoading(false);
    }
  }, [adminToken]);

  useEffect(() => {
    void checkAuthStatus();
  }, [checkAuthStatus]);

  const fetchOverview = useCallback(async () => {
    if (!adminToken) return;
    try {
      setErrorMsg(null);
      const res = await fetch('/api/gateway/overview', { headers: authHeaders() });
      if (res.status === 401 || res.status === 403) {
        setAdminToken(null);
        setOverview(null);
        return;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const json = (await res.json()) as OverviewResponse;
      setOverview(json);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Falha ao consultar o Gateway.');
    }
  }, [adminToken, authHeaders]);

  useEffect(() => {
    if (adminToken) {
      void fetchOverview();
    }
  }, [adminToken, fetchOverview]);

  const handleAuthSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthError(null);
    const isSetup = authStatus?.mode === 'unclaimed' && authStatus.setupEnabled !== false;
    if (authStatus?.mode === 'unconfigured') {
      setAuthError('CONSOLE_ADMIN_PASSWORD não está configurada em produção.');
      return;
    }
    if (passwordInput.length < (isSetup ? 12 : 1)) {
      setAuthError(
        isSetup
          ? 'A senha administrativa inicial deve ter ao menos 12 caracteres.'
          : 'Informe a senha administrativa.',
      );
      return;
    }
    if (isSetup && passwordInput !== passwordConfirm) {
      setAuthError('As senhas não coincidem.');
      return;
    }

    setAuthBusy(true);
    try {
      const endpoint = isSetup ? '/api/auth/setup' : '/api/auth/login';
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Requested-With': 'eda-console',
        },
        body: JSON.stringify({ password: passwordInput }),
      });
      const json = await res.json();
      if (!res.ok || !json.token) {
        setAuthError(json.reason || 'Falha na autenticação.');
        return;
      }
      setPasswordInput('');
      setPasswordConfirm('');
      setAdminToken(String(json.token));
      setAuthStatus({
        configured: true,
        mode: json.mode || (isSetup ? 'claimed' : 'env'),
        authenticated: true,
        role: 'admin',
      });
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : 'Erro ao autenticar.');
    } finally {
      setAuthBusy(false);
    }
  };

  const handleLogout = async () => {
    try {
      await fetch('/api/auth/logout', { method: 'POST', headers: authHeaders() });
    } catch {
      // Clear local memory regardless.
    }
    setAdminToken(null);
    setOverview(null);
    setSelectedTaskId(null);
    setCheckpoints([]);
    setActionResult(null);
    void checkAuthStatus();
  };

  const loadCheckpoints = async (taskId: string) => {
    if (!adminToken) return;
    setSelectedTaskId(taskId);
    try {
      const res = await fetch(`/api/gateway/tasks/${encodeURIComponent(taskId)}/checkpoints`, {
        headers: authHeaders(),
      });
      if (res.status === 401 || res.status === 403) {
        setAdminToken(null);
        return;
      }
      const json = await res.json();
      setCheckpoints(Array.isArray(json.checkpoints) ? json.checkpoints : []);
    } catch {
      setCheckpoints([]);
    }
  };

  const runAction = async (
    key: string,
    title: string,
    url: string,
    body?: Record<string, unknown>,
  ) => {
    setBusyAction(key);
    setErrorMsg(null);
    try {
      const res = await fetch(url, {
        method: 'POST',
        headers: authHeaders(true),
        body: body ? JSON.stringify(body) : '{}',
      });
      if (res.status === 401 || res.status === 403) {
        setAdminToken(null);
        setErrorMsg('Sessão administrativa expirada ou recusada.');
        return;
      }
      const json = await res.json();
      const ok = res.ok && json.ok !== false && json.allPassed !== false && json.accepted !== false;
      setActionResult({ title, ok, data: json });
      await fetchOverview();
      if (json.task?.task_id) {
        await loadCheckpoints(String(json.task.task_id));
      } else if (json.task_id) {
        await loadCheckpoints(String(json.task_id));
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Erro inesperado';
      setErrorMsg(msg);
      setActionResult({ title, ok: false, data: { error: msg } });
    } finally {
      setBusyAction(null);
    }
  };

  const runFullCycle = async () => {
    setBusyAction('full');
    setErrorMsg(null);
    try {
      const submitRes = await fetch('/api/gateway/tasks', {
        method: 'POST',
        headers: authHeaders(true),
        body: JSON.stringify({ instruction }),
      });
      if (submitRes.status === 401 || submitRes.status === 403) {
        setAdminToken(null);
        return;
      }
      const submitJson = await submitRes.json();
      if (!submitRes.ok) throw new Error(submitJson.reason || 'Falha ao enviar tarefa.');

      const workerRes = await fetch('/api/gateway/worker/run-once', {
        method: 'POST',
        headers: authHeaders(true),
        body: JSON.stringify({ worker_id: 'ai-studio-demo-worker' }),
      });
      const workerJson = await workerRes.json();
      setActionResult({
        title: 'Fluxo completo OpenCode → Gateway HTTPS → Worker → Gateway HTTPS',
        ok: workerRes.ok && workerJson.status === 'completed',
        data: { submit: submitJson, worker: workerJson },
      });
      await fetchOverview();
      if (submitJson.task?.task_id) {
        await loadCheckpoints(String(submitJson.task.task_id));
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Falha no fluxo completo.';
      setErrorMsg(msg);
      setActionResult({ title: 'Fluxo completo', ok: false, data: { error: msg } });
    } finally {
      setBusyAction(null);
    }
  };

  const copyTunnelUrl = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      setCopiedTunnel(true);
      setTimeout(() => setCopiedTunnel(false), 1800);
    } catch {
      // Ignore clipboard failure.
    }
  };

  if (loading) {
    return (
      <div className="bg-white border border-slate-200 rounded-md p-8 text-sm text-slate-600">
        Verificando sessão administrativa...
      </div>
    );
  }

  if (!adminToken) {
    if (authStatus?.mode === 'unconfigured') {
      return (
        <div className="max-w-lg mx-auto py-8">
          <div className="bg-white border border-slate-200 rounded-md p-8 space-y-4">
            <div className="flex items-center gap-2 text-xs font-medium text-amber-800">
              <Lock className="w-3.5 h-3.5" />
              <span>Console administrativo bloqueado em produção</span>
            </div>
            <h1 className="text-xl font-semibold tracking-tight text-slate-900">
              CONSOLE_ADMIN_PASSWORD não configurada
            </h1>
            <p className="text-xs leading-relaxed text-slate-600">
              Por segurança, o cadastro público inicial está desabilitado em produção e não existe
              senha padrão. Defina a variável <span className="font-mono">CONSOLE_ADMIN_PASSWORD</span>{' '}
              (separada dos tokens de OpenCode e Worker) nas configurações do servidor para
              habilitar o login administrativo.
            </p>
            <p className="text-xs text-slate-500 pt-2 border-t border-slate-100 leading-relaxed">
              As seis rotas oficiais do Worker (<span className="font-mono">/v1/worker/*</span>)
              permanecem isoladas e autenticadas apenas por{' '}
              <span className="font-mono">KW_GATEWAY_WORKER_TOKEN</span>.
            </p>
          </div>
        </div>
      );
    }

    const isSetup = authStatus?.mode === 'unclaimed' && authStatus.setupEnabled !== false;
    return (
      <div className="max-w-lg mx-auto py-8">
        <div className="bg-white border border-slate-200 rounded-md p-8 space-y-6">
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-xs font-medium text-slate-500">
              <Lock className="w-3.5 h-3.5" />
              <span>Acesso administrativo protegido · Papel separado do Worker</span>
            </div>
            <h1 className="text-xl font-semibold tracking-tight text-slate-900">
              {isSetup ? 'Definir senha administrativa inicial' : 'Entrar no console do Gateway'}
            </h1>
            <p className="text-xs leading-relaxed text-slate-600">
              {isSetup
                ? 'Ambiente de desenvolvimento controlado: a variável CONSOLE_ADMIN_PASSWORD não está definida. Crie uma senha local (mínimo 12 caracteres) para proteger as rotas /api/gateway/*. Em produção, este cadastro inicial fica desabilitado.'
                : 'As rotas administrativas (/api/gateway/overview, /api/gateway/restart, /api/gateway/worker/run-once e túnel HTTPS) exigem autenticação separada das credenciais do Worker.'}
            </p>
          </div>

          <form onSubmit={(e) => void handleAuthSubmit(e)} className="space-y-4">
            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-slate-700">
                {isSetup ? 'Nova senha administrativa (mín. 12 caracteres)' : 'Senha administrativa'}
              </span>
              <input
                type="password"
                autoComplete={isSetup ? 'new-password' : 'current-password'}
                value={passwordInput}
                onChange={(e) => setPasswordInput(e.target.value)}
                className="w-full px-3 py-2 text-sm border border-slate-200 rounded-md bg-white text-slate-900 focus:outline-none focus:ring-2 focus:ring-[#0f4c5c]/30 focus:border-[#0f4c5c]"
                required
              />
            </label>

            {isSetup && (
              <label className="block space-y-1.5">
                <span className="text-xs font-medium text-slate-700">Confirmar senha</span>
                <input
                  type="password"
                  autoComplete="new-password"
                  value={passwordConfirm}
                  onChange={(e) => setPasswordConfirm(e.target.value)}
                  className="w-full px-3 py-2 text-sm border border-slate-200 rounded-md bg-white text-slate-900 focus:outline-none focus:ring-2 focus:ring-[#0f4c5c]/30 focus:border-[#0f4c5c]"
                  required
                />
              </label>
            )}

            {authError && (
              <p className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-md p-3">
                {authError}
              </p>
            )}

            <button
              type="submit"
              disabled={authBusy}
              className="w-full px-4 py-2 text-xs font-medium text-white bg-[#0f4c5c] rounded-md hover:bg-[#0a3642] disabled:opacity-50 transition-colors cursor-pointer"
            >
              {authBusy ? 'Validando...' : isSetup ? 'Salvar e abrir console' : 'Entrar'}
            </button>
          </form>

          <p className="text-xs text-slate-500 pt-2 border-t border-slate-100 leading-relaxed">
            O token de sessão fica apenas na memória desta aba (nunca em localStorage). Ao publicar,
            defina CONSOLE_ADMIN_PASSWORD, OPENCODE_GATEWAY_TOKEN e KW_GATEWAY_WORKER_TOKEN em
            Settings → Secrets.
          </p>
        </div>
      </div>
    );
  }

  const gw = overview?.gateway;
  const tun = overview?.tunnel;
  const st = overview?.storage;
  const tasks = overview?.tasks ?? [];
  const auditEvents = overview?.auditEvents ?? [];
  const queuedCount = tasks.filter((t) => t.status === 'queued').length;
  const completedCount = tasks.filter((t) => t.status === 'completed').length;

  return (
    <div className="space-y-8">
      <section className="flex flex-col lg:flex-row lg:items-end lg:justify-between gap-6 pb-6 border-b border-slate-200">
        <div className="space-y-2 max-w-2xl">
          <p className="text-xs font-medium text-slate-500">
            Console autenticado · Escopo demonstrativo demo_noop · SQLiteTaskStore
          </p>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-slate-900">
            Console do Gateway HTTPS e Worker
          </h1>
          <p className="text-sm leading-relaxed text-slate-600">
            Gerencie tarefas controladas como OpenCode, abra o túnel temporário gratuito
            Cloudflare (TLS verificado com --origin-ca-pool), reinicie o Gateway e teste a
            recuperação de leases interrompidas.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <button
            type="button"
            disabled={busyAction !== null}
            onClick={() => void runFullCycle()}
            className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-[#0f4c5c] rounded-md hover:bg-[#0a3642] disabled:opacity-50 transition-colors cursor-pointer whitespace-nowrap shrink-0"
          >
            <Play className="w-3.5 h-3.5" />
            {busyAction === 'full' ? 'Executando...' : 'Executar fluxo demo_noop'}
          </button>
          <button
            type="button"
            disabled={busyAction !== null}
            onClick={() => void fetchOverview()}
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-md hover:bg-slate-50 disabled:opacity-50 transition-colors cursor-pointer whitespace-nowrap shrink-0"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Atualizar
          </button>
          <button
            type="button"
            onClick={() => void handleLogout()}
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-md hover:bg-slate-50 transition-colors cursor-pointer whitespace-nowrap shrink-0"
          >
            <LogOut className="w-3.5 h-3.5" />
            Sair
          </button>
        </div>
      </section>

      {errorMsg && (
        <div className="p-4 bg-red-50 border border-red-200 rounded-md text-xs text-red-800">
          {errorMsg}
        </div>
      )}

      {/* Key Metrics Grid */}
      <section className="grid grid-cols-2 lg:grid-cols-4 border border-slate-200 rounded-md bg-white divide-y lg:divide-y-0 lg:divide-x divide-slate-200">
        <div className="p-5 space-y-1">
          <p className="text-xs text-slate-500">Gateway HTTPS Python</p>
          <p className="text-lg font-semibold text-slate-900 tabular-nums">
            {gw?.running ? `Ativo · PID ${gw.pid}` : 'Parado'}
          </p>
          <p className="text-xs text-slate-500 tabular-nums">
            {gw?.restartCount ?? 0} reinício(s) · TLS 1.2+
          </p>
        </div>
        <div className="p-5 space-y-1">
          <p className="text-xs text-slate-500">Persistência SQLiteTaskStore</p>
          <p className="text-lg font-semibold text-slate-900 tabular-nums">
            {st?.exists ? formatBytes(st.sizeBytes) : 'Aguardando'}
          </p>
          <p className="text-xs text-slate-500 tabular-nums">
            WAL {formatBytes(st?.walSizeBytes ?? 0)} · modo {st?.fileMode ?? '-'}
          </p>
        </div>
        <div className="p-5 space-y-1">
          <p className="text-xs text-slate-500">Tarefas registradas</p>
          <p className="text-lg font-semibold text-slate-900 tabular-nums">{tasks.length}</p>
          <p className="text-xs text-slate-500 tabular-nums">
            {queuedCount} na fila · {completedCount} concluída(s)
          </p>
        </div>
        <div className="p-5 space-y-1">
          <p className="text-xs text-slate-500">Eventos de auditoria</p>
          <p className="text-lg font-semibold text-slate-900 tabular-nums">
            {overview?.auditTotalCount ?? 0}
          </p>
          <p className="text-xs text-slate-500">
            Admin: {gw?.tokenSource.admin === 'env' ? 'Secret' : 'hash local'}
          </p>
        </div>
      </section>

      {/* Cloudflare Quick Tunnel Control (TLS verified end-to-end) */}
      <section className="bg-white border border-slate-200 rounded-md p-6 flex flex-col md:flex-row md:items-center md:justify-between gap-4">
        <div className="space-y-1 max-w-2xl">
          <div className="flex items-center gap-2 text-xs font-medium text-slate-900">
            <Globe className="w-3.5 h-3.5 text-[#0f4c5c]" />
            <span>Túnel HTTPS temporário Cloudflare (cloudflared)</span>
          </div>
          <p className="text-xs text-slate-600 leading-relaxed">
            Expõe apenas o Gateway HTTPS Python (nunca este console administrativo) usando
            <span className="font-mono"> --origin-ca-pool</span> e
            <span className="font-mono"> --protocol http2</span>. Certificado verificado ponta a
            ponta, sem <span className="font-mono">--no-tls-verify</span> e sem custos.
          </p>
          {tun?.publicUrl && (
            <div className="flex items-center gap-2 pt-2">
              <code className="px-2.5 py-1 text-xs bg-slate-50 border border-slate-200 rounded text-slate-900 truncate max-w-md">
                {tun.publicUrl}
              </code>
              <button
                type="button"
                onClick={() => void copyTunnelUrl(tun.publicUrl!)}
                className="inline-flex items-center gap-1 px-2.5 py-1 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded hover:bg-slate-50 cursor-pointer whitespace-nowrap shrink-0"
              >
                {copiedTunnel ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
                {copiedTunnel ? 'Copiado' : 'Copiar'}
              </button>
              <span className="text-xs text-slate-500">
                {tun.registered ? 'Registrado' : 'Conectando'}
              </span>
            </div>
          )}
          {tun?.urlChanged && (
            <p className="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded px-2.5 py-1.5 mt-2">
              A URL temporária do túnel mudou. Atualize <span className="font-mono">KW_GATEWAY_BASE_URL</span>{' '}
              no Kaggle Secrets antes de executar o Worker.
            </p>
          )}
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {!tun?.running ? (
            <button
              type="button"
              disabled={busyAction !== null || !tun?.binaryAvailable}
              onClick={() =>
                void runAction(
                  'tunnel-start',
                  'Iniciar túnel Cloudflare HTTPS (TLS verificado)',
                  '/api/gateway/tunnel/start',
                )
              }
              className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-white bg-[#0f4c5c] rounded-md hover:bg-[#0a3642] disabled:opacity-50 cursor-pointer whitespace-nowrap shrink-0"
            >
              <Globe className="w-3.5 h-3.5" />
              {busyAction === 'tunnel-start' ? 'Abrindo...' : 'Iniciar túnel HTTPS'}
            </button>
          ) : (
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() =>
                void runAction(
                  'tunnel-stop',
                  'Encerrar túnel Cloudflare HTTPS',
                  '/api/gateway/tunnel/stop',
                )
              }
              className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-800 bg-white border border-slate-200 rounded-md hover:bg-slate-50 disabled:opacity-50 cursor-pointer whitespace-nowrap shrink-0"
            >
              <Square className="w-3.5 h-3.5" />
              {busyAction === 'tunnel-stop' ? 'Parando...' : 'Encerrar túnel'}
            </button>
          )}
        </div>
      </section>

      {/* Interactive Control Strip */}
      <section className="bg-white border border-slate-200 rounded-md p-6 space-y-4">
        <div className="flex flex-col md:flex-row gap-3">
          <label className="flex-1 space-y-1.5">
            <span className="text-xs font-medium text-slate-700">
              Instrução demonstrativa (task_kind: demo_noop)
            </span>
            <input
              type="text"
              value={instruction}
              onChange={(e) => setInstruction(e.target.value)}
              maxLength={500}
              className="w-full px-3 py-2 text-sm border border-slate-200 rounded-md bg-white text-slate-900 focus:outline-none focus:ring-2 focus:ring-[#0f4c5c]/30 focus:border-[#0f4c5c]"
            />
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-2 pt-1">
          <button
            type="button"
            disabled={busyAction !== null}
            onClick={() =>
              void runAction('submit', 'Submissão OpenCode → Gateway HTTPS', '/api/gateway/tasks', {
                instruction,
              })
            }
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-800 bg-white border border-slate-200 rounded-md hover:bg-slate-50 disabled:opacity-50 cursor-pointer whitespace-nowrap shrink-0"
          >
            <Send className="w-3.5 h-3.5" />
            {busyAction === 'submit' ? 'Enviando...' : 'Enviar tarefa'}
          </button>

          <button
            type="button"
            disabled={busyAction !== null}
            onClick={() =>
              void runAction(
                'worker',
                'Execução Worker (claim → checkpoint → complete)',
                '/api/gateway/worker/run-once',
                { worker_id: 'ai-studio-demo-worker' },
              )
            }
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-800 bg-white border border-slate-200 rounded-md hover:bg-slate-50 disabled:opacity-50 cursor-pointer whitespace-nowrap shrink-0"
          >
            <Play className="w-3.5 h-3.5" />
            {busyAction === 'worker' ? 'Executando...' : 'Executar Worker'}
          </button>

          <button
            type="button"
            disabled={busyAction !== null}
            onClick={() =>
              void runAction(
                'restart',
                'Reinicialização real do Gateway HTTPS (mesmo SQLite)',
                '/api/gateway/restart',
              )
            }
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-800 bg-white border border-slate-200 rounded-md hover:bg-slate-50 disabled:opacity-50 cursor-pointer whitespace-nowrap shrink-0"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            {busyAction === 'restart' ? 'Reiniciando...' : 'Reiniciar Gateway'}
          </button>

          <button
            type="button"
            disabled={busyAction !== null}
            onClick={() =>
              void runAction(
                'recovery',
                'Drill de recuperação de tarefa interrompida',
                '/api/gateway/simulate-recovery',
              )
            }
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-800 bg-white border border-slate-200 rounded-md hover:bg-slate-50 disabled:opacity-50 cursor-pointer whitespace-nowrap shrink-0"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            {busyAction === 'recovery' ? 'Testando...' : 'Testar recuperação'}
          </button>

          <button
            type="button"
            disabled={busyAction !== null}
            onClick={() =>
              void runAction(
                'inspect',
                'Preflight e autoteste AST seguro do Agent S3',
                '/api/gateway/inspect-env',
              )
            }
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-800 bg-white border border-slate-200 rounded-md hover:bg-slate-50 disabled:opacity-50 cursor-pointer whitespace-nowrap shrink-0"
          >
            <ShieldCheck className="w-3.5 h-3.5" />
            {busyAction === 'inspect' ? 'Verificando...' : 'Verificar Agent S3'}
          </button>

          <button
            type="button"
            disabled={busyAction !== null}
            onClick={() => {
              void (async () => {
                setBusyAction('readiness');
                setErrorMsg(null);
                try {
                  const res = await fetch('/api/gateway/readiness', { headers: authHeaders() });
                  if (res.status === 401 || res.status === 403) {
                    setAdminToken(null);
                    setErrorMsg('Sessão administrativa expirada ou recusada.');
                    return;
                  }
                  const json = await res.json();
                  setActionResult({
                    title: 'Diagnóstico de prontidão (sem revelar segredos)',
                    ok:
                      res.ok &&
                      json.checks?.gatewayHttps === 'CONEXÃO APROVADA' &&
                      json.checks?.tlsCertificate === 'TLS APROVADO' &&
                      json.checks?.workerAuth === 'CONEXÃO APROVADA' &&
                      json.checks?.opencodeAuth === 'CONEXÃO APROVADA',
                    data: json,
                  });
                } catch (err) {
                  setErrorMsg(err instanceof Error ? err.message : 'Falha ao verificar prontidão.');
                } finally {
                  setBusyAction(null);
                }
              })();
            }}
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-800 bg-white border border-slate-200 rounded-md hover:bg-slate-50 disabled:opacity-50 cursor-pointer whitespace-nowrap shrink-0"
          >
            <ShieldCheck className="w-3.5 h-3.5" />
            {busyAction === 'readiness' ? 'Validando...' : 'Verificar prontidão'}
          </button>

          <button
            type="button"
            disabled={busyAction !== null}
            onClick={() =>
              void runAction(
                'tests',
                'Suítes automatizadas Python (gateway_bridge, kaggle_worker, scripts/ci)',
                '/api/gateway/tests/run',
              )
            }
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-800 bg-white border border-slate-200 rounded-md hover:bg-slate-50 disabled:opacity-50 cursor-pointer whitespace-nowrap shrink-0"
          >
            <CheckSquare className="w-3.5 h-3.5" />
            {busyAction === 'tests' ? 'Rodando...' : 'Rodar testes'}
          </button>
        </div>

        {actionResult && (
          <div className="pt-4 border-t border-slate-200 space-y-2">
            <div className="flex items-center justify-between gap-4 text-xs">
              <span className="font-medium text-slate-900">{actionResult.title}</span>
              <span
                className={actionResult.ok ? 'text-emerald-700 font-medium' : 'text-red-700 font-medium'}
              >
                {actionResult.ok ? 'Sucesso' : 'Atenção'}
              </span>
            </div>
            <pre className="p-3 bg-slate-950 text-slate-100 rounded-md text-xs overflow-x-auto max-h-72 font-mono">
              {JSON.stringify(actionResult.data, null, 2)}
            </pre>
          </div>
        )}
      </section>

      {/* Tasks & Audit Table */}
      <section className="space-y-4">
        <div className="flex items-center justify-between gap-4">
          <div className="flex items-center gap-1 p-1 bg-slate-100 rounded-md">
            <button
              type="button"
              onClick={() => setPanelTab('tasks')}
              className={`px-3 py-1.5 text-xs font-medium rounded transition-colors cursor-pointer whitespace-nowrap shrink-0 ${
                panelTab === 'tasks'
                  ? 'bg-white text-slate-900 shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Tarefas ({tasks.length})
            </button>
            <button
              type="button"
              onClick={() => setPanelTab('audit')}
              className={`px-3 py-1.5 text-xs font-medium rounded transition-colors cursor-pointer whitespace-nowrap shrink-0 ${
                panelTab === 'audit'
                  ? 'bg-white text-slate-900 shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Auditoria ({overview?.auditTotalCount ?? 0})
            </button>
          </div>
          {st?.relativePath && (
            <span className="text-xs text-slate-500 font-mono truncate max-w-xs">
              {st.relativePath}
            </span>
          )}
        </div>

        {panelTab === 'tasks' ? (
          <div className="bg-white border border-slate-200 rounded-md overflow-x-auto">
            {tasks.length === 0 ? (
              <div className="p-8 text-center space-y-2">
                <p className="text-sm font-medium text-slate-800">Nenhuma tarefa registrada ainda</p>
                <p className="text-xs text-slate-500">
                  Clique em &ldquo;Executar fluxo demo_noop&rdquo; para testar envio, execução e
                  persistência em SQLiteTaskStore.
                </p>
              </div>
            ) : (
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                    <th className="py-2.5 px-4 font-medium">ID da tarefa</th>
                    <th className="py-2.5 px-4 font-medium">Estado</th>
                    <th className="py-2.5 px-4 font-medium">Worker</th>
                    <th className="py-2.5 px-4 font-medium text-right">Tentativa</th>
                    <th className="py-2.5 px-4 font-medium text-right">Geração</th>
                    <th className="py-2.5 px-4 font-medium text-right">Checkpoints</th>
                    <th className="py-2.5 px-4 font-medium text-right">Atualização</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {tasks.map((t) => {
                    const stInfo = STATUS_LABEL[t.status] ?? {
                      label: t.status,
                      color: 'text-slate-700',
                    };
                    const isSelected = selectedTaskId === t.task_id;
                    return (
                      <tr
                        key={t.task_id}
                        onClick={() => void loadCheckpoints(t.task_id)}
                        className={`cursor-pointer transition-colors ${
                          isSelected ? 'bg-slate-50' : 'hover:bg-slate-50'
                        }`}
                      >
                        <td className="py-2.5 px-4 font-mono text-slate-900">{t.task_id}</td>
                        <td className={`py-2.5 px-4 font-medium ${stInfo.color}`}>{stInfo.label}</td>
                        <td className="py-2.5 px-4 text-slate-600">{t.lease_owner || '—'}</td>
                        <td className="py-2.5 px-4 text-right tabular-nums text-slate-700">
                          {t.attempt}
                        </td>
                        <td className="py-2.5 px-4 text-right tabular-nums text-slate-700">
                          {t.lease_generation}
                        </td>
                        <td className="py-2.5 px-4 text-right tabular-nums text-slate-700">
                          {t.checkpoint_count}
                        </td>
                        <td className="py-2.5 px-4 text-right tabular-nums text-slate-500">
                          {formatTime(t.updated_at_epoch)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        ) : (
          <div className="bg-white border border-slate-200 rounded-md overflow-x-auto">
            {auditEvents.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500">
                Sem eventos de auditoria ainda.
              </div>
            ) : (
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                    <th className="py-2.5 px-4 font-medium">Hora</th>
                    <th className="py-2.5 px-4 font-medium">Evento</th>
                    <th className="py-2.5 px-4 font-medium">Ator</th>
                    <th className="py-2.5 px-4 font-medium">Rota</th>
                    <th className="py-2.5 px-4 font-medium text-right">HTTP</th>
                    <th className="py-2.5 px-4 font-medium">Resultado</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {[...auditEvents].reverse().map((ev, idx) => (
                    <tr key={`${ev.timestamp_epoch}-${idx}`} className="hover:bg-slate-50">
                      <td className="py-2 px-4 tabular-nums text-slate-500">
                        {formatTime(ev.timestamp_epoch)}
                      </td>
                      <td className="py-2 px-4 font-mono text-slate-900">{ev.event}</td>
                      <td className="py-2 px-4 text-slate-700">{ev.actor}</td>
                      <td className="py-2 px-4 font-mono text-slate-600">{ev.route}</td>
                      <td className="py-2 px-4 text-right tabular-nums text-slate-700">
                        {ev.status_code}
                      </td>
                      <td className="py-2 px-4 text-slate-700">{ev.outcome}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {selectedTaskId && (
          <div className="bg-white border border-slate-200 rounded-md p-5 space-y-3">
            <div className="flex items-center justify-between gap-4">
              <p className="text-xs font-medium text-slate-900">
                Checkpoints verificados (SHA-256) ·{' '}
                <span className="font-mono text-slate-600">{selectedTaskId}</span>
              </p>
              <span className="text-xs text-slate-500 tabular-nums">
                {checkpoints.length} registro(s)
              </span>
            </div>
            {checkpoints.length === 0 ? (
              <p className="text-xs text-slate-500">
                Esta tarefa ainda não gravou checkpoints no Gateway.
              </p>
            ) : (
              <pre className="p-3 bg-slate-950 text-slate-100 rounded-md text-xs overflow-x-auto max-h-60 font-mono">
                {JSON.stringify(checkpoints, null, 2)}
              </pre>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
