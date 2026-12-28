import { useCallback, useEffect, useState } from 'react';
import { Play, RefreshCw, RotateCcw, Send, ShieldCheck, CheckSquare } from 'lucide-react';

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

interface OverviewResponse {
  gateway: {
    running: boolean;
    pid: number | null;
    loopbackUrl: string | null;
    startedAt: string | null;
    restartCount: number;
    lastError: string | null;
    tlsMode: string;
    tokenSource: { opencode: string; worker: string };
  };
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

  const fetchOverview = useCallback(async () => {
    try {
      setErrorMsg(null);
      const res = await fetch('/api/gateway/overview');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const json = (await res.json()) as OverviewResponse;
      setOverview(json);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Falha ao consultar o Gateway.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchOverview();
  }, [fetchOverview]);

  const loadCheckpoints = async (taskId: string) => {
    setSelectedTaskId(taskId);
    try {
      const res = await fetch(`/api/gateway/tasks/${encodeURIComponent(taskId)}/checkpoints`);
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
        headers: { 'Content-Type': 'application/json' },
        body: body ? JSON.stringify(body) : '{}',
      });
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
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ instruction }),
      });
      const submitJson = await submitRes.json();
      if (!submitRes.ok) throw new Error(submitJson.reason || 'Falha ao enviar tarefa.');

      const workerRes = await fetch('/api/gateway/worker/run-once', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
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

  const gw = overview?.gateway;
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
            Execução ao vivo · Google AI Studio · Escopo demonstrativo demo_noop
          </p>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-slate-900">
            Console do Gateway HTTPS e Worker
          </h1>
          <p className="text-sm leading-relaxed text-slate-600">
            Envia tarefas controladas como OpenCode, executa o ciclo real do Worker sobre HTTPS com
            SQLiteTaskStore, reinicia o processo do Gateway e testa a recuperação de leases
            interrompidas sem custos ou ações externas.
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
        </div>
      </section>

      {errorMsg && (
        <div className="p-4 bg-red-50 border border-red-200 rounded-md text-xs text-red-800">
          {errorMsg}
        </div>
      )}

      {/* Key Metrics Grid — single elevation, hairline borders, tabular numerals */}
      <section className="grid grid-cols-2 lg:grid-cols-4 border border-slate-200 rounded-md bg-white divide-y lg:divide-y-0 lg:divide-x divide-slate-200">
        <div className="p-5 space-y-1">
          <p className="text-xs text-slate-500">Gateway HTTPS Python</p>
          <p className="text-lg font-semibold text-slate-900 tabular-nums">
            {loading ? '...' : gw?.running ? `Ativo · PID ${gw.pid}` : 'Parado'}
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
            Tokens: {gw?.tokenSource.opencode === 'env' ? 'Secrets' : 'efêmeros em memória'}
          </p>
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
              <span className={actionResult.ok ? 'text-emerald-700 font-medium' : 'text-red-700 font-medium'}>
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
