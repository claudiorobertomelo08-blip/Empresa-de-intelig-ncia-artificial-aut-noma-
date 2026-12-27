import { useMemo, useState } from 'react';
import { STATIC_TEST_SUMMARY, TEST_RECORDS } from '../data/packageMeta';

type StatusFilter = 'all' | 'ok' | 'skipped';

export function VerificationSection() {
  const [filter, setFilter] = useState<StatusFilter>('all');

  const visibleTests = useMemo(() => {
    if (filter === 'all') return TEST_RECORDS;
    return TEST_RECORDS.filter((t) => t.status === filter);
  }, [filter]);

  return (
    <div className="space-y-8">
      <section className="max-w-3xl space-y-2">
        <h2 className="text-2xl font-semibold tracking-tight text-slate-900">
          Verificação estática e testes unitários executados
        </h2>
        <p className="text-sm leading-relaxed text-slate-600">
          Resultados reais obtidos localmente em {STATIC_TEST_SUMMARY.pythonVersion} ({STATIC_TEST_SUMMARY.durationSeconds}).
          Os testes dependentes de Xvfb, PyAutoGUI, Chromium, Agent S3 e rede pública foram
          mantidos como pulados explicitamente.
        </p>
      </section>

      <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 border border-slate-200 bg-white rounded-lg divide-y sm:divide-y-0 sm:divide-x divide-slate-200">
        <div className="p-4 space-y-1">
          <p className="text-xs text-slate-500">Unit tests (stdlib)</p>
          <p className="text-lg font-semibold font-mono tabular-nums text-slate-900">
            {STATIC_TEST_SUMMARY.passed} OK · {STATIC_TEST_SUMMARY.skipped} pulados
          </p>
        </div>
        <div className="p-4 space-y-1">
          <p className="text-xs text-slate-500">Scripts shell (bash -n)</p>
          <p className="text-sm font-medium text-slate-900">{STATIC_TEST_SUMMARY.bashSyntaxCheck}</p>
        </div>
        <div className="p-4 space-y-1">
          <p className="text-xs text-slate-500">JSON &amp; Notebook</p>
          <p className="text-sm font-medium text-slate-900">Válidos e compiláveis</p>
        </div>
        <div className="p-4 space-y-1">
          <p className="text-xs text-slate-500">Auditoria AST de segurança</p>
          <p className="text-sm font-medium text-emerald-700">Sem exec/eval/subprocess</p>
        </div>
      </section>

      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-1 p-1 bg-slate-200/70 rounded-lg">
            {[
              { id: 'all', label: `Todos (${STATIC_TEST_SUMMARY.total})` },
              { id: 'ok', label: `Aprovados (${STATIC_TEST_SUMMARY.passed})` },
              { id: 'skipped', label: `Pulados (${STATIC_TEST_SUMMARY.skipped})` },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setFilter(tab.id as StatusFilter)}
                className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap shrink-0 cursor-pointer tabular-nums ${
                  filter === tab.id
                    ? 'bg-white text-slate-900 shadow-sm'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
          <p className="text-xs font-mono text-slate-500">
            python3 -m unittest discover -s kaggle_worker/tests -v
          </p>
        </div>

        <div className="border border-slate-200 bg-white rounded-lg overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-slate-200 text-xs font-medium text-slate-500">
                <th className="py-3 px-4">Suíte</th>
                <th className="py-3 px-4">Teste</th>
                <th className="py-3 px-4 w-28">Resultado</th>
                <th className="py-3 px-4">Observação</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-xs">
              {visibleTests.map((t) => (
                <tr key={`${t.suite}.${t.name}`} className="hover:bg-slate-50/70">
                  <td className="py-2.5 px-4 font-mono text-slate-500 whitespace-nowrap">{t.suite}</td>
                  <td className="py-2.5 px-4 font-mono text-slate-900">{t.name}</td>
                  <td
                    className={`py-2.5 px-4 font-medium whitespace-nowrap ${
                      t.status === 'ok' ? 'text-emerald-700' : 'text-amber-700'
                    }`}
                  >
                    {t.status === 'ok' ? 'Aprovado' : 'Pulado'}
                  </td>
                  <td className="py-2.5 px-4 text-slate-600">{t.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
