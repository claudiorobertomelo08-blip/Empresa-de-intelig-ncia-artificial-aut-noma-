import express, { type Request, type Response } from 'express';
import { execFile, spawn, type ChildProcess } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import https from 'node:https';
import net from 'node:net';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import dotenv from 'dotenv';

dotenv.config();

const execFileAsync = promisify(execFile);
const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const PORT = Number(process.env.PORT || 3000);
const HOST = '0.0.0.0';
const MAX_BODY_BYTES = 65_536;
const RUNTIME_DIR = path.resolve(__dirname, '.runtime');
const TLS_DIR = path.join(RUNTIME_DIR, 'tls');
const CERT_PATH = path.join(TLS_DIR, 'cert.pem');
const KEY_PATH = path.join(TLS_DIR, 'key.pem');
const DB_PATH = path.resolve(
  process.env.GATEWAY_DB_PATH
    ? process.env.GATEWAY_DB_PATH
    : path.join(RUNTIME_DIR, 'gateway_state.sqlite3'),
);

const OFFICIAL_WORKER_ROUTES = new Set<string>([
  '/v1/worker/claim',
  '/v1/worker/heartbeat',
  '/v1/worker/checkpoint',
  '/v1/worker/complete',
  '/v1/worker/fail',
  '/v1/worker/release',
]);

const ALLOWED_NOTEBOOKS: Record<string, string> = {
  'kaggle_worker_live_demo.ipynb': path.resolve(
    __dirname,
    'kaggle_worker',
    'notebooks',
    'kaggle_worker_live_demo.ipynb',
  ),
  'colab_worker_runner.ipynb': path.resolve(
    __dirname,
    'kaggle_worker',
    'notebooks',
    'colab_worker_runner.ipynb',
  ),
  'kaggle_worker_base.ipynb': path.resolve(
    __dirname,
    'kaggle_worker',
    'notebooks',
    'kaggle_worker_base.ipynb',
  ),
};
const NOTEBOOKS_BASE_DIR = path.resolve(__dirname, 'kaggle_worker', 'notebooks');

// Secrets stay strictly in server memory (never exposed to browser or CLI argv).
const opencodeEnvSet = Boolean(process.env.OPENCODE_GATEWAY_TOKEN?.trim());
const workerEnvSet = Boolean(process.env.KW_GATEWAY_WORKER_TOKEN?.trim());
const OPENCODE_TOKEN =
  process.env.OPENCODE_GATEWAY_TOKEN?.trim() || crypto.randomBytes(32).toString('base64url');
const WORKER_TOKEN =
  process.env.KW_GATEWAY_WORKER_TOKEN?.trim() || crypto.randomBytes(32).toString('base64url');

interface GatewayRuntimeState {
  process: ChildProcess | null;
  port: number | null;
  pid: number | null;
  startedAt: string | null;
  restartCount: number;
  lastError: string | null;
  certPem: Buffer | null;
}

const gwState: GatewayRuntimeState = {
  process: null,
  port: null,
  pid: null,
  startedAt: null,
  restartCount: 0,
  lastError: null,
  certPem: null,
};

function ensureSafeDirs(): void {
  fs.mkdirSync(RUNTIME_DIR, { recursive: true, mode: 0o700 });
  fs.mkdirSync(TLS_DIR, { recursive: true, mode: 0o700 });
}

async function ensureTlsCertificate(): Promise<{ certPath: string; keyPath: string; certPem: Buffer }> {
  ensureSafeDirs();
  if (!fs.existsSync(CERT_PATH) || !fs.existsSync(KEY_PATH)) {
    await execFileAsync(
      'openssl',
      [
        'req',
        '-x509',
        '-newkey',
        'rsa:2048',
        '-nodes',
        '-keyout',
        KEY_PATH,
        '-out',
        CERT_PATH,
        '-days',
        '7',
        '-subj',
        '/CN=127.0.0.1',
        '-addext',
        'subjectAltName=IP:127.0.0.1,DNS:localhost',
      ],
      { timeout: 15_000 },
    );
    fs.chmodSync(KEY_PATH, 0o600);
    fs.chmodSync(CERT_PATH, 0o644);
  }
  const certPem = fs.readFileSync(CERT_PATH);
  gwState.certPem = certPem;
  return { certPath: CERT_PATH, keyPath: KEY_PATH, certPem };
}

function getFreePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const addr = srv.address();
      if (!addr || typeof addr === 'string') {
        srv.close(() => reject(new Error('Falha ao alocar porta loopback.')));
        return;
      }
      const chosen = addr.port;
      srv.close(() => resolve(chosen));
    });
  });
}

function requestGatewayHttps(options: {
  method: 'GET' | 'POST';
  path: string;
  bearerToken?: string;
  workerId?: string;
  body?: unknown;
  timeoutMs?: number;
}): Promise<{ status: number; data: Record<string, unknown>; contentType: string }> {
  if (!gwState.port || !gwState.certPem) {
    return Promise.reject(new Error('Gateway HTTPS Python não está em execução.'));
  }
  const payloadStr = options.body !== undefined ? JSON.stringify(options.body) : undefined;
  const headers: Record<string, string | number> = {
    Accept: 'application/json',
  };
  if (options.bearerToken) {
    headers.Authorization = `Bearer ${options.bearerToken}`;
  }
  if (options.workerId) {
    headers['X-Worker-Id'] = options.workerId;
  }
  if (payloadStr !== undefined) {
    headers['Content-Type'] = 'application/json';
    headers['Content-Length'] = Buffer.byteLength(payloadStr, 'utf8');
  }

  return new Promise((resolve, reject) => {
    const req = https.request(
      {
        hostname: '127.0.0.1',
        port: gwState.port!,
        path: options.path,
        method: options.method,
        ca: gwState.certPem!,
        rejectUnauthorized: true,
        timeout: options.timeoutMs ?? 12_000,
        headers,
      },
      (res) => {
        const chunks: Buffer[] = [];
        let totalBytes = 0;
        res.on('data', (chunk: Buffer) => {
          totalBytes += chunk.length;
          if (totalBytes <= 1_048_576) {
            chunks.push(chunk);
          }
        });
        res.on('end', () => {
          const raw = Buffer.concat(chunks).toString('utf8');
          const contentType = String(res.headers['content-type'] || 'application/json');
          let parsed: Record<string, unknown> = {};
          try {
            const maybe = raw ? JSON.parse(raw) : {};
            parsed =
              maybe && typeof maybe === 'object' && !Array.isArray(maybe)
                ? (maybe as Record<string, unknown>)
                : { raw: maybe };
          } catch {
            parsed = { raw_text: raw.slice(0, 500) };
          }
          resolve({ status: res.statusCode ?? 500, data: parsed, contentType });
        });
      },
    );
    req.on('timeout', () => {
      req.destroy(new Error('Timeout ao comunicar com Gateway HTTPS.'));
    });
    req.on('error', reject);
    if (payloadStr !== undefined) {
      req.write(payloadStr);
    }
    req.end();
  });
}

async function waitForGatewayReady(timeoutMs = 8_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const resp = await requestGatewayHttps({ method: 'GET', path: '/healthz', timeoutMs: 1_500 });
      if (resp.status === 200) {
        return;
      }
    } catch {
      // Wait for startup.
    }
    await new Promise((r) => setTimeout(r, 150));
  }
  throw new Error('Gateway HTTPS Python não respondeu /healthz dentro do prazo.');
}

async function stopPythonGateway(): Promise<void> {
  const proc = gwState.process;
  gwState.process = null;
  gwState.port = null;
  gwState.pid = null;
  if (!proc || proc.exitCode !== null) {
    return;
  }
  await new Promise<void>((resolve) => {
    const timer = setTimeout(() => {
      try {
        proc.kill('SIGKILL');
      } catch {
        // Ignore already-dead process.
      }
      resolve();
    }, 3_000);
    proc.once('exit', () => {
      clearTimeout(timer);
      resolve();
    });
    try {
      proc.kill('SIGTERM');
    } catch {
      clearTimeout(timer);
      resolve();
    }
  });
}

async function startPythonGateway(isRestart = false): Promise<void> {
  await stopPythonGateway();
  const { certPath, keyPath } = await ensureTlsCertificate();
  const freePort = await getFreePort();

  const child = spawn(
    'python3',
    [
      '-m',
      'gateway_bridge.cli',
      'serve',
      '--host',
      '127.0.0.1',
      '--port',
      String(freePort),
      '--db-path',
      DB_PATH,
    ],
    {
      cwd: __dirname,
      stdio: ['ignore', 'pipe', 'pipe'],
      env: {
        ...process.env,
        PYTHONDONTWRITEBYTECODE: '1',
        OPENCODE_GATEWAY_TOKEN: OPENCODE_TOKEN,
        KW_GATEWAY_WORKER_TOKEN: WORKER_TOKEN,
        GATEWAY_TLS_CERT: certPath,
        GATEWAY_TLS_KEY: keyPath,
        GATEWAY_DB_PATH: DB_PATH,
      },
    },
  );

  gwState.process = child;
  gwState.port = freePort;
  gwState.pid = child.pid ?? null;
  gwState.startedAt = new Date().toISOString();
  gwState.lastError = null;
  if (isRestart) {
    gwState.restartCount += 1;
  }

  let stderrBuf = '';
  child.stderr?.on('data', (chunk: Buffer) => {
    stderrBuf = (stderrBuf + chunk.toString('utf8')).slice(-2000);
  });
  child.on('exit', (code) => {
    if (gwState.process === child) {
      gwState.process = null;
      gwState.port = null;
      gwState.pid = null;
      if (code !== 0 && code !== null) {
        gwState.lastError = `Gateway Python encerrou com código ${code}. ${stderrBuf.trim()}`;
      }
    }
  });

  await waitForGatewayReady();
}

function getDbStats(): {
  exists: boolean;
  sizeBytes: number;
  walSizeBytes: number;
  fileMode: string | null;
  relativePath: string;
} {
  const rel = path.relative(__dirname, DB_PATH);
  if (!fs.existsSync(DB_PATH)) {
    return { exists: false, sizeBytes: 0, walSizeBytes: 0, fileMode: null, relativePath: rel };
  }
  const st = fs.statSync(DB_PATH);
  const walPath = `${DB_PATH}-wal`;
  const walSizeBytes = fs.existsSync(walPath) ? fs.statSync(walPath).size : 0;
  return {
    exists: true,
    sizeBytes: st.size,
    walSizeBytes,
    fileMode: `0${(st.mode & 0o777).toString(8)}`,
    relativePath: rel,
  };
}

function extractWorkerBearer(header: string | undefined): string | undefined {
  if (!header) return undefined;
  const parts = header.trim().split(' ');
  if (parts.length !== 2 || parts[0].toLowerCase() !== 'bearer' || !parts[1]) return undefined;
  return parts[1];
}

function safeIdOrFallback(value: unknown, fallback: string): string {
  if (typeof value !== 'string') return fallback;
  const trimmed = value.trim();
  if (/^[A-Za-z0-9._:-]{1,128}$/.test(trimmed)) return trimmed;
  return fallback;
}

async function runPythonCliJson(args: string[], extraEnv: Record<string, string> = {}, timeoutMs = 45_000) {
  const res = await execFileAsync('python3', ['-m', 'gateway_bridge.cli', ...args], {
    cwd: __dirname,
    timeout: timeoutMs,
    maxBuffer: 2 * 1024 * 1024,
    env: {
      ...process.env,
      PYTHONDONTWRITEBYTECODE: '1',
      ...extraEnv,
    },
  });
  return JSON.parse(res.stdout);
}

async function bootstrap() {
  const app = express();
  app.disable('x-powered-by');
  app.set('trust proxy', true);
  app.use(express.json({ limit: `${MAX_BODY_BYTES}b` }));

  // Start the real Python HTTPS Gateway backed by SQLiteTaskStore.
  try {
    await startPythonGateway(false);
  } catch (err) {
    gwState.lastError = err instanceof Error ? err.message : String(err);
    console.error('[gateway-supervisor] Falha inicial:', gwState.lastError);
  }

  // Public minimal health endpoint
  app.get('/healthz', async (_req: Request, res: Response) => {
    try {
      const gw = await requestGatewayHttps({ method: 'GET', path: '/healthz', timeoutMs: 2_000 });
      res.status(gw.status).json({
        ...gw.data,
        gateway_pid: gwState.pid,
        storage_backend: 'SQLiteTaskStore',
      });
    } catch {
      res.status(503).json({ status: 'degraded', service: 'eda-gateway-supervisor' });
    }
  });

  // Official 6 Worker routes proxied verbatim over verified HTTPS to Python Gateway.
  // Caller MUST authenticate with Authorization: Bearer <KW_GATEWAY_WORKER_TOKEN>.
  for (const route of OFFICIAL_WORKER_ROUTES) {
    app.post(route, async (req: Request, res: Response) => {
      const bearer = extractWorkerBearer(req.headers.authorization);
      const workerIdHeader = req.headers['x-worker-id'];
      const workerId = typeof workerIdHeader === 'string' ? workerIdHeader : undefined;
      try {
        const upstream = await requestGatewayHttps({
          method: 'POST',
          path: route,
          bearerToken: bearer,
          workerId,
          body: req.body ?? {},
          timeoutMs: 15_000,
        });
        res.setHeader('Cache-Control', 'no-store');
        res.setHeader('X-Content-Type-Options', 'nosniff');
        res.status(upstream.status).json(upstream.data);
      } catch (err) {
        res.status(502).json({
          accepted: false,
          error_code: 'gateway_upstream_error',
          reason: err instanceof Error ? err.message : 'Erro ao encaminhar ao Gateway.',
        });
      }
    });
  }

  // Control Console API — OpenCode & Worker tokens remain strictly on the server.
  app.get('/api/gateway/overview', async (_req: Request, res: Response) => {
    const db = getDbStats();
    const baseInfo = {
      gateway: {
        running: Boolean(gwState.pid && gwState.port),
        pid: gwState.pid,
        loopbackUrl: gwState.port ? `https://127.0.0.1:${gwState.port}` : null,
        startedAt: gwState.startedAt,
        restartCount: gwState.restartCount,
        lastError: gwState.lastError,
        tlsMode: 'TLS 1.2+ (certificado efêmero local verificado)',
        tokenSource: {
          opencode: opencodeEnvSet ? 'env' : 'ephemeral_memory',
          worker: workerEnvSet ? 'env' : 'ephemeral_memory',
        },
        officialWorkerRoutes: Array.from(OFFICIAL_WORKER_ROUTES),
      },
      storage: {
        backend: 'SQLiteTaskStore',
        ...db,
      },
      publicBaseUrlHint: process.env.APP_URL || null,
    };

    if (!gwState.pid || !gwState.port) {
      res.json({ ...baseInfo, tasks: [], auditEvents: [], auditTotalCount: 0 });
      return;
    }

    try {
      const [tasksResp, auditResp] = await Promise.all([
        requestGatewayHttps({
          method: 'GET',
          path: '/v1/opencode/tasks',
          bearerToken: OPENCODE_TOKEN,
        }),
        requestGatewayHttps({
          method: 'GET',
          path: '/v1/opencode/audit',
          bearerToken: OPENCODE_TOKEN,
        }),
      ]);
      res.json({
        ...baseInfo,
        tasks: Array.isArray(tasksResp.data.tasks) ? tasksResp.data.tasks : [],
        auditEvents: Array.isArray(auditResp.data.events) ? auditResp.data.events : [],
        auditTotalCount: Number(auditResp.data.total_count ?? 0),
      });
    } catch (err) {
      res.json({
        ...baseInfo,
        gateway: {
          ...baseInfo.gateway,
          lastError: err instanceof Error ? err.message : 'Falha ao consultar Gateway.',
        },
        tasks: [],
        auditEvents: [],
        auditTotalCount: 0,
      });
    }
  });

  app.post('/api/gateway/tasks', async (req: Request, res: Response) => {
    const raw = req.body && typeof req.body === 'object' ? (req.body as Record<string, unknown>) : {};
    const suffix = crypto.randomBytes(4).toString('hex');
    const instruction =
      typeof raw.instruction === 'string' && raw.instruction.trim()
        ? raw.instruction.trim().slice(0, 500)
        : 'Validar comunicacao OpenCode -> Gateway HTTPS -> Worker sem acoes externas.';
    const payload = {
      workflow_id: safeIdOrFallback(raw.workflow_id, `wf-demo-${suffix}`),
      idempotency_key: safeIdOrFallback(raw.idempotency_key, `idem-demo-${suffix}`),
      task_kind: 'demo_noop',
      instruction,
      allowed_domains: ['example.com'],
      max_steps: 2,
      max_duration_seconds: 30,
      requested_by: 'opencode',
    };

    try {
      const upstream = await requestGatewayHttps({
        method: 'POST',
        path: '/v1/opencode/tasks',
        bearerToken: OPENCODE_TOKEN,
        body: payload,
      });
      res.status(upstream.status).json(upstream.data);
    } catch (err) {
      res.status(502).json({
        accepted: false,
        error_code: 'gateway_submit_failed',
        reason: err instanceof Error ? err.message : 'Erro ao enviar tarefa.',
      });
    }
  });

  app.get('/api/gateway/tasks/:taskId/checkpoints', async (req: Request, res: Response) => {
    const taskId = String(req.params.taskId || '');
    if (!/^[A-Za-z0-9._:-]{1,128}$/.test(taskId)) {
      res.status(400).json({ accepted: false, error_code: 'invalid_task_id' });
      return;
    }
    try {
      const upstream = await requestGatewayHttps({
        method: 'GET',
        path: `/v1/opencode/tasks/${encodeURIComponent(taskId)}/checkpoints`,
        bearerToken: OPENCODE_TOKEN,
      });
      res.status(upstream.status).json(upstream.data);
    } catch (err) {
      res.status(502).json({
        accepted: false,
        error_code: 'checkpoint_fetch_failed',
        reason: err instanceof Error ? err.message : 'Erro ao carregar checkpoints.',
      });
    }
  });

  app.post('/api/gateway/worker/run-once', async (req: Request, res: Response) => {
    if (!gwState.port) {
      res.status(503).json({ accepted: false, reason: 'Gateway HTTPS não está ativo.' });
      return;
    }
    const raw = req.body && typeof req.body === 'object' ? (req.body as Record<string, unknown>) : {};
    const workerId = safeIdOrFallback(raw.worker_id, 'ai-studio-demo-worker');
    const claimKey = `claim-${crypto.randomBytes(6).toString('hex')}`;
    try {
      const result = await runPythonCliJson(
        [
          'run-worker-once',
          '--base-url',
          `https://127.0.0.1:${gwState.port}`,
          '--ca-file',
          CERT_PATH,
          '--worker-id',
          workerId,
          '--claim-idempotency-key',
          claimKey,
        ],
        {
          KW_GATEWAY_WORKER_TOKEN: WORKER_TOKEN,
        },
        30_000,
      );
      res.json(result);
    } catch (err) {
      res.status(500).json({
        accepted: false,
        error_code: 'worker_run_failed',
        reason: err instanceof Error ? err.message : 'Falha ao executar ciclo demo_noop.',
      });
    }
  });

  app.post('/api/gateway/restart', async (_req: Request, res: Response) => {
    const beforePid = gwState.pid;
    let beforeTasks = 0;
    let beforeAudit = 0;
    try {
      const [tRes, aRes] = await Promise.all([
        requestGatewayHttps({ method: 'GET', path: '/v1/opencode/tasks', bearerToken: OPENCODE_TOKEN }),
        requestGatewayHttps({ method: 'GET', path: '/v1/opencode/audit', bearerToken: OPENCODE_TOKEN }),
      ]);
      beforeTasks = Array.isArray(tRes.data.tasks) ? tRes.data.tasks.length : 0;
      beforeAudit = Number(aRes.data.total_count ?? 0);
    } catch {
      // Gateway may have been stopped.
    }

    try {
      await startPythonGateway(true);
      const [tRes, aRes] = await Promise.all([
        requestGatewayHttps({ method: 'GET', path: '/v1/opencode/tasks', bearerToken: OPENCODE_TOKEN }),
        requestGatewayHttps({ method: 'GET', path: '/v1/opencode/audit', bearerToken: OPENCODE_TOKEN }),
      ]);
      const afterTasks = Array.isArray(tRes.data.tasks) ? tRes.data.tasks.length : 0;
      const afterAudit = Number(aRes.data.total_count ?? 0);
      res.json({
        ok: true,
        beforePid,
        afterPid: gwState.pid,
        beforeTasks,
        afterTasks,
        beforeAudit,
        afterAudit,
        preserved: afterTasks >= beforeTasks && afterAudit >= beforeAudit,
        restartCount: gwState.restartCount,
        db: getDbStats(),
      });
    } catch (err) {
      res.status(500).json({
        ok: false,
        beforePid,
        afterPid: gwState.pid,
        reason: err instanceof Error ? err.message : 'Falha ao reiniciar Gateway.',
      });
    }
  });

  app.post('/api/gateway/simulate-recovery', async (_req: Request, res: Response) => {
    try {
      await ensureTlsCertificate();
      const result = await runPythonCliJson(
        ['demo-recovery', '--cert', CERT_PATH, '--key', KEY_PATH],
        {},
        30_000,
      );
      res.json(result);
    } catch (err) {
      res.status(500).json({
        ok: false,
        reason: err instanceof Error ? err.message : 'Falha no drill de recuperação.',
      });
    }
  });

  app.post('/api/gateway/inspect-env', async (_req: Request, res: Response) => {
    try {
      const result = await runPythonCliJson(['inspect-env'], {}, 20_000);
      res.json(result);
    } catch (err) {
      res.status(500).json({
        ok: false,
        reason: err instanceof Error ? err.message : 'Falha ao inspecionar ambiente.',
      });
    }
  });

  app.post('/api/gateway/tests/run', async (_req: Request, res: Response) => {
    const suites = [
      { id: 'gateway_bridge', args: ['-m', 'unittest', 'discover', '-s', 'gateway_bridge/tests', '-v'] },
      { id: 'kaggle_worker', args: ['-m', 'unittest', 'discover', '-s', 'kaggle_worker/tests', '-v'] },
      { id: 'scripts_ci', args: ['-m', 'unittest', 'discover', '-s', 'scripts/ci', '-p', 'test_*.py', '-v'] },
    ];
    const results: Array<{
      id: string;
      ok: boolean;
      summary: string;
      durationMs: number;
      tail: string;
    }> = [];

    for (const suite of suites) {
      const t0 = Date.now();
      try {
        const out = await execFileAsync('python3', suite.args, {
          cwd: __dirname,
          timeout: 60_000,
          maxBuffer: 2 * 1024 * 1024,
          env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' },
        });
        const combined = `${out.stdout}\n${out.stderr}`.trim();
        const lines = combined.split('\n').filter(Boolean);
        const ranLine = [...lines].reverse().find((l) => l.startsWith('Ran ')) || '';
        const statusLine = lines[lines.length - 1] || 'OK';
        results.push({
          id: suite.id,
          ok: true,
          summary: `${ranLine} · ${statusLine}`.trim(),
          durationMs: Date.now() - t0,
          tail: lines.slice(-6).join('\n'),
        });
      } catch (err: unknown) {
        const e = err as { stdout?: string; stderr?: string; message?: string };
        const combined = `${e.stdout || ''}\n${e.stderr || ''}\n${e.message || ''}`.trim();
        const lines = combined.split('\n').filter(Boolean);
        results.push({
          id: suite.id,
          ok: false,
          summary: 'Falha na suíte',
          durationMs: Date.now() - t0,
          tail: lines.slice(-10).join('\n'),
        });
      }
    }

    res.json({
      allPassed: results.every((r) => r.ok),
      ranAt: new Date().toISOString(),
      suites: results,
    });
  });

  app.get('/api/artifacts/notebook/:name', (req: Request, res: Response) => {
    const name = String(req.params.name || '');
    const resolved = ALLOWED_NOTEBOOKS[name];
    if (!resolved || !resolved.startsWith(NOTEBOOKS_BASE_DIR + path.sep) || !fs.existsSync(resolved)) {
      res.status(404).json({ error: 'Notebook não encontrado.' });
      return;
    }
    res.setHeader('Content-Type', 'application/x-ipynb+json; charset=utf-8');
    res.setHeader('Content-Disposition', `attachment; filename="${name}"`);
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.sendFile(resolved);
  });

  // Mount Vite middleware in dev or serve built assets in production.
  const isProd = process.env.NODE_ENV === 'production' && fs.existsSync(path.join(__dirname, 'dist'));
  if (isProd) {
    app.use(express.static(path.join(__dirname, 'dist')));
    app.get('*', (_req: Request, res: Response) => {
      res.sendFile(path.join(__dirname, 'dist', 'index.html'));
    });
  } else {
    const { createServer: createViteServer } = await import('vite');
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: 'spa',
    });
    app.use(vite.middlewares);
  }

  const server = app.listen(PORT, HOST, () => {
    console.log(`[eda-runtime] Console & Gateway Proxy ativos em http://127.0.0.1:${PORT}`);
    console.log(`[eda-runtime] Gateway HTTPS Python PID=${gwState.pid ?? 'erro'} SQLite=${DB_PATH}`);
  });

  const shutdown = async () => {
    server.close();
    await stopPythonGateway();
    process.exit(0);
  };
  process.once('SIGTERM', shutdown);
  process.once('SIGINT', shutdown);
}

bootstrap().catch((err) => {
  console.error('[eda-runtime] Fatal:', err);
  process.exit(1);
});
