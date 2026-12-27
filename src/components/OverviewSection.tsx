import { ArrowUpRight } from 'lucide-react';
import {
  IMPLEMENTATION_MATRIX,
  INCOMPATIBILITIES,
  NOTION_URL,
  STATIC_TEST_SUMMARY,
} from '../data/packageMeta';
import type { PackageFile } from '../data/packageBundle';

interface OverviewSectionProps {
  files: PackageFile[];
  onOpenFiles: (path?: string) => void;
  onOpenVerification: () => void;
  onOpenGithub: () => void;
}

function formatKb(bytes: number): string {
  return `${(bytes / 1024).toFixed(1)} KB`;
}

export function OverviewSection({
  files,
  onOpenFiles,
  onOpenVerification,
  onOpenGithub,
}: OverviewSectionProps) {
  const totalBytes = files.reduce((sum, f) => sum + f.bytes, 0);
  const totalLines = files.reduce((sum, f) => sum + f.lines, 0);

  return (
    <div className="space-y-10">
      <section className="max-w-3xl space-y-3">
        <p className="text-xs font-medium text-slate-500">
          Empresa Digital Autônoma <span aria-hidden="true">·</span> Testes 17, 18, 19 e 20
        </p>
        <h1 className="text-3xl sm:text-4xl font-semibold tracking-tight text-slate-900 text-balance">
          Pacote estruturado do Kaggle Worker
        </h1>
        <p className="text-base leading-relaxed text-slate-600">
          Conjunto completo de configuração não secreta, executor restrito por allowlist, notebook-base,
          scripts de bootstrap, testes e documentação pronto para revisão e commit manual no GitHub.
          Esta entrega não declara o worker operacional nem executa integrações externas.
        </p>
      </section>

      <section
        aria-label="Aviso sobre referência Notion"
        className="border border-slate-200 bg-white rounded-lg p-5 flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between"
      >
        <div className="space-y-1.5 max-w-3xl">
          <h2 className="text-sm font-semibold text-slate-900">
            Limitação de acesso ao Notion
          </h2>
          <p className="text-sm leading-relaxed text-slate-600">
            A página oficial informada ({NOTION_URL}) não estava acessível neste ambiente isolado.
            Nenhuma decisão ausente foi inventada: endpoints do gateway, nomes definitivos de Secrets
            e modelo principal estão marcados como placeholders <code className="font-mono text-xs bg-slate-100 px-1 py-0.5 rounded">CONFIGURE_*</code> aguardando
            confirmação do fundador.
          </p>
        </div>
        <button
          type="button"
          onClick={() => onOpenFiles('kaggle_worker/docs/06_LIMITACOES_E_CRITERIOS_ACEITE.md')}
          className="inline-flex items-center gap-1.5 text-sm font-medium text-[#0f4c5c] hover:text-[#0a3642] transition-colors whitespace-nowrap shrink-0 cursor-pointer"
        >
          Ver pendências
          <ArrowUpRight className="w-4 h-4" />
        </button>
      </section>

      <section className="grid grid-cols-2 lg:grid-cols-4 border border-slate-200 bg-white rounded-lg divide-y lg:divide-y-0 lg:divide-x divide-slate-200">
        <div className="p-5 space-y-1">
          <p className="text-xs font-medium text-slate-500">Arquivos preparados</p>
          <p className="text-2xl font-semibold text-slate-900 font-mono tabular-nums">
            {files.length}
          </p>
          <p className="text-xs text-slate-500 tabular-nums">
            {totalLines} linhas · {formatKb(totalBytes)}
          </p>
        </div>
        <div className="p-5 space-y-1">
          <p className="text-xs font-medium text-slate-500">Testes locais aprovados</p>
          <p className="text-2xl font-semibold text-slate-900 font-mono tabular-nums">
            {STATIC_TEST_SUMMARY.passed}/{STATIC_TEST_SUMMARY.total}
          </p>
          <button
            type="button"
            onClick={onOpenVerification}
            className="text-xs text-[#0f4c5c] hover:underline tabular-nums cursor-pointer"
          >
            {STATIC_TEST_SUMMARY.skipped} pulados por ambiente
          </button>
        </div>
        <div className="p-5 space-y-1">
          <p className="text-xs font-medium text-slate-500">Pins diretos em requirements.in</p>
          <p className="text-2xl font-semibold text-slate-900 font-mono tabular-nums">3</p>
          <p className="text-xs text-slate-500">Lockfile sem hashes inventados</p>
        </div>
        <div className="p-5 space-y-1">
          <p className="text-xs font-medium text-slate-500">Segredos ou contas criadas</p>
          <p className="text-2xl font-semibold text-slate-900 font-mono tabular-nums">0</p>
          <button
            type="button"
            onClick={onOpenGithub}
            className="text-xs text-[#0f4c5c] hover:underline cursor-pointer"
          >
            Guia de commit manual
          </button>
        </div>
      </section>

      <section className="space-y-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-lg font-semibold text-slate-900">
            Implementado versus pendente de execução futura
          </h2>
          <p className="text-xs text-slate-500">
            Nenhum item pendente é tratado como aprovado
          </p>
        </div>
        <div className="border border-slate-200 bg-white rounded-lg overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-slate-200 text-xs font-medium text-slate-500">
                <th className="py-3 px-4">Entrega</th>
                <th className="py-3 px-4 w-36">Estado</th>
                <th className="py-3 px-4">Escopo e observação</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-sm">
              {IMPLEMENTATION_MATRIX.map((row) => (
                <tr key={row.item} className="hover:bg-slate-50/70 transition-colors">
                  <td className="py-3 px-4 font-medium text-slate-900">{row.item}</td>
                  <td
                    className={`py-3 px-4 font-medium whitespace-nowrap ${
                      row.status === 'Implementado' ? 'text-emerald-700' : 'text-amber-700'
                    }`}
                  >
                    {row.status}
                  </td>
                  <td className="py-3 px-4 text-slate-600">{row.scope}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="space-y-4">
        <h2 className="text-lg font-semibold text-slate-900">
          Incompatibilidades e pontos de verificação
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {INCOMPATIBILITIES.map((entry) => (
            <article
              key={entry.title}
              className="border border-slate-200 bg-white rounded-lg p-5 space-y-2"
            >
              <h3 className="text-sm font-semibold text-slate-900">{entry.title}</h3>
              <p className="text-sm leading-relaxed text-slate-600">{entry.detail}</p>
            </article>
          ))}
        </div>
      </section>
    </div>
  );
}
