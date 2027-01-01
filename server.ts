import express, { type NextFunction, type Request, type Response } from 'express';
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
const MIN_ADMIN_PASSWORD_LEN = 12;
const MAX_ADMIN_PASSWORD_LEN = 256;
const SESSION_TTL_MS = 4 * 60 * 60 * 1000;
const MAX_ADMIN_SESSIONS = 100;
const LOGIN_WINDOW_MS = 60 * 1000;
const LOGIN_MAX_FAILURES = 5;
const LOGIN_MAX_TRACKED_KEYS = 2_000;
const LOGIN_OVERFLOW_KEY = '__overflow__';
const IS_PRODUCTION = process.env.NODE_ENV === 'production';

const RUNTIME_DIR = path.resolve(__dirname, '.runtime');
const TLS_DIR = path.join(RUNTIME_DIR, 'tls');
const BIN_DIR = path.join(RUNTIME_DIR, 'bin');
const CLOUDFLARED_BIN = path.join(BIN_DIR, 'cloudflared');
const CERT_PATH = path.join(TLS_DIR, 'cert.pem');
const KEY_PATH = path.join(TLS_DIR, 'key.pem');
const ADMIN_AUTH_PATH = path.join(RUNTIME_DIR, 'console_auth.json');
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

// Separate role secrets — strictly server-side, never returned to browser or passed on CLI argv.
const adminEnvPassword = process.env.CONSOLE_ADMIN_PASSWORD?.trim() || '';
const opencodeEnvSet = Boolean(process.env.OPENCODE_GATEWAY_TOKEN?.trim());
const workerEnvSet = Boolean(process.env.KW_GATEWAY_WORKER_TOKEN?.trim());
const OPENCODE_TOKEN =
  process.env.OPENCODE_GATEWAY_TOKEN?.trim() || crypto.randomBytes(32).toString('base64url');
const WORKER_TOKEN =
  process.env.KW_GATEWAY_WORKER_TOKEN?.trim() || crypto.randomBytes(32).toString('base64url');
const EPISODES_DIR = path.join(RUNTIME_DIR, 'memsearch_episodes');
const COMMERCE_DB_PATH = path.join(RUNTIME_DIR, 'commerce_state.sqlite3');
const AFFILIATE_ENV_KEYS = [
  'AWIN_API_TOKEN',
  'AWIN_PUBLISHER_ID',
  'HOTMART_CLIENT_ID',
  'HOTMART_CLIENT_SECRET',
  'ADMITAD_CLIENT_ID',
  'ADMITAD_CLIENT_SECRET',
  'LOMADEE_API_KEY',
] as const;
const SAFE_HEADER_ID_RE = /^[A-Za-z0-9._:-]{1,128}$/;

function redactServerText(input: string): string {
  let out = String(input || '');
  const secretValues = [
    OPENCODE_TOKEN,
    WORKER_TOKEN,
    adminEnvPassword,
    process.env.OPENCODE_SERVER_PASSWORD?.trim() || '',
    process.env.GEMINI_API_KEY?.trim() || '',
    process.env.KAGGLE_API_TOKEN?.trim() || '',
    process.env.KAGGLE_KEY?.trim() || '',
    ...AFFILIATE_ENV_KEYS.map((k) => process.env[k]?.trim() || ''),
  ].filter((v) => v.length >= 6);
  for (const secret of secretValues) {
    out = out.split(secret).join('[REDACTED]');
  }
  out = out.replace(/Bearer\s+[A-Za-z0-9._~+/=-]{8,}/gi, 'Bearer [REDACTED]');
  out = out.replace(/Basic\s+[A-Za-z0-9+/=]{8,}/gi, 'Basic [REDACTED]');
  out = out.replace(/\bKGAT_[A-Za-z0-9_-]{8,}/g, 'KGAT_[REDACTED]');
  out = out.replace(/\bsk-[A-Za-z0-9_-]{12,}\b/g, 'sk-[REDACTED]');
  return out;
}

function buildSanitizedChildEnv(extra: Record<string, string> = {}): NodeJS.ProcessEnv {
  const clean: NodeJS.ProcessEnv = {
    PATH: process.env.PATH || '/usr/local/bin:/usr/bin:/bin',
    HOME: process.env.HOME || RUNTIME_DIR,
    LANG: process.env.LANG || 'C.UTF-8',
    PYTHONDONTWRITEBYTECODE: '1',
  };
  if (process.env.LC_ALL) clean.LC_ALL = process.env.LC_ALL;
  if (process.env.TMPDIR) clean.TMPDIR = process.env.TMPDIR;
  if (process.env.TERM) clean.TERM = process.env.TERM;
  if (process.env.SYSTEMROOT) clean.SYSTEMROOT = process.env.SYSTEMROOT;
  for (const [k, v] of Object.entries(extra)) {
    clean[k] = v;
  }
  return clean;
}

function buildBrainChildEnv(): Record<string, string> {
  const env: Record<string, string> = {
    EDA_EPISODES_DIR: EPISODES_DIR,
  };
  for (const key of [
    'OPENCODE_SERVER_URL',
    'OPENCODE_SERVER_PASSWORD',
    'OPENCODE_SERVER_USERNAME',
    'OPENCODE_SERVER_AUTH_SCHEME',
    'OPENCODE_ALLOW_REMOTE',
    'OLLAMA_BASE_URL',
    'OLLAMA_MODEL',
    'OLLAMA_ALLOW_REMOTE',
    'EDA_MEMORY_DISABLED',
  ]) {
    const val = process.env[key]?.trim();
    if (val) env[key] = val;
  }
  return env;
}

function buildCommercePresenceEnv(): Record<string, string> {
  const env: Record<string, string> = {
    EDA_COMMERCE_DB_PATH: COMMERCE_DB_PATH,
  };
  // Pass only non-secret presence marker so connector checks never receive real affiliate secrets.
  for (const key of AFFILIATE_ENV_KEYS) {
    if (process.env[key]?.trim()) {
      env[key] = 'configured_redacted';
    }
  }
  return env;
}

interface StoredAdminHash {
  saltHex: string;
  hashHex: string;
  claimedAt: string;
}

interface AdminSession {
  role: 'admin';
  createdAt: number;
  expiresAt: number;
}

const adminSessions = new Map<string, AdminSession>();
const loginFailures = new Map<string, { count: number; resetAt: number }>();

function safeEqualStrings(a: string, b: string): boolean {
  const bufA = Buffer.from(a, 'utf8');
  const bufB = Buffer.from(b, 'utf8');
  if (bufA.length !== bufB.length) {
    // Perform equal-length dummy comparison to minimize timing differences.
    crypto.timingSafeEqual(bufA, bufA);
    return false;
  }
  return crypto.timingSafeEqual(bufA, bufB);
}

function hashPasswordScrypt(password: string, saltHex?: string): { saltHex: string; hashHex: string } {
  const salt = saltHex ? Buffer.from(saltHex, 'hex') : crypto.randomBytes(16);
  const derived = crypto.scryptSync(password, salt, 32);
  return { saltHex: salt.toString('hex'), hashHex: derived.toString('hex') };
}

function readClaimedAdminHash(): StoredAdminHash | null {
  try {
    if (!fs.existsSync(ADMIN_AUTH_PATH)) return null;
    const raw = JSON.parse(fs.readFileSync(ADMIN_AUTH_PATH, 'utf8')) as Partial<StoredAdminHash>;
    if (
      typeof raw.saltHex === 'string' &&
      raw.saltHex.length >= 32 &&
      typeof raw.hashHex === 'string' &&
      raw.hashHex.length >= 64
    ) {
      return {
        saltHex: raw.saltHex,
        hashHex: raw.hashHex,
        claimedAt: typeof raw.claimedAt === 'string' ? raw.claimedAt : '',
      };
    }
    return null;
  } catch {
    return null;
  }
}

function isCloudRunEnv(): boolean {
  return Boolean(process.env.K_SERVICE || process.env.K_REVISION);
}

function resolveTrustProxyConfig(): false | number | string[] {
  const raw = process.env.TRUST_PROXY?.trim();
  if (raw) {
    const lower = raw.toLowerCase();
    if (lower === 'false' || lower === '0' || lower === 'off') {
      return false;
    }
    // Never accept unrestricted wildcard trust proxy ("true" or "*").
    if (lower === 'true' || lower === '*') {
      console.warn('[eda-runtime] TRUST_PROXY irrestrito ignorado; aplicando configuração segura.');
      return isCloudRunEnv() ? 1 : false;
    }
    if (/^\d+$/.test(raw)) {
      const hops = Number.parseInt(raw, 10);
      if (hops >= 1 && hops <= 5) {
        return hops;
      }
      return isCloudRunEnv() ? 1 : false;
    }
    const validEntries = raw
      .split(',')
      .map((s) => s.trim())
      .filter((entry) => {
        if (!entry || entry === '*' || entry.toLowerCase() === 'true') return false;
        const [ipPart, maskPart] = entry.split('/');
        const ipVersion = net.isIP(ipPart);
        if (ipVersion === 0) return false;
        if (maskPart === undefined) return true;
        if (!/^\d+$/.test(maskPart)) return false;
        const prefix = Number.parseInt(maskPart, 10);
        const maxPrefix = ipVersion === 6 ? 128 : 32;
        return prefix >= 1 && prefix <= maxPrefix;
      });
    if (validEntries.length > 0) {
      return validEntries;
    }
    return isCloudRunEnv() ? 1 : false;
  }
  return isCloudRunEnv() ? 1 : false;
}

const TRUST_PROXY_CONFIG = resolveTrustProxyConfig();
const TRUST_PROXY_ENABLED = TRUST_PROXY_CONFIG !== false;

function writeClaimedAdminHashExclusive(record: StoredAdminHash): boolean {
  ensureSafeDirs();
  const tmpPath = `${ADMIN_AUTH_PATH}.tmp.${crypto.randomBytes(6).toString('hex')}`;
  try {
    fs.writeFileSync(tmpPath, JSON.stringify(record, null, 2), { mode: 0o600, encoding: 'utf8' });
    fs.linkSync(tmpPath, ADMIN_AUTH_PATH);
    fs.chmodSync(ADMIN_AUTH_PATH, 0o600);
    return true;
  } catch (err: unknown) {
    const code = (err as NodeJS.ErrnoException)?.code;
    if (code === 'EEXIST') {
      return false;
    }
    throw err;
  } finally {
    try {
      if (fs.existsSync(tmpPath)) fs.unlinkSync(tmpPath);
    } catch {
      // Ignore temp cleanup error.
    }
  }
}

type AuthMode = 'env' | 'unconfigured' | 'claimed' | 'unclaimed';

function getAuthMode(): AuthMode {
  if (adminEnvPassword.length > 0) return 'env';
  // In production, CONSOLE_ADMIN_PASSWORD is mandatory; public setup and local fallback are disabled.
  if (IS_PRODUCTION) return 'unconfigured';
  if (readClaimedAdminHash() !== null) return 'claimed';
  return 'unclaimed';
}

function verifyAdminPassword(candidate: string): boolean {
  if (!candidate || candidate.length > MAX_ADMIN_PASSWORD_LEN) return false;
  if (adminEnvPassword.length > 0) {
    return safeEqualStrings(candidate, adminEnvPassword);
  }
  // Never fall back to a local claimed hash file in production.
  if (IS_PRODUCTION) return false;
  const stored = readClaimedAdminHash();
  if (!stored) return false;
  const computed = hashPasswordScrypt(candidate, stored.saltHex);
  return safeEqualStrings(computed.hashHex, stored.hashHex);
}

function extractBearer(header: string | undefined): string | undefined {
  if (!header) return undefined;
  const parts = header.trim().split(' ');
  if (parts.length !== 2 || parts[0].toLowerCase() !== 'bearer' || !parts[1]) return undefined;
  return parts[1];
}

function issueAdminSession(): { token: string; expiresAt: string } {
  const now = Date.now();
  // Prune expired sessions lazily.
  for (const [tok, s] of adminSessions.entries()) {
    if (s.expiresAt <= now) adminSessions.delete(tok);
  }
  while (adminSessions.size >= MAX_ADMIN_SESSIONS) {
    const oldest = adminSessions.keys().next().value;
    if (oldest === undefined) break;
    adminSessions.delete(oldest);
  }
  const token = crypto.randomBytes(32).toString('base64url');
  const expiresAtMs = now + SESSION_TTL_MS;
  adminSessions.set(token, { role: 'admin', createdAt: now, expiresAt: expiresAtMs });
  return { token, expiresAt: new Date(expiresAtMs).toISOString() };
}

function getValidAdminSession(token: string | undefined): AdminSession | null {
  if (!token) return null;
  const sess = adminSessions.get(token);
  if (!sess) return null;
  if (sess.expiresAt <= Date.now()) {
    adminSessions.delete(token);
    return null;
  }
  return sess;
}

function normalizeIpKey(rawIp: string | undefined): string {
  if (!rawIp) return 'unknown';
  const trimmed = rawIp.trim();
  if (!trimmed) return 'unknown';
  return trimmed.startsWith('::ffff:') ? trimmed.slice(7) : trimmed;
}

function getClientIpKey(req: Request): string {
  return normalizeIpKey(req.ip || req.socket.remoteAddress);
}

function pruneExpiredLoginFailures(now: number): void {
  for (const [key, entry] of loginFailures.entries()) {
    if (entry.resetAt <= now) {
      loginFailures.delete(key);
    }
  }
}

function isLoginRateLimited(ipKey: string): boolean {
  const now = Date.now();
  const entry = loginFailures.get(ipKey);
  if (entry) {
    if (entry.resetAt <= now) {
      loginFailures.delete(ipKey);
    } else if (entry.count >= LOGIN_MAX_FAILURES) {
      return true;
    }
  } else if (loginFailures.size >= LOGIN_MAX_TRACKED_KEYS) {
    const overflow = loginFailures.get(LOGIN_OVERFLOW_KEY);
    if (overflow) {
      if (overflow.resetAt <= now) {
        loginFailures.delete(LOGIN_OVERFLOW_KEY);
      } else if (overflow.count >= LOGIN_MAX_FAILURES) {
        return true;
      }
    }
  }
  return false;
}

function recordLoginFailure(ipKey: string): void {
  const now = Date.now();
  const entry = loginFailures.get(ipKey);
  if (entry && entry.resetAt > now) {
    entry.count += 1;
    return;
  }
  if (entry) {
    loginFailures.delete(ipKey);
  }

  if (loginFailures.size >= LOGIN_MAX_TRACKED_KEYS) {
    pruneExpiredLoginFailures(now);
  }

  if (loginFailures.size >= LOGIN_MAX_TRACKED_KEYS) {
    // Prefer evicting a non-blocked entry with earliest expiry so attackers cannot evict active lockouts.
    let evictKey: string | null = null;
    let evictResetAt = Infinity;
    for (const [k, v] of loginFailures.entries()) {
      if (k === LOGIN_OVERFLOW_KEY) continue;
      if (v.count < LOGIN_MAX_FAILURES && v.resetAt < evictResetAt) {
        evictKey = k;
        evictResetAt = v.resetAt;
      }
    }
    if (evictKey !== null) {
      loginFailures.delete(evictKey);
    } else {
      const overflow = loginFailures.get(LOGIN_OVERFLOW_KEY);
      if (!overflow || overflow.resetAt <= now) {
        loginFailures.set(LOGIN_OVERFLOW_KEY, { count: 1, resetAt: now + LOGIN_WINDOW_MS });
      } else {
        overflow.count += 1;
      }
      return;
    }
  }

  loginFailures.set(ipKey, { count: 1, resetAt: now + LOGIN_WINDOW_MS });
}

function clearLoginFailures(ipKey: string): void {
  loginFailures.delete(ipKey);
}

function checkCsrfProtection(req: Request): boolean {
  const method = req.method.toUpperCase();
  if (method === 'GET' || method === 'HEAD' || method === 'OPTIONS') {
    return true;
  }
  const origin = req.headers.origin;
  const customHeader = req.headers['x-requested-with'];
  const allowedHosts = new Set<string>();
  const directHost = String(req.headers.host || '').split(',')[0].trim();
  if (directHost) allowedHosts.add(directHost);
  if (TRUST_PROXY_ENABLED && typeof req.headers['x-forwarded-host'] === 'string') {
    const fwdHost = req.headers['x-forwarded-host'].split(',')[0].trim();
    if (fwdHost) allowedHosts.add(fwdHost);
  }
  if (process.env.APP_URL) {
    try {
      const appUrlHost = new URL(process.env.APP_URL).host;
      if (appUrlHost) allowedHosts.add(appUrlHost);
    } catch {
      // Ignore invalid APP_URL.
    }
  }

  if (typeof origin === 'string' && origin.length > 0) {
    try {
      const originHost = new URL(origin).host;
      return allowedHosts.has(originHost);
    } catch {
      return false;
    }
  }
  // Non-browser/same-origin API calls must present the explicit custom header.
  return typeof customHeader === 'string' && customHeader.toLowerCase() === 'eda-console';
}

function requireAdmin(req: Request, res: Response, next: NextFunction): void {
  res.setHeader('Cache-Control', 'no-store');
  res.setHeader('X-Content-Type-Options', 'nosniff');

  if (!checkCsrfProtection(req)) {
    res.status(403).json({
      accepted: false,
      error_code: 'csrf_rejected',
      reason: 'Requisição mutável recusada pela verificação de origem/CSRF.',
    });
    return;
  }

  const token = extractBearer(req.headers.authorization);
  if (!token) {
    res.status(401).json({
      accepted: false,
      error_code: 'unauthorized',
      reason: 'Autenticação administrativa obrigatória.',
    });
    return;
  }

  // Strictly block Worker or OpenCode tokens from escalating to admin routes.
  if (safeEqualStrings(token, WORKER_TOKEN) || safeEqualStrings(token, OPENCODE_TOKEN)) {
    res.status(403).json({
      accepted: false,
      error_code: 'forbidden_role',
      reason: 'Credenciais de Worker ou OpenCode não têm acesso administrativo.',
    });
    return;
  }

  const session = getValidAdminSession(token);
  if (!session) {
    res.status(401).json({
      accepted: false,
      error_code: 'unauthorized',
      reason: 'Sessão administrativa inválida ou expirada.',
    });
    return;
  }

  next();
}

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

interface TunnelRuntimeState {
  process: ChildProcess | null;
  pid: number | null;
  publicUrl: string | null;
  previousPublicUrl: string | null;
  urlChanged: boolean;
  registered: boolean;
  startedAt: string | null;
  restartCount: number;
  lastError: string | null;
  targetPort: number | null;
}

const tunnelState: TunnelRuntimeState = {
  process: null,
  pid: null,
  publicUrl: null,
  previousPublicUrl: null,
  urlChanged: false,
  registered: false,
  startedAt: null,
  restartCount: 0,
  lastError: null,
  targetPort: null,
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
      if (resp.status === 200) return;
    } catch {
      // Wait for startup.
    }
    await new Promise((r) => setTimeout(r, 150));
  }
  throw new Error('Gateway HTTPS Python não respondeu /healthz dentro do prazo.');
}

async function stopChildGracefully(proc: ChildProcess | null): Promise<void> {
  if (!proc || proc.exitCode !== null) return;
  await new Promise<void>((resolve) => {
    const timer = setTimeout(() => {
      try {
        proc.kill('SIGKILL');
      } catch {
        // Already exited.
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

async function stopPythonGateway(): Promise<void> {
  const proc = gwState.process;
  gwState.process = null;
  gwState.port = null;
  gwState.pid = null;
  await stopChildGracefully(proc);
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
      env: buildSanitizedChildEnv({
        OPENCODE_GATEWAY_TOKEN: OPENCODE_TOKEN,
        KW_GATEWAY_WORKER_TOKEN: WORKER_TOKEN,
        GATEWAY_TLS_CERT: certPath,
        GATEWAY_TLS_KEY: keyPath,
        GATEWAY_DB_PATH: DB_PATH,
      }),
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
    stderrBuf = redactServerText((stderrBuf + chunk.toString('utf8')).slice(-2000));
  });
  child.on('exit', (code) => {
    if (gwState.process === child) {
      gwState.process = null;
      gwState.port = null;
      gwState.pid = null;
      if (code !== 0 && code !== null) {
        gwState.lastError = redactServerText(
          `Gateway Python encerrou com código ${code}. ${stderrBuf.trim()}`,
        );
      }
    }
  });

  await waitForGatewayReady();
}

async function stopCloudflareTunnel(): Promise<void> {
  const proc = tunnelState.process;
  if (tunnelState.publicUrl) {
    tunnelState.previousPublicUrl = tunnelState.publicUrl;
  }
  tunnelState.process = null;
  tunnelState.pid = null;
  tunnelState.publicUrl = null;
  tunnelState.registered = false;
  tunnelState.targetPort = null;
  await stopChildGracefully(proc);
}

async function startCloudflareTunnel(isRestart = false): Promise<Record<string, unknown>> {
  if (!gwState.port) {
    throw new Error('Gateway HTTPS Python não está ativo para abrir túnel.');
  }
  if (!fs.existsSync(CLOUDFLARED_BIN)) {
    throw new Error('Binário cloudflared ausente em .runtime/bin/cloudflared.');
  }
  const priorUrl = tunnelState.publicUrl || tunnelState.previousPublicUrl;
  await stopCloudflareTunnel();
  tunnelState.urlChanged = false;
  const targetPort = gwState.port;

  // Verified TLS end-to-end: origin-ca-pool pins our exact local cert.
  const child = spawn(
    CLOUDFLARED_BIN,
    [
      'tunnel',
      '--url',
      `https://127.0.0.1:${targetPort}`,
      '--origin-ca-pool',
      CERT_PATH,
      '--protocol',
      'http2',
      '--no-autoupdate',
    ],
    {
      cwd: __dirname,
      stdio: ['ignore', 'pipe', 'pipe'],
    },
  );

  tunnelState.process = child;
  tunnelState.pid = child.pid ?? null;
  tunnelState.startedAt = new Date().toISOString();
  tunnelState.lastError = null;
  tunnelState.targetPort = targetPort;
  if (isRestart) {
    tunnelState.restartCount += 1;
  }

  let logBuf = '';
  const parseChunk = (chunk: Buffer) => {
    const text = chunk.toString('utf8');
    logBuf = (logBuf + text).slice(-8000);
    if (!tunnelState.publicUrl) {
      const m = text.match(/https:\/\/[a-z0-9-]+\.trycloudflare\.com/);
      if (m) {
        tunnelState.publicUrl = m[0];
        if (priorUrl && priorUrl !== m[0]) {
          tunnelState.previousPublicUrl = priorUrl;
          tunnelState.urlChanged = true;
        }
      }
    }
    if (text.includes('Registered tunnel connection')) {
      tunnelState.registered = true;
    }
  };
  child.stdout?.on('data', parseChunk);
  child.stderr?.on('data', parseChunk);
  child.on('exit', (code) => {
    if (tunnelState.process === child) {
      tunnelState.process = null;
      tunnelState.pid = null;
      tunnelState.registered = false;
      if (code !== 0 && code !== null) {
        tunnelState.lastError = `cloudflared encerrou com código ${code}.`;
      }
    }
  });

  const deadline = Date.now() + 20_000;
  while (Date.now() < deadline) {
    if (tunnelState.publicUrl && tunnelState.registered) break;
    if (!tunnelState.process) break;
    await new Promise((r) => setTimeout(r, 250));
  }

  return getTunnelStatus();
}

function getTunnelStatus(): Record<string, unknown> {
  return {
    binaryAvailable: fs.existsSync(CLOUDFLARED_BIN),
    running: Boolean(tunnelState.pid && tunnelState.process),
    pid: tunnelState.pid,
    publicUrl: tunnelState.publicUrl,
    previousPublicUrl: tunnelState.previousPublicUrl,
    urlChanged: tunnelState.urlChanged,
    registered: tunnelState.registered,
    tlsVerifiedOrigin: true,
    protocol: 'http2',
    startedAt: tunnelState.startedAt,
    restartCount: tunnelState.restartCount,
    targetPort: tunnelState.targetPort,
    lastError: tunnelState.lastError,
  };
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

function safeIdOrFallback(value: unknown, fallback: string): string {
  if (typeof value !== 'string') return fallback;
  const trimmed = value.trim();
  if (/^[A-Za-z0-9._:-]{1,128}$/.test(trimmed)) return trimmed;
  return fallback;
}

async function runPythonCliJson(
  args: string[],
  extraEnv: Record<string, string> = {},
  timeoutMs = 45_000,
) {
  const res = await execFileAsync('python3', ['-m', 'gateway_bridge.cli', ...args], {
    cwd: __dirname,
    timeout: timeoutMs,
    maxBuffer: 2 * 1024 * 1024,
    env: buildSanitizedChildEnv(extraEnv),
  });
  return JSON.parse(res.stdout);
}

const ALLOWED_MODULE_COMMANDS: Record<'brain.cli' | 'commerce.cli' | 'health_monitor.cli', ReadonlySet<string>> = {
  'brain.cli': new Set(['status', 'diagnose', 'chat', 'list-episodes', 'add-episode']),
  'commerce.cli': new Set([
    'overview',
    'add-offer',
    'create-draft',
    'create-campaign',
    'record-event',
    'attempt-gate',
  ]),
  'health_monitor.cli': new Set(['status', 'evaluate', 'serve']),
};

function safeHttpErrorStatus(rawStatus: unknown, fallback: number): number {
  const n = Number(rawStatus);
  if (Number.isInteger(n) && n >= 400 && n <= 599) return n;
  return fallback;
}

function asPlainObject(body: unknown): Record<string, unknown> {
  if (body && typeof body === 'object' && !Array.isArray(body)) {
    return body as Record<string, unknown>;
  }
  return {};
}

function runModuleCliJson(
  moduleName: 'brain.cli' | 'commerce.cli' | 'health_monitor.cli',
  command: string,
  payload: Record<string, unknown> | null,
  extraEnv: Record<string, string>,
  timeoutMs = 35_000,
): Promise<{ exitCode: number; data: Record<string, unknown> }> {
  if (!ALLOWED_MODULE_COMMANDS[moduleName]?.has(command)) {
    return Promise.reject(new Error(`Comando não autorizado para ${moduleName}.`));
  }
  return new Promise((resolve, reject) => {
    const child = spawn('python3', ['-m', moduleName, command], {
      cwd: __dirname,
      shell: false,
      stdio: ['pipe', 'pipe', 'pipe'],
      env: buildSanitizedChildEnv(extraEnv),
    });

    let stdout = '';
    let stderr = '';
    let settled = false;
    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      try {
        child.kill('SIGKILL');
      } catch {
        // Ignore already exited.
      }
      reject(new Error(`Timeout ao executar ${moduleName} ${command}.`));
    }, timeoutMs);

    child.stdout.on('data', (chunk: Buffer) => {
      if (stdout.length < 1_048_576) {
        stdout += chunk.toString('utf8');
      }
    });
    child.stderr.on('data', (chunk: Buffer) => {
      if (stderr.length < 8_192) {
        stderr += chunk.toString('utf8');
      }
    });
    child.on('error', (err) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      reject(err);
    });
    child.on('close', (code) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      try {
        const parsed = stdout.trim() ? JSON.parse(stdout) : {};
        resolve({
          exitCode: code ?? 1,
          data:
            parsed && typeof parsed === 'object' && !Array.isArray(parsed)
              ? (parsed as Record<string, unknown>)
              : { ok: false, message: 'Saída inesperada.' },
        });
      } catch {
        resolve({
          exitCode: code ?? 1,
          data: {
            ok: false,
            error_code: 'invalid_cli_output',
            message: redactServerText(stderr.trim() || 'Falha ao interpretar resposta do módulo.'),
          },
        });
      }
    });

    child.stdin.on('error', () => {
      // Ignore EPIPE when child exits before consuming stdin.
    });
    if (payload !== null) {
      child.stdin.write(JSON.stringify(payload), 'utf8');
    }
    child.stdin.end();
  });
}

async function bootstrap() {
  const app = express();
  app.disable('x-powered-by');
  app.set('trust proxy', TRUST_PROXY_CONFIG);
  app.use(express.json({ limit: `${MAX_BODY_BYTES}b` }));
  // Return structured JSON instead of HTML stack traces on malformed JSON bodies.
  app.use((err: unknown, _req: Request, res: Response, next: NextFunction) => {
    if (err && typeof err === 'object' && 'status' in err && Number((err as { status?: unknown }).status) === 400) {
      res.setHeader('Cache-Control', 'no-store');
      res.status(400).json({
        accepted: false,
        error_code: 'invalid_json',
        reason: 'Corpo JSON inválido ou malformado.',
      });
      return;
    }
    next(err);
  });

  const cleanupTimer = setInterval(() => {
    pruneExpiredLoginFailures(Date.now());
  }, LOGIN_WINDOW_MS);
  cleanupTimer.unref();

  try {
    await startPythonGateway(false);
  } catch (err) {
    gwState.lastError = redactServerText(err instanceof Error ? err.message : String(err));
    console.error('[gateway-supervisor] Falha inicial:', gwState.lastError);
  }

  // Minimal public health endpoint (zero secrets or internal state).
  app.get('/healthz', async (_req: Request, res: Response) => {
    res.setHeader('Cache-Control', 'no-store');
    try {
      const gw = await requestGatewayHttps({ method: 'GET', path: '/healthz', timeoutMs: 2_000 });
      res.status(gw.status).json({
        ...gw.data,
        storage_backend: 'SQLiteTaskStore',
      });
    } catch {
      res.status(503).json({ status: 'degraded', service: 'eda-gateway-supervisor' });
    }
  });

  // Official 6 Worker routes proxied verbatim over verified HTTPS to Python Gateway.
  // Caller MUST present a valid KW_GATEWAY_WORKER_TOKEN (never admin or OpenCode tokens).
  for (const route of OFFICIAL_WORKER_ROUTES) {
    app.post(route, async (req: Request, res: Response) => {
      res.setHeader('Cache-Control', 'no-store');
      res.setHeader('X-Content-Type-Options', 'nosniff');
      const bearer = extractBearer(req.headers.authorization);
      const workerIdHeader = req.headers['x-worker-id'];
      const workerId = typeof workerIdHeader === 'string' ? workerIdHeader.trim() : undefined;
      if (workerId !== undefined && workerId.length > 0 && !SAFE_HEADER_ID_RE.test(workerId)) {
        res.status(400).json({
          accepted: false,
          error_code: 'invalid_worker_id',
          reason: 'Cabeçalho X-Worker-Id contém caracteres não permitidos.',
        });
        return;
      }
      try {
        const upstream = await requestGatewayHttps({
          method: 'POST',
          path: route,
          bearerToken: bearer,
          workerId: workerId || undefined,
          body: req.body ?? {},
          timeoutMs: 15_000,
        });
        res.status(upstream.status).json(upstream.data);
      } catch (err) {
        res.status(502).json({
          accepted: false,
          error_code: 'gateway_upstream_error',
          reason: redactServerText(err instanceof Error ? err.message : 'Erro ao encaminhar ao Gateway.'),
        });
      }
    });
  }

  // Admin Console Auth Endpoints (role-separated from Worker and OpenCode).
  app.get('/api/auth/status', (req: Request, res: Response) => {
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('X-Content-Type-Options', 'nosniff');
    const mode = getAuthMode();
    const token = extractBearer(req.headers.authorization);
    const valid =
      token &&
      !safeEqualStrings(token, WORKER_TOKEN) &&
      !safeEqualStrings(token, OPENCODE_TOKEN) &&
      getValidAdminSession(token) !== null;
    res.json({
      configured: mode === 'env' || mode === 'claimed',
      mode,
      setupEnabled: mode === 'unclaimed',
      authenticated: Boolean(valid),
      role: valid ? 'admin' : null,
      tokenSource: {
        admin:
          mode === 'env'
            ? 'env'
            : mode === 'claimed'
              ? 'claimed_hash'
              : mode === 'unconfigured'
                ? 'unconfigured_production'
                : 'unclaimed',
        opencode: opencodeEnvSet ? 'env' : 'ephemeral_memory',
        worker: workerEnvSet ? 'env' : 'ephemeral_memory',
      },
    });
  });

  app.post('/api/auth/setup', (req: Request, res: Response) => {
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('X-Content-Type-Options', 'nosniff');
    if (!checkCsrfProtection(req)) {
      res.status(403).json({ accepted: false, error_code: 'csrf_rejected' });
      return;
    }
    const ipKey = getClientIpKey(req);
    if (isLoginRateLimited(ipKey)) {
      res.setHeader('Retry-After', String(Math.ceil(LOGIN_WINDOW_MS / 1000)));
      res.status(429).json({
        accepted: false,
        error_code: 'rate_limited',
        reason: 'Muitas tentativas. Aguarde 1 minuto.',
      });
      return;
    }
    if (IS_PRODUCTION && adminEnvPassword.length === 0) {
      res.status(403).json({
        accepted: false,
        error_code: 'setup_disabled_in_production',
        reason:
          'Cadastro administrativo inicial desabilitado em produção. Configure CONSOLE_ADMIN_PASSWORD no ambiente do servidor.',
      });
      return;
    }
    if (getAuthMode() !== 'unclaimed') {
      res.status(409).json({
        accepted: false,
        error_code: 'already_configured',
        reason: 'Administrador já configurado.',
      });
      return;
    }
    const passwordField =
      req.body && typeof req.body === 'object'
        ? (req.body as Record<string, unknown>).password
        : undefined;
    const rawPassword = typeof passwordField === 'string' ? passwordField : '';
    if (rawPassword.length < MIN_ADMIN_PASSWORD_LEN || rawPassword.length > MAX_ADMIN_PASSWORD_LEN) {
      recordLoginFailure(ipKey);
      res.status(400).json({
        accepted: false,
        error_code: 'weak_password',
        reason: `A senha administrativa deve ter entre ${MIN_ADMIN_PASSWORD_LEN} e ${MAX_ADMIN_PASSWORD_LEN} caracteres.`,
      });
      return;
    }
    if (safeEqualStrings(rawPassword, WORKER_TOKEN) || safeEqualStrings(rawPassword, OPENCODE_TOKEN)) {
      recordLoginFailure(ipKey);
      res.status(400).json({
        accepted: false,
        error_code: 'role_token_reuse',
        reason: 'A senha administrativa deve ser distinta dos tokens de Worker e OpenCode.',
      });
      return;
    }
    const hashed = hashPasswordScrypt(rawPassword);
    const created = writeClaimedAdminHashExclusive({
      saltHex: hashed.saltHex,
      hashHex: hashed.hashHex,
      claimedAt: new Date().toISOString(),
    });
    if (!created) {
      res.status(409).json({
        accepted: false,
        error_code: 'already_configured',
        reason: 'Administrador já configurado.',
      });
      return;
    }
    clearLoginFailures(ipKey);
    const session = issueAdminSession();
    res.status(201).json({
      accepted: true,
      role: 'admin',
      token: session.token,
      expiresAt: session.expiresAt,
      mode: 'claimed',
    });
  });

  app.post('/api/auth/login', (req: Request, res: Response) => {
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('X-Content-Type-Options', 'nosniff');
    if (!checkCsrfProtection(req)) {
      res.status(403).json({ accepted: false, error_code: 'csrf_rejected' });
      return;
    }
    const ipKey = getClientIpKey(req);
    if (isLoginRateLimited(ipKey)) {
      res.setHeader('Retry-After', String(Math.ceil(LOGIN_WINDOW_MS / 1000)));
      res.status(429).json({
        accepted: false,
        error_code: 'rate_limited',
        reason: 'Muitas tentativas. Aguarde 1 minuto.',
      });
      return;
    }
    const mode = getAuthMode();
    if (mode === 'unconfigured') {
      res.status(503).json({
        accepted: false,
        error_code: 'admin_password_not_configured',
        reason:
          'CONSOLE_ADMIN_PASSWORD não configurada em produção. Login administrativo desabilitado.',
      });
      return;
    }
    if (mode === 'unclaimed') {
      res.status(409).json({
        accepted: false,
        error_code: 'setup_required',
        reason: 'Defina a senha administrativa inicial primeiro.',
      });
      return;
    }
    const passwordField =
      req.body && typeof req.body === 'object'
        ? (req.body as Record<string, unknown>).password
        : undefined;
    const rawPassword = typeof passwordField === 'string' ? passwordField : '';

    if (
      rawPassword.length > 0 &&
      (safeEqualStrings(rawPassword, WORKER_TOKEN) || safeEqualStrings(rawPassword, OPENCODE_TOKEN))
    ) {
      recordLoginFailure(ipKey);
      res.status(403).json({
        accepted: false,
        error_code: 'forbidden_role',
        reason: 'Tokens de Worker ou OpenCode não podem ser usados como senha administrativa.',
      });
      return;
    }

    if (!verifyAdminPassword(rawPassword)) {
      recordLoginFailure(ipKey);
      res.status(401).json({
        accepted: false,
        error_code: 'invalid_credentials',
        reason: 'Credencial administrativa inválida.',
      });
      return;
    }

    clearLoginFailures(ipKey);
    const session = issueAdminSession();
    res.json({
      accepted: true,
      role: 'admin',
      token: session.token,
      expiresAt: session.expiresAt,
      mode: getAuthMode(),
    });
  });

  app.post('/api/auth/logout', (req: Request, res: Response) => {
    res.setHeader('Cache-Control', 'no-store');
    if (!checkCsrfProtection(req)) {
      res.status(403).json({ accepted: false, error_code: 'csrf_rejected' });
      return;
    }
    const token = extractBearer(req.headers.authorization);
    if (token) adminSessions.delete(token);
    res.json({ accepted: true });
  });

  // Protect EVERY /api/gateway/* route with strict Admin auth + CSRF + anti-escalation.
  app.use('/api/gateway', requireAdmin);

  app.get('/api/gateway/overview', async (_req: Request, res: Response) => {
    const db = getDbStats();
    const currentMode = getAuthMode();
    const baseInfo = {
      gateway: {
        running: Boolean(gwState.pid && gwState.port),
        pid: gwState.pid,
        loopbackUrl: gwState.port ? `https://127.0.0.1:${gwState.port}` : null,
        startedAt: gwState.startedAt,
        restartCount: gwState.restartCount,
        lastError: gwState.lastError,
        tlsMode: 'TLS 1.2+ (certificado local verificado)',
        tokenSource: {
          admin:
            currentMode === 'env'
              ? 'env'
              : currentMode === 'claimed'
                ? 'claimed_hash'
                : currentMode === 'unconfigured'
                  ? 'unconfigured_production'
                  : 'unclaimed',
          opencode: opencodeEnvSet ? 'env' : 'ephemeral_memory',
          worker: workerEnvSet ? 'env' : 'ephemeral_memory',
        },
        officialWorkerRoutes: Array.from(OFFICIAL_WORKER_ROUTES),
      },
      tunnel: getTunnelStatus(),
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

  app.get('/api/gateway/tunnel/status', (_req: Request, res: Response) => {
    res.json(getTunnelStatus());
  });

  // Zero-leak readiness check: returns only safe status labels, never secret values, hashes or lengths.
  app.get('/api/gateway/readiness', async (_req: Request, res: Response) => {
    const rawAdmin = process.env.CONSOLE_ADMIN_PASSWORD?.trim() || '';
    const rawOpencode = process.env.OPENCODE_GATEWAY_TOKEN?.trim() || '';
    const rawWorker = process.env.KW_GATEWAY_WORKER_TOKEN?.trim() || '';
    const currentMode = getAuthMode();

    const adminOpencodeClash = Boolean(rawAdmin && rawOpencode && safeEqualStrings(rawAdmin, rawOpencode));
    const adminWorkerClash = Boolean(rawAdmin && rawWorker && safeEqualStrings(rawAdmin, rawWorker));
    const opencodeWorkerClash = Boolean(rawOpencode && rawWorker && safeEqualStrings(rawOpencode, rawWorker));
    const rolesDistinct = !adminOpencodeClash && !adminWorkerClash && !opencodeWorkerClash;

    const adminStatus = rawAdmin
      ? rawAdmin.length < MIN_ADMIN_PASSWORD_LEN
        ? 'INVÁLIDO'
        : adminOpencodeClash || adminWorkerClash
          ? 'INCOMPATÍVEL'
          : 'CONFIGURADO'
      : currentMode === 'claimed'
        ? 'CONFIGURADO'
        : 'AUSENTE';

    const opencodeStatus = rawOpencode
      ? rawOpencode.length < MIN_ADMIN_PASSWORD_LEN
        ? 'INVÁLIDO'
        : adminOpencodeClash || opencodeWorkerClash
          ? 'INCOMPATÍVEL'
          : 'CONFIGURADO'
      : 'AUSENTE';

    const workerStatus = rawWorker
      ? rawWorker.length < MIN_ADMIN_PASSWORD_LEN
        ? 'INVÁLIDO'
        : adminWorkerClash || opencodeWorkerClash
          ? 'INCOMPATÍVEL'
          : 'CONFIGURADO'
      : 'AUSENTE';

    let gatewayHealthStatus = 'REPROVADO';
    let tlsStatus = 'REPROVADO';
    let opencodeAuthStatus = 'REPROVADO';
    let workerAuthStatus = 'REPROVADO';
    let workerRoutesStatus = 'REPROVADO';
    let kaggleLiveObserved = false;

    if (gwState.pid && gwState.port) {
      try {
        const health = await requestGatewayHttps({ method: 'GET', path: '/healthz', timeoutMs: 3_000 });
        if (health.status === 200 && health.data.service === 'eda-gateway-minimal') {
          gatewayHealthStatus = 'CONEXÃO APROVADA';
          tlsStatus = 'TLS APROVADO';
        }
      } catch {
        gatewayHealthStatus = 'REPROVADO';
        tlsStatus = 'REPROVADO';
      }

      try {
        const ocHealth = await requestGatewayHttps({
          method: 'GET',
          path: '/v1/opencode/health',
          bearerToken: OPENCODE_TOKEN,
          timeoutMs: 3_000,
        });
        opencodeAuthStatus =
          ocHealth.status === 200
            ? 'CONEXÃO APROVADA'
            : ocHealth.status === 401 || ocHealth.status === 403
              ? 'INCOMPATÍVEL'
              : 'REPROVADO';
      } catch {
        opencodeAuthStatus = 'REPROVADO';
      }

      // Non-mutating verification: Worker token passes auth before payload validation (400),
      // while OpenCode token is blocked by role check (403).
      try {
        const [wkCheck, ocOnWkCheck] = await Promise.all([
          requestGatewayHttps({
            method: 'POST',
            path: '/v1/worker/heartbeat',
            bearerToken: WORKER_TOKEN,
            body: {},
            timeoutMs: 3_000,
          }),
          requestGatewayHttps({
            method: 'POST',
            path: '/v1/worker/heartbeat',
            bearerToken: OPENCODE_TOKEN,
            body: {},
            timeoutMs: 3_000,
          }),
        ]);
        workerAuthStatus =
          wkCheck.status === 400 && ocOnWkCheck.status === 403
            ? 'CONEXÃO APROVADA'
            : 'INCOMPATÍVEL';
      } catch {
        workerAuthStatus = 'REPROVADO';
      }

      try {
        const routeStatuses = await Promise.all(
          Array.from(OFFICIAL_WORKER_ROUTES).map((route) =>
            requestGatewayHttps({ method: 'GET', path: route, timeoutMs: 3_000 }),
          ),
        );
        workerRoutesStatus = routeStatuses.every((r) => r.status === 405)
          ? 'CONFIGURADO'
          : 'INCOMPATÍVEL';
      } catch {
        workerRoutesStatus = 'REPROVADO';
      }

      try {
        const auditResp = await requestGatewayHttps({
          method: 'GET',
          path: '/v1/opencode/audit',
          bearerToken: OPENCODE_TOKEN,
          timeoutMs: 3_000,
        });
        const events = Array.isArray(auditResp.data.events) ? auditResp.data.events : [];
        kaggleLiveObserved = events.some(
          (ev) =>
            ev &&
            typeof ev === 'object' &&
            typeof (ev as Record<string, unknown>).worker_id === 'string' &&
            String((ev as Record<string, unknown>).worker_id).startsWith('kaggle-'),
        );
      } catch {
        kaggleLiveObserved = false;
      }
    }

    const tunnel = getTunnelStatus();
    const tunnelReady = Boolean(tunnel.running && tunnel.registered && tunnel.publicUrl);

    res.json({
      checkedAt: new Date().toISOString(),
      secrets: {
        CONSOLE_ADMIN_PASSWORD: {
          status: adminStatus,
          source: rawAdmin ? 'env' : currentMode === 'claimed' ? 'claimed_hash_dev' : 'ausente',
        },
        OPENCODE_GATEWAY_TOKEN: {
          status: opencodeStatus,
          source: rawOpencode ? 'env' : 'efemero_em_memoria',
        },
        KW_GATEWAY_WORKER_TOKEN: {
          status: workerStatus,
          source: rawWorker ? 'env' : 'efemero_em_memoria',
        },
        KW_GATEWAY_BASE_URL: {
          status: tunnelReady ? 'CONFIGURADO' : 'AUSENTE',
          source: tunnelReady ? 'tunel_cloudflare_ativo' : 'sem_tunel_ativo',
        },
        roleSeparation: rolesDistinct ? 'CONFIGURADO' : 'INCOMPATÍVEL',
      },
      checks: {
        gatewayHttps: gatewayHealthStatus,
        tlsCertificate: tlsStatus,
        opencodeAuth: opencodeAuthStatus,
        workerAuth: workerAuthStatus,
        officialWorkerRoutes: workerRoutesStatus,
        cloudflareTunnel: tunnelReady ? 'CONEXÃO APROVADA' : 'AUSENTE',
        kaggleRealExecution: kaggleLiveObserved ? 'CONEXÃO APROVADA' : 'PENDENTE',
      },
      tunnel: {
        running: Boolean(tunnel.running),
        registered: Boolean(tunnel.registered),
        publicUrl: tunnel.publicUrl ?? null,
        urlChanged: Boolean(tunnel.urlChanged),
        tlsVerifiedOrigin: true,
      },
      secretsExposed: false,
    });
  });

  app.post('/api/gateway/tunnel/start', async (_req: Request, res: Response) => {
    try {
      const status = await startCloudflareTunnel(Boolean(tunnelState.startedAt));
      res.json({ ok: Boolean(status.publicUrl && status.registered), tunnel: status });
    } catch (err) {
      res.status(500).json({
        ok: false,
        reason: err instanceof Error ? err.message : 'Falha ao iniciar túnel cloudflared.',
        tunnel: getTunnelStatus(),
      });
    }
  });

  app.post('/api/gateway/tunnel/stop', async (_req: Request, res: Response) => {
    await stopCloudflareTunnel();
    res.json({ ok: true, tunnel: getTunnelStatus() });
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
        { KW_GATEWAY_WORKER_TOKEN: WORKER_TOKEN },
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
    const hadTunnel = Boolean(tunnelState.process && tunnelState.pid);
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
      let tunnelInfo = getTunnelStatus();
      if (hadTunnel) {
        tunnelInfo = await startCloudflareTunnel(true);
      }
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
        tunnel: tunnelInfo,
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
      { id: 'brain', args: ['-m', 'unittest', 'discover', '-s', 'brain/tests', '-v'] },
      { id: 'commerce', args: ['-m', 'unittest', 'discover', '-s', 'commerce/tests', '-v'] },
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
          timeout: 90_000,
          maxBuffer: 2 * 1024 * 1024,
          env: buildSanitizedChildEnv(),
        });
        const combined = redactServerText(`${out.stdout}\n${out.stderr}`.trim());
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
        const combined = redactServerText(`${e.stdout || ''}\n${e.stderr || ''}\n${e.message || ''}`.trim());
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

  // Protected OpenCode Brain & Provisional Memory routes (zero secrets exposed, zero fake replies).
  app.use('/api/brain', requireAdmin);

  app.get('/api/brain/status', async (_req: Request, res: Response) => {
    try {
      const { exitCode, data } = await runModuleCliJson('brain.cli', 'status', null, buildBrainChildEnv(), 15_000);
      res.status(exitCode === 0 ? 200 : safeHttpErrorStatus(data.status_code, 503)).json(data);
    } catch (err) {
      res.status(503).json({
        ok: false,
        error_code: 'brain_status_failed',
        message: redactServerText(err instanceof Error ? err.message : 'Falha ao verificar cérebro.'),
      });
    }
  });

  app.post('/api/brain/diagnose', async (req: Request, res: Response) => {
    const raw = asPlainObject(req.body);
    const payload = {
      include_live_chat: raw.include_live_chat === true,
    };
    try {
      const { exitCode, data } = await runModuleCliJson(
        'brain.cli',
        'diagnose',
        payload,
        buildBrainChildEnv(),
        payload.include_live_chat ? 40_000 : 15_000,
      );
      res.status(exitCode === 0 ? 200 : safeHttpErrorStatus(data.status_code, 503)).json(data);
    } catch (err) {
      res.status(503).json({
        ok: false,
        error_code: 'brain_diagnose_failed',
        message: redactServerText(err instanceof Error ? err.message : 'Falha ao diagnosticar cérebro.'),
      });
    }
  });

  app.post('/api/brain/chat', async (req: Request, res: Response) => {
    const raw = asPlainObject(req.body);
    const rawSessionId = typeof raw.session_id === 'string' ? raw.session_id.trim().slice(0, 128) : '';
    const payload = {
      message: typeof raw.message === 'string' ? raw.message : '',
      mode: typeof raw.mode === 'string' ? raw.mode : 'conversation',
      session_id: rawSessionId || undefined,
    };
    try {
      const { exitCode, data } = await runModuleCliJson('brain.cli', 'chat', payload, buildBrainChildEnv(), 35_000);
      res.status(exitCode === 0 ? 200 : safeHttpErrorStatus(data.status_code, 503)).json(data);
    } catch (err) {
      res.status(503).json({
        ok: false,
        error_code: 'opencode_offline',
        message: redactServerText(err instanceof Error ? err.message : 'Erro ao comunicar com OpenCode.'),
      });
    }
  });

  app.get('/api/brain/memory/episodes', async (req: Request, res: Response) => {
    const query = typeof req.query.q === 'string' ? req.query.q.slice(0, 120) : '';
    const sessionId = typeof req.query.session_id === 'string' ? req.query.session_id.trim().slice(0, 64) : '';
    try {
      const { exitCode, data } = await runModuleCliJson(
        'brain.cli',
        'list-episodes',
        { query, limit: 30, session_id: sessionId || undefined },
        buildBrainChildEnv(),
        15_000,
      );
      res.status(exitCode === 0 ? 200 : 400).json(data);
    } catch (err) {
      res.status(500).json({
        ok: false,
        message: redactServerText(err instanceof Error ? err.message : 'Falha ao listar episódios.'),
      });
    }
  });

  app.post('/api/brain/memory/episodes', async (req: Request, res: Response) => {
    const raw = asPlainObject(req.body);
    const rawSessionId = typeof raw.session_id === 'string' ? raw.session_id.trim().slice(0, 64) : '';
    const payload = {
      title: typeof raw.title === 'string' ? raw.title : '',
      content: typeof raw.content === 'string' ? raw.content : '',
      mode: typeof raw.mode === 'string' ? raw.mode : 'conversation',
      session_id: rawSessionId || undefined,
      tags: Array.isArray(raw.tags) ? raw.tags.slice(0, 8).map(String) : [],
    };
    try {
      const { exitCode, data } = await runModuleCliJson(
        'brain.cli',
        'add-episode',
        payload,
        buildBrainChildEnv(),
        15_000,
      );
      res.status(exitCode === 0 ? 201 : safeHttpErrorStatus(data.status_code, 400)).json(data);
    } catch (err) {
      res.status(500).json({
        ok: false,
        message: redactServerText(err instanceof Error ? err.message : 'Falha ao salvar episódio.'),
      });
    }
  });

  // Protected Commercial Operations routes (fail-closed W05/W06/W07 gates; zero fake sales).
  app.use('/api/commerce', requireAdmin);

  app.get('/api/commerce/overview', async (_req: Request, res: Response) => {
    try {
      const { exitCode, data } = await runModuleCliJson(
        'commerce.cli',
        'overview',
        null,
        buildCommercePresenceEnv(),
        15_000,
      );
      res.status(exitCode === 0 ? 200 : 500).json(data);
    } catch (err) {
      res.status(500).json({
        ok: false,
        message: redactServerText(err instanceof Error ? err.message : 'Falha ao carregar área comercial.'),
      });
    }
  });

  app.post('/api/commerce/offers', async (req: Request, res: Response) => {
    const raw = asPlainObject(req.body);
    try {
      const { exitCode, data } = await runModuleCliJson(
        'commerce.cli',
        'add-offer',
        raw,
        buildCommercePresenceEnv(),
        15_000,
      );
      res.status(exitCode === 0 ? 201 : safeHttpErrorStatus(data.status_code, 400)).json(data);
    } catch (err) {
      res.status(500).json({
        ok: false,
        message: redactServerText(err instanceof Error ? err.message : 'Falha ao cadastrar oferta.'),
      });
    }
  });

  app.post('/api/commerce/drafts', async (req: Request, res: Response) => {
    const raw = asPlainObject(req.body);
    try {
      const { exitCode, data } = await runModuleCliJson(
        'commerce.cli',
        'create-draft',
        raw,
        buildCommercePresenceEnv(),
        15_000,
      );
      res.status(exitCode === 0 ? 201 : safeHttpErrorStatus(data.status_code, 400)).json(data);
    } catch (err) {
      res.status(500).json({
        ok: false,
        message: redactServerText(err instanceof Error ? err.message : 'Falha ao salvar rascunho.'),
      });
    }
  });

  app.post('/api/commerce/campaigns', async (req: Request, res: Response) => {
    const raw = asPlainObject(req.body);
    try {
      const { exitCode, data } = await runModuleCliJson(
        'commerce.cli',
        'create-campaign',
        raw,
        buildCommercePresenceEnv(),
        15_000,
      );
      res.status(exitCode === 0 ? 201 : safeHttpErrorStatus(data.status_code, 400)).json(data);
    } catch (err) {
      res.status(500).json({
        ok: false,
        message: redactServerText(err instanceof Error ? err.message : 'Falha ao planejar campanha.'),
      });
    }
  });

  app.post('/api/commerce/events', async (req: Request, res: Response) => {
    const raw = asPlainObject(req.body);
    try {
      const { exitCode, data } = await runModuleCliJson(
        'commerce.cli',
        'record-event',
        raw,
        buildCommercePresenceEnv(),
        15_000,
      );
      res.status(exitCode === 0 ? 201 : safeHttpErrorStatus(data.status_code, 400)).json(data);
    } catch (err) {
      res.status(500).json({
        ok: false,
        message: redactServerText(err instanceof Error ? err.message : 'Falha ao registrar evento.'),
      });
    }
  });

  app.post('/api/commerce/gates/:gateId/attempt', async (req: Request, res: Response) => {
    const gateId = String(req.params.gateId || '').toUpperCase().slice(0, 16);
    const raw = asPlainObject(req.body);
    const action = typeof raw.action === 'string' ? raw.action.slice(0, 80) : 'external_action';
    try {
      const { exitCode, data } = await runModuleCliJson(
        'commerce.cli',
        'attempt-gate',
        { gate_id: gateId, action },
        buildCommercePresenceEnv(),
        10_000,
      );
      res.status(exitCode === 0 ? 403 : safeHttpErrorStatus(data.status_code, 403)).json(
        exitCode === 0
          ? {
              ok: false,
              blocked: true,
              error_code: 'gate_check_failed_closed',
              message: 'Bloqueado por segurança (fail-closed).',
            }
          : data,
      );
    } catch (err) {
      res.status(403).json({
        ok: false,
        blocked: true,
        error_code: 'gate_check_failed_closed',
        message: redactServerText(err instanceof Error ? err.message : 'Bloqueado por segurança (fail-closed).'),
      });
    }
  });

  // Protected on-demand GX IA Health Monitor routes backed by a single stateful
  // Python worker (`health_monitor.cli serve`, stdio JSON-lines, in-memory only,
  // zero background threads, zero polling, zero DB persistence, zero auto-switch).
  type HealthMonitorServeCmd =
    | 'overview'
    | 'evaluate'
    | 'mark_delivered_to_ui'
    | 'confirm_rendered'
    | 'acknowledge';

  const HEALTH_PANEL_SURFACE = 'painel_soberano_saude';
  const HEALTH_MAX_RESPONSE_BYTES = 2 * 1024 * 1024;
  const HEALTH_REQUEST_TIMEOUT_MS = 12_000;

  interface PendingHealthCall {
    resolve: (data: Record<string, unknown>) => void;
    reject: (err: Error) => void;
    timer: ReturnType<typeof setTimeout>;
  }

  class HealthMonitorSessionBridge {
    private child: ChildProcess | null = null;
    private stdoutBuffer = '';
    private reqSeq = 0;
    private pending = new Map<number, PendingHealthCall>();
    private queue: Promise<unknown> = Promise.resolve();
    private sessionStartedAt: string | null = null;
    private restartCount = 0;

    private failAllPending(reason: string): void {
      for (const [, entry] of this.pending) {
        clearTimeout(entry.timer);
        entry.reject(new Error(reason));
      }
      this.pending.clear();
    }

    private ensureStarted(): ChildProcess {
      if (this.child && this.child.exitCode === null && !this.child.killed) {
        return this.child;
      }
      if (this.sessionStartedAt !== null) {
        this.restartCount += 1;
      }
      this.stdoutBuffer = '';
      const proc = spawn('python3', ['-m', 'health_monitor.cli', 'serve'], {
        cwd: __dirname,
        shell: false,
        stdio: ['pipe', 'pipe', 'pipe'],
        env: buildSanitizedChildEnv({}),
      });
      this.child = proc;
      this.sessionStartedAt = new Date().toISOString();

      proc.stdout?.on('data', (chunk: Buffer) => {
        if (this.stdoutBuffer.length > HEALTH_MAX_RESPONSE_BYTES) {
          this.stdoutBuffer = '';
          this.failAllPending('Resposta do Health Monitor excedeu limite seguro.');
          return;
        }
        this.stdoutBuffer += chunk.toString('utf8');
        let nlIdx = this.stdoutBuffer.indexOf('\n');
        while (nlIdx !== -1) {
          const line = this.stdoutBuffer.slice(0, nlIdx).trim();
          this.stdoutBuffer = this.stdoutBuffer.slice(nlIdx + 1);
          nlIdx = this.stdoutBuffer.indexOf('\n');
          if (!line) continue;
          try {
            const parsed = JSON.parse(line) as {
              id?: number;
              ok?: boolean;
              data?: Record<string, unknown>;
              message?: string;
            };
            const id = typeof parsed.id === 'number' ? parsed.id : -1;
            const waiter = this.pending.get(id);
            if (!waiter) continue;
            this.pending.delete(id);
            clearTimeout(waiter.timer);
            const payload =
              parsed.data && typeof parsed.data === 'object'
                ? parsed.data
                : { ok: Boolean(parsed.ok), message: redactServerText(String(parsed.message || '')) };
            waiter.resolve(payload);
          } catch {
            // Ignore malformed line without crashing server.
          }
        }
      });

      proc.stderr?.on('data', () => {
        // Swallow raw stderr to prevent leaking unexpected tokens into logs.
      });

      proc.on('exit', () => {
        if (this.child === proc) {
          this.child = null;
        }
        this.failAllPending('Processo em memória do Health Monitor foi encerrado.');
      });

      proc.on('error', (err) => {
        if (this.child === proc) {
          this.child = null;
        }
        this.failAllPending(`Falha no processo do Health Monitor: ${redactServerText(err.message)}`);
      });

      return proc;
    }

    public call(cmd: HealthMonitorServeCmd, payload: Record<string, unknown> = {}): Promise<Record<string, unknown>> {
      const run = () =>
        new Promise<Record<string, unknown>>((resolve, reject) => {
          const proc = this.ensureStarted();
          if (!proc.stdin || !proc.stdin.writable) {
            reject(new Error('Canal stdin do Health Monitor indisponível.'));
            return;
          }
          this.reqSeq += 1;
          const id = this.reqSeq;
          const timer = setTimeout(() => {
            const waiter = this.pending.get(id);
            if (waiter) {
              this.pending.delete(id);
              waiter.reject(new Error(`Timeout ao executar comando '${cmd}' no Health Monitor.`));
            }
          }, HEALTH_REQUEST_TIMEOUT_MS);
          this.pending.set(id, { resolve, reject, timer });
          const wire = `${JSON.stringify({ id, cmd, payload })}\n`;
          proc.stdin.write(wire, 'utf8', (err) => {
            if (err) {
              const waiter = this.pending.get(id);
              if (waiter) {
                this.pending.delete(id);
                clearTimeout(waiter.timer);
                waiter.reject(new Error('Falha ao enviar comando ao Health Monitor.'));
              }
            }
          });
        });

      const next = this.queue.then(run, run);
      this.queue = next.catch(() => undefined);
      return next;
    }

    public sessionMeta(): { session_started_at: string | null; worker_restart_count: number; panel_surface: string } {
      return {
        session_started_at: this.sessionStartedAt,
        worker_restart_count: this.restartCount,
        panel_surface: HEALTH_PANEL_SURFACE,
      };
    }

    public stop(): void {
      const proc = this.child;
      this.child = null;
      this.failAllPending('Servidor encerrando.');
      if (!proc) return;
      try {
        proc.stdin?.end();
      } catch {
        // Ignore already closed stdin.
      }
      try {
        proc.kill('SIGTERM');
      } catch {
        // Ignore already exited process.
      }
    }
  }

  const healthBridge = new HealthMonitorSessionBridge();

  app.use('/api/health-monitor', requireAdmin);

  app.get('/api/health-monitor/overview', async (_req: Request, res: Response) => {
    try {
      // Serving this authenticated admin response proves delivery to the authenticated UI,
      // NOT rendering inside the browser DOM (which requires POST /confirm-rendered).
      const data = await healthBridge.call('overview', { mark_delivered_to_ui: true });
      res.json({
        ...data,
        ...healthBridge.sessionMeta(),
        last_evaluated_at:
          typeof data.last_evaluated_at_epoch === 'number'
            ? new Date(data.last_evaluated_at_epoch * 1000).toISOString()
            : null,
      });
    } catch (err) {
      res.status(503).json({
        ok: false,
        error_code: 'health_monitor_unavailable',
        message: redactServerText(err instanceof Error ? err.message : 'Health Monitor indisponível.'),
      });
    }
  });

  app.post('/api/health-monitor/evaluate', async (req: Request, res: Response) => {
    const raw = asPlainObject(req.body);
    const simulateFailure = raw.simulate_delivery_failure === true;
    const payload: Record<string, unknown> = Array.isArray(raw.samples)
      ? { samples: raw.samples.slice(0, 10), simulate_delivery_failure: simulateFailure }
      : {
          provider_id: typeof raw.provider_id === 'string' ? raw.provider_id.slice(0, 80) : 'ollama/qwen3-1.7b-32k',
          component: typeof raw.component === 'string' ? raw.component.slice(0, 80) : 'brain_runtime',
          available: raw.available !== false,
          quota_used_ratio: raw.quota_used_ratio ?? null,
          latency_ms: raw.latency_ms ?? null,
          consecutive_errors: raw.consecutive_errors ?? 0,
          error_rate: raw.error_rate ?? null,
          cost_usd: raw.cost_usd ?? null,
          quality_score: raw.quality_score ?? null,
          note: typeof raw.note === 'string' ? raw.note.slice(0, 240) : '',
          observed_at_epoch: typeof raw.observed_at_epoch === 'number' ? raw.observed_at_epoch : null,
          simulate_delivery_failure: simulateFailure,
        };
    try {
      const data = await healthBridge.call('evaluate', payload);
      if (data.ok === false) {
        res.status(400).json(data);
        return;
      }
      res.json({
        ...data,
        ...healthBridge.sessionMeta(),
      });
    } catch (err) {
      res.status(500).json({
        ok: false,
        error_code: 'health_monitor_failed',
        message: redactServerText(err instanceof Error ? err.message : 'Falha ao avaliar saúde operacional.'),
      });
    }
  });

  app.post('/api/health-monitor/confirm-rendered', async (req: Request, res: Response) => {
    const raw = asPlainObject(req.body);
    const alertsInput = Array.isArray(raw.alerts) ? raw.alerts.slice(0, 200) : [];
    if (alertsInput.length === 0) {
      res.status(400).json({
        ok: false,
        error_code: 'invalid_input',
        message: 'Informe ao menos um item {alert_id, receipt_id} renderizado na interface.',
      });
      return;
    }
    const sanitizedItems = alertsInput.map((item) => {
      const obj = asPlainObject(item);
      return {
        alert_id: typeof obj.alert_id === 'string' ? obj.alert_id.trim().slice(0, 80) : '',
        receipt_id: typeof obj.receipt_id === 'string' ? obj.receipt_id.trim().slice(0, 80) : '',
      };
    });
    const surface = typeof raw.surface === 'string' ? raw.surface.trim().slice(0, 80) : HEALTH_PANEL_SURFACE;
    try {
      const data = await healthBridge.call('confirm_rendered', {
        alerts: sanitizedItems,
        surface,
      });
      if (data.ok === false) {
        res.status(400).json(data);
        return;
      }
      res.json({
        ...data,
        ...healthBridge.sessionMeta(),
      });
    } catch (err) {
      res.status(500).json({
        ok: false,
        error_code: 'health_monitor_confirm_failed',
        message: redactServerText(err instanceof Error ? err.message : 'Falha ao confirmar renderização.'),
      });
    }
  });

  app.post('/api/health-monitor/acknowledge', async (req: Request, res: Response) => {
    const raw = asPlainObject(req.body);
    const alertId = typeof raw.alert_id === 'string' ? raw.alert_id.trim().slice(0, 80) : '';
    if (!alertId) {
      res.status(400).json({ ok: false, error_code: 'invalid_input', message: 'Campo alert_id obrigatório.' });
      return;
    }
    try {
      const data = await healthBridge.call('acknowledge', { alert_id: alertId });
      if (data.ok === false) {
        res.status(data.error_code === 'alert_not_found' ? 404 : 400).json(data);
        return;
      }
      res.json({
        ...data,
        ...healthBridge.sessionMeta(),
      });
    } catch (err) {
      res.status(500).json({
        ok: false,
        error_code: 'health_monitor_ack_failed',
        message: redactServerText(err instanceof Error ? err.message : 'Falha ao registrar ciência.'),
      });
    }
  });

  // Allowlisted read-only notebook downloads (zero secrets inside notebooks).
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

  const KAGGLE_TARGET_OWNER = 'claudiorobertomelo';
  const KAGGLE_TARGET_SLUG = 'notebook47bff6217d';
  const KAGGLE_TARGET_ID = `${KAGGLE_TARGET_OWNER}/${KAGGLE_TARGET_SLUG}`;
  const KAGGLE_PROBE_PATH = path.join(RUNTIME_DIR, 'kaggle_auth_probe_status.json');

  async function probeKaggleNotebookReadOnly(): Promise<Record<string, unknown>> {
    const rawToken = process.env.KAGGLE_API_TOKEN?.trim() || '';
    const base: Record<string, unknown> = {
      checkedAt: new Date().toISOString(),
      targetNotebook: KAGGLE_TARGET_ID,
      mode: 'read_only_kernel_status',
      tokenPresent: Boolean(rawToken),
      tokenSource: rawToken ? 'env_api_token' : 'missing',
      isKgatPrefix: rawToken ? rawToken.startsWith('KGAT_') : false,
      authenticated: false,
      httpStatus: null,
      kernelStatus: null,
      failureMessage: null,
      errorCode: null,
      secretsExposed: false,
    };
    if (!rawToken) {
      base.errorCode = 'credentials_missing';
      return base;
    }
    const url = `https://www.kaggle.com/api/v1/kernels/status?userName=${encodeURIComponent(
      KAGGLE_TARGET_OWNER,
    )}&kernelSlug=${encodeURIComponent(KAGGLE_TARGET_SLUG)}`;
    try {
      const resp = await fetch(url, {
        method: 'GET',
        redirect: 'manual',
        signal: AbortSignal.timeout(12_000),
        headers: {
          Authorization: `Bearer ${rawToken}`,
          Accept: 'application/json',
        },
      });
      base.httpStatus = resp.status;
      if (resp.status >= 300 && resp.status < 400) {
        base.errorCode = 'redirect_blocked';
        return base;
      }
      const statusText = (await resp.text()).slice(0, 65_536);
      let statusParsed: Record<string, unknown> = {};
      try {
        statusParsed = statusText ? (JSON.parse(statusText) as Record<string, unknown>) : {};
      } catch {
        statusParsed = {};
      }
      if (resp.status === 401 || resp.status === 403) {
        base.errorCode = 'unauthorized';
        if (typeof statusParsed.message === 'string') {
          base.failureMessage = redactServerText(statusParsed.message).slice(0, 200);
        }
        return base;
      }
      if (resp.ok) {
        base.authenticated = true;
        base.kernelStatus =
          typeof statusParsed.status === 'string' ? redactServerText(statusParsed.status).slice(0, 80) : null;
        base.failureMessage =
          typeof statusParsed.failureMessage === 'string' && statusParsed.failureMessage.trim()
            ? redactServerText(statusParsed.failureMessage.trim()).slice(0, 240)
            : null;
      } else {
        base.errorCode = 'http_error';
        if (typeof statusParsed.message === 'string') {
          base.failureMessage = redactServerText(statusParsed.message).slice(0, 200);
        }
      }

      // Secondary strictly read-only checks to distinguish auth vs slug/visibility/scope.
      const secondaryUrls: Array<[string, string]> = [
        ['profileKernels', 'https://www.kaggle.com/api/v1/kernels/list?group=profile'],
        ['ownerKernels', `https://www.kaggle.com/api/v1/kernels/list?user=${encodeURIComponent(KAGGLE_TARGET_OWNER)}`],
        ['ownerDatasets', `https://www.kaggle.com/api/v1/datasets/list?user=${encodeURIComponent(KAGGLE_TARGET_OWNER)}`],
      ];
      const secondaryResults: Record<string, unknown> = {};
      for (const [label, checkUrl] of secondaryUrls) {
        try {
          const r = await fetch(checkUrl, {
            method: 'GET',
            redirect: 'manual',
            signal: AbortSignal.timeout(12_000),
            headers: {
              Authorization: `Bearer ${rawToken}`,
              Accept: 'application/json',
            },
          });
          const bodyText = (await r.text()).slice(0, 65_536);
          if (r.ok) {
            const parsedList = bodyText ? (JSON.parse(bodyText) as unknown) : [];
            const arr = Array.isArray(parsedList) ? parsedList : [];
            const refs = arr
              .map((item) =>
                item && typeof item === 'object' ? String((item as Record<string, unknown>).ref || '') : '',
              )
              .filter(Boolean)
              .slice(0, 20)
              .map((ref) => redactServerText(ref).slice(0, 120));
            secondaryResults[label] = {
              httpStatus: r.status,
              count: arr.length,
              refs,
              targetFound: label.includes('Kernels') ? refs.includes(KAGGLE_TARGET_ID) : undefined,
            };
            if (label === 'mineKernels' || label === 'profileKernels') {
              base.authenticated = true;
            }
          } else {
            let msg: string | null = null;
            try {
              const errObj = bodyText ? (JSON.parse(bodyText) as Record<string, unknown>) : {};
              if (typeof errObj.message === 'string') {
                msg = redactServerText(errObj.message).slice(0, 160);
              }
            } catch {
              msg = null;
            }
            secondaryResults[label] = { httpStatus: r.status, message: msg };
          }
        } catch (secErr) {
          secondaryResults[label] = {
            httpStatus: null,
            message: redactServerText(secErr instanceof Error ? secErr.message : 'network_error').slice(0, 120),
          };
        }
      }
      base.secondaryReadChecks = secondaryResults;
      return base;
    } catch (err) {
      base.errorCode = 'network_error';
      base.failureMessage = redactServerText(err instanceof Error ? err.message : 'Erro de rede').slice(0, 200);
      return base;
    }
  }

  // Admin-protected strictly read-only Kaggle auth probe (zero secrets returned).
  app.use('/api/kaggle-brain', requireAdmin);
  app.get('/api/kaggle-brain/auth-check', async (_req: Request, res: Response) => {
    const result = await probeKaggleNotebookReadOnly();
    res.status(result.authenticated ? 200 : result.tokenPresent ? 502 : 503).json(result);
  });

  // In non-production dev preview, run one safe read-only probe inside server.ts
  // (where AI Studio injects Secrets) and persist only non-secret status booleans.
  if (!IS_PRODUCTION && process.env.KAGGLE_API_TOKEN?.trim()) {
    probeKaggleNotebookReadOnly()
      .then((result) => {
        ensureSafeDirs();
        fs.writeFileSync(KAGGLE_PROBE_PATH, JSON.stringify(result, null, 2) + '\n', {
          mode: 0o600,
          encoding: 'utf8',
        });
      })
      .catch(() => {
        // Ignore non-fatal probe persistence failure.
      });
  }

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
    console.log(`[eda-runtime] Console protegido & Gateway Proxy em http://127.0.0.1:${PORT}`);
    console.log(`[eda-runtime] Gateway HTTPS Python PID=${gwState.pid ?? 'erro'} SQLite=${DB_PATH}`);
    console.log(
      `[eda-runtime] Auth admin mode=${getAuthMode()} trustProxy=${String(TRUST_PROXY_CONFIG)}`,
    );
  });

  const shutdown = async () => {
    server.close();
    healthBridge.stop();
    await stopCloudflareTunnel();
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
