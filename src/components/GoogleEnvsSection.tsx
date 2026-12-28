import { Download, Copy, Check } from 'lucide-react';
import { useState } from 'react';

const WORKER_ROUTES = [
  'POST /v1/worker/claim',
  'POST /v1/worker/heartbeat',
  'POST /v1/worker/checkpoint',
  'POST /v1/worker/complete',
  'POST /v1/worker/fail',
  'POST /v1/worker/release',
];

const NOTEBOOKS = [
  {
    name: 'kaggle_worker_live_demo.ipynb',
    title: 'Kaggle Worker ao vivo (demo_noop)',
    env: 'Kaggle gratuito · Python 3.11 / 3.12',
    description:
      'Instala xvfb, gnome-screenshot, xauth, gui-agents==0.3.2 e playwright; lê Secrets do Kaggle; valida Agent S3 e executa o ciclo demo_noop contra o Gateway HTTPS.',
  },
  {
    name: 'colab_worker_runner.ipynb',
    title: 'Google Colab auxiliar (Gateway + túnel cloudflared ou Worker)',
    env: 'Google Colab gratuito · fallback opcional',
    description:
      'Sobe o Gateway HTTPS com SQLiteTaskStore e túnel temporário gratuito cloudflared (zero VPS) para conexão externa do Kaggle Worker, ou executa um ciclo Worker.',
  },
  {
    name: 'kaggle_worker_base.ipynb',
    title: 'Kaggle Worker base (SAFE_PREP_MODE)',
    env: 'Kaggle · inspeção segura',
    description:
      'Notebook base consolidado dos Testes 17–20 com inicialização controlada de Xvfb, Chromium headed e contratos congelados.',
  },
];

export function GoogleEnvsSection() {
  const [copiedUrl, setCopiedUrl] = useState(false);
  const currentOrigin = typeof window !== 'undefined' ? window.location.origin : '';

  const copyOrigin = async () => {
    try {
      await navigator.clipboard.writeText(currentOrigin);
      setCopiedUrl(true);
      setTimeout(() => setCopiedUrl(false), 1800);
    } catch {
      // Ignore clipboard failure in restricted iframe.
    }
  };

  return (
    <div className="space-y-8">
      <section className="space-y-2 pb-6 border-b border-slate-200 max-w-3xl">
        <p className="text-xs font-medium text-slate-500">
          Ambientes gratuitos do Google · Sem VPS · Sem faturamento ativo
        </p>
        <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-slate-900">
          Preparação para Kaggle, Colab e AI Studio
        </h1>
        <p className="text-sm leading-relaxed text-slate-600">
          Baixe os notebooks prontos para executar o Worker no Kaggle gratuito e conectar via HTTPS
          ao Gateway. Credenciais reais nunca ficam no código: são lidas apenas dos Secrets do
          ambiente.
        </p>
      </section>

      <section className="bg-white border border-slate-200 rounded-md divide-y divide-slate-200">
        {NOTEBOOKS.map((nb) => (
          <div
            key={nb.name}
            className="p-5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4"
          >
            <div className="space-y-1 max-w-2xl">
              <p className="text-sm font-semibold text-slate-900">{nb.title}</p>
              <p className="text-xs text-slate-500">
                {nb.env} · <span className="font-mono">{nb.name}</span>
              </p>
              <p className="text-xs text-slate-600 leading-relaxed">{nb.description}</p>
            </div>
            <a
              href={`/api/artifacts/notebook/${encodeURIComponent(nb.name)}`}
              download={nb.name}
              className="inline-flex items-center justify-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-[#0f4c5c] rounded-md hover:bg-[#0a3642] transition-colors whitespace-nowrap shrink-0"
            >
              <Download className="w-3.5 h-3.5" />
              Baixar notebook
            </a>
          </div>
        ))}
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white border border-slate-200 rounded-md p-6 space-y-4">
          <h2 className="text-sm font-semibold text-slate-900">
            Endpoint HTTPS e Secrets necessários
          </h2>
          <div className="space-y-1.5">
            <p className="text-xs text-slate-500">URL deste Gateway no Google AI Studio</p>
            <div className="flex items-center gap-2">
              <code className="flex-1 px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-md text-slate-800 truncate">
                {currentOrigin || 'https://<url-do-gateway>'}
              </code>
              <button
                type="button"
                onClick={() => void copyOrigin()}
                className="inline-flex items-center gap-1 px-3 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-md hover:bg-slate-50 cursor-pointer whitespace-nowrap shrink-0"
              >
                {copiedUrl ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                {copiedUrl ? 'Copiado' : 'Copiar'}
              </button>
            </div>
          </div>

          <div className="space-y-2 text-xs text-slate-700 pt-2 border-t border-slate-100">
            <p>
              <span className="font-mono font-medium text-slate-900">CONSOLE_ADMIN_PASSWORD</span> —
              Protege /api/gateway/* no AI Studio (distinta dos tokens de Worker e OpenCode).
            </p>
            <p>
              <span className="font-mono font-medium text-slate-900">OPENCODE_GATEWAY_TOKEN</span> —
              Configure em Settings → Secrets no AI Studio (exclusivo do papel OpenCode).
            </p>
            <p>
              <span className="font-mono font-medium text-slate-900">KW_GATEWAY_WORKER_TOKEN</span>{' '}
              — Mesmo valor no AI Studio e nos Secrets do Kaggle/Colab (papel Worker).
            </p>
            <p>
              <span className="font-mono font-medium text-slate-900">KW_GATEWAY_BASE_URL</span> —
              URL HTTPS pública do túnel Cloudflare (<span className="font-mono">--origin-ca-pool</span>, sem <span className="font-mono">--no-tls-verify</span>).
            </p>
          </div>
        </div>

        <div className="bg-white border border-slate-200 rounded-md p-6 space-y-4">
          <h2 className="text-sm font-semibold text-slate-900">
            6 rotas oficiais do Worker e verificação Agent S3
          </h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 text-xs font-mono text-slate-700">
            {WORKER_ROUTES.map((route) => (
              <div key={route} className="px-2.5 py-1.5 bg-slate-50 rounded text-slate-800">
                {route}
              </div>
            ))}
          </div>
          <div className="pt-3 border-t border-slate-100 space-y-1 text-xs text-slate-600 leading-relaxed">
            <p>
              Wheel oficial verificado no PyPI:{' '}
              <span className="font-mono text-slate-900">gui_agents-0.3.2-py3-none-any.whl</span>{' '}
              (174.656 bytes · Python 3.9 a 3.12).
            </p>
            <p>
              Assinaturas confirmadas:{' '}
              <span className="font-mono text-slate-900">AgentS3.reset()</span>,{' '}
              <span className="font-mono text-slate-900">AgentS3.predict(instruction, observation)</span>{' '}
              e <span className="font-mono text-slate-900">OSWorldACI(env=None, ...)</span>.
            </p>
          </div>
        </div>
      </section>
    </div>
  );
}
