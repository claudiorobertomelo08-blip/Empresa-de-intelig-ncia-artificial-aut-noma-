import { useState } from 'react';
import { Check, Copy, Download } from 'lucide-react';
import { ACCEPTANCE_CRITERIA, DIRECTORY_TREE } from '../data/packageMeta';

interface GithubTransferSectionProps {
  onDownloadZip: () => void;
}

const COMMIT_COMMANDS = `unzip kaggle_worker_package.zip -d /caminho/para/seu-repositorio/
cd /caminho/para/seu-repositorio

# 1. Conferir se não há segredos acidentais
git status

# 2. Executar testes locais (apenas biblioteca padrão Python 3.10+)
python3 -m unittest discover -s kaggle_worker/tests -v

# 3. Criar branch dedicada e realizar commit manual
git checkout -b chore/kaggle-worker-scaffold
git add kaggle_worker/
git commit -m "feat(kaggle-worker): add scaffold package for tests 17-20"`;

export function GithubTransferSection({ onDownloadZip }: GithubTransferSectionProps) {
  const [copied, setCopied] = useState<'tree' | 'cmd' | null>(null);

  const handleCopy = async (text: string, target: 'tree' | 'cmd') => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(target);
      setTimeout(() => setCopied(null), 1600);
    } catch {
      setCopied(null);
    }
  };

  return (
    <div className="space-y-8">
      <section className="max-w-3xl space-y-2">
        <h2 className="text-2xl font-semibold tracking-tight text-slate-900">
          Transferência manual e commit no GitHub
        </h2>
        <p className="text-sm leading-relaxed text-slate-600">
          Nenhuma tentativa de acesso ao GitHub foi realizada nesta etapa. Baixe o arquivo ZIP
          preservando caminhos, revise os arquivos e execute o commit manualmente no repositório
          oficial.
        </p>
      </section>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 items-stretch">
        <section className="border border-slate-200 bg-white rounded-lg flex flex-col">
          <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-900">Árvore completa de arquivos</h3>
            <button
              type="button"
              onClick={() => handleCopy(DIRECTORY_TREE, 'tree')}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 hover:text-[#0f4c5c] cursor-pointer whitespace-nowrap"
            >
              {copied === 'tree' ? (
                <>
                  <Check className="w-3.5 h-3.5 text-emerald-700" />
                  Copiado
                </>
              ) : (
                <>
                  <Copy className="w-3.5 h-3.5" />
                  Copiar árvore
                </>
              )}
            </button>
          </div>
          <pre className="p-5 text-xs leading-6 font-mono text-slate-700 overflow-auto flex-1">
            {DIRECTORY_TREE}
          </pre>
        </section>

        <section className="flex flex-col gap-6">
          <div className="border border-slate-200 bg-white rounded-lg overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between">
              <h3 className="text-sm font-semibold text-slate-900">Passos de commit manual</h3>
              <button
                type="button"
                onClick={() => handleCopy(COMMIT_COMMANDS, 'cmd')}
                className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 hover:text-[#0f4c5c] cursor-pointer whitespace-nowrap"
              >
                {copied === 'cmd' ? (
                  <>
                    <Check className="w-3.5 h-3.5 text-emerald-700" />
                    Copiado
                  </>
                ) : (
                  <>
                    <Copy className="w-3.5 h-3.5" />
                    Copiar comandos
                  </>
                )}
              </button>
            </div>
            <pre className="p-5 text-xs leading-6 font-mono text-slate-800 overflow-x-auto bg-slate-50/50">
              {COMMIT_COMMANDS}
            </pre>
            <div className="px-5 py-3.5 border-t border-slate-200 flex items-center justify-between gap-3">
              <p className="text-xs text-slate-500">
                Scripts <code className="font-mono">.sh</code> preservam permissão executável no ZIP.
              </p>
              <button
                type="button"
                onClick={onDownloadZip}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium text-white bg-[#0f4c5c] rounded-md hover:bg-[#0a3642] transition-colors whitespace-nowrap shrink-0 cursor-pointer"
              >
                <Download className="w-3.5 h-3.5" />
                Baixar pacote ZIP
              </button>
            </div>
          </div>

          <div className="border border-slate-200 bg-white rounded-lg p-5 space-y-3 flex-1">
            <h3 className="text-sm font-semibold text-slate-900">
              Critérios de aceite para etapas futuras
            </h3>
            <ul className="space-y-2 text-sm text-slate-600">
              {ACCEPTANCE_CRITERIA.map((criterion, index) => (
                <li key={criterion} className="flex items-start gap-2.5">
                  <span className="font-mono text-xs text-slate-400 tabular-nums pt-0.5 shrink-0">
                    {String(index + 1).padStart(2, '0')}.
                  </span>
                  <span>{criterion}</span>
                </li>
              ))}
            </ul>
          </div>
        </section>
      </div>
    </div>
  );
}
