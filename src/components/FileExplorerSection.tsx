import { useMemo, useState } from 'react';
import { Check, Copy, Download, Search } from 'lucide-react';
import type { PackageFile } from '../data/packageBundle';
import { triggerDownload } from '../utils/zipBuilder';

interface FileExplorerSectionProps {
  files: PackageFile[];
  selectedPath: string;
  onSelectPath: (path: string) => void;
}

const CATEGORIES = [
  'Todos',
  'Raiz & Dependências',
  'Configuração',
  'Scripts',
  'Código Python',
  'Notebook',
  'Testes',
  'Documentação',
] as const;

export function FileExplorerSection({
  files,
  selectedPath,
  onSelectPath,
}: FileExplorerSectionProps) {
  const [query, setQuery] = useState('');
  const [activeCategory, setActiveCategory] = useState<(typeof CATEGORIES)[number]>('Todos');
  const [copiedKey, setCopiedKey] = useState<'content' | 'hash' | null>(null);

  const filteredFiles = useMemo(() => {
    const q = query.trim().toLowerCase();
    return files.filter((file) => {
      const catOk = activeCategory === 'Todos' || file.category === activeCategory;
      const queryOk =
        !q ||
        file.path.toLowerCase().includes(q) ||
        file.category.toLowerCase().includes(q);
      return catOk && queryOk;
    });
  }, [files, query, activeCategory]);

  const activeFile = useMemo(() => {
    return (
      files.find((f) => f.path === selectedPath) ||
      filteredFiles[0] ||
      files[0]
    );
  }, [files, filteredFiles, selectedPath]);

  const lines = useMemo(() => {
    if (!activeFile) return [];
    return activeFile.content.split('\n');
  }, [activeFile]);

  const handleCopy = async (text: string, key: 'content' | 'hash') => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey(null), 1600);
    } catch {
      setCopiedKey(null);
    }
  };

  const handleDownloadSingle = () => {
    if (!activeFile) return;
    const blob = new Blob([activeFile.content], { type: 'text/plain;charset=utf-8' });
    triggerDownload(blob, activeFile.name);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="relative w-full lg:w-72">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filtrar por caminho..."
            aria-label="Filtrar arquivos por caminho"
            className="w-full pl-9 pr-3 py-2 text-sm bg-white border border-slate-200 rounded-md text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-[#0f4c5c]/25 focus:border-[#0f4c5c]"
          />
        </div>

        <div className="flex items-center gap-1 overflow-x-auto pb-1 lg:pb-0">
          {CATEGORIES.map((category) => (
            <button
              key={category}
              type="button"
              onClick={() => setActiveCategory(category)}
              className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap shrink-0 cursor-pointer ${
                activeCategory === category
                  ? 'bg-[#0f4c5c] text-white'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-slate-200/70'
              }`}
            >
              {category}
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-[290px_minmax(0,1fr)] border border-slate-200 bg-white rounded-lg overflow-hidden">
        <aside className="border-b lg:border-b-0 lg:border-r border-slate-200 max-h-72 lg:max-h-[680px] overflow-y-auto divide-y divide-slate-100">
          {filteredFiles.length === 0 ? (
            <div className="p-6 text-sm text-slate-500">
              Nenhum arquivo corresponde ao filtro atual.
            </div>
          ) : (
            filteredFiles.map((file) => {
              const isSelected = activeFile?.path === file.path;
              return (
                <button
                  key={file.path}
                  type="button"
                  onClick={() => onSelectPath(file.path)}
                  className={`w-full text-left px-4 py-2.5 transition-colors cursor-pointer block ${
                    isSelected
                      ? 'bg-[#0f4c5c]/8 text-[#0f4c5c]'
                      : 'text-slate-700 hover:bg-slate-50'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-medium truncate">{file.name}</span>
                    <span className="text-[11px] text-slate-400 font-mono tabular-nums shrink-0">
                      {file.lines}L
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-500 font-mono truncate mt-0.5">
                    {file.folder}
                  </p>
                </button>
              );
            })
          )}
        </aside>

        <section className="min-w-0 flex flex-col">
          {activeFile && (
            <>
              <div className="px-5 py-3.5 border-b border-slate-200 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between bg-slate-50/70">
                <div className="min-w-0 space-y-1">
                  <p className="text-sm font-mono font-medium text-slate-900 truncate">
                    {activeFile.path}
                  </p>
                  <p className="text-xs text-slate-500 font-mono tabular-nums flex flex-wrap items-center gap-x-2">
                    <span>{activeFile.category}</span>
                    <span aria-hidden="true">·</span>
                    <span>{activeFile.lines} linhas</span>
                    <span aria-hidden="true">·</span>
                    <span>{activeFile.bytes} bytes</span>
                    <span aria-hidden="true">·</span>
                    <button
                      type="button"
                      onClick={() => handleCopy(activeFile.sha256, 'hash')}
                      className="text-slate-600 hover:text-[#0f4c5c] underline-offset-2 hover:underline cursor-pointer"
                    >
                      {copiedKey === 'hash'
                        ? 'SHA-256 copiado'
                        : `sha256:${activeFile.sha256.slice(0, 10)}`}
                    </button>
                  </p>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() => handleCopy(activeFile.content, 'content')}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-md hover:bg-slate-50 transition-colors whitespace-nowrap shrink-0 cursor-pointer"
                  >
                    {copiedKey === 'content' ? (
                      <>
                        <Check className="w-3.5 h-3.5 text-emerald-700" />
                        Copiado
                      </>
                    ) : (
                      <>
                        <Copy className="w-3.5 h-3.5" />
                        Copiar arquivo
                      </>
                    )}
                  </button>
                  <button
                    type="button"
                    onClick={handleDownloadSingle}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-white bg-[#0f4c5c] rounded-md hover:bg-[#0a3642] transition-colors whitespace-nowrap shrink-0 cursor-pointer"
                  >
                    <Download className="w-3.5 h-3.5" />
                    Baixar
                  </button>
                </div>
              </div>

              <div className="overflow-auto max-h-[612px] bg-white">
                <pre className="text-xs leading-6 py-4 px-0 m-0 font-mono">
                  {lines.map((line, index) => (
                    <div
                      key={index}
                      className="flex hover:bg-slate-50/80 px-4 min-w-max"
                    >
                      <span
                        aria-hidden="true"
                        className="w-10 pr-4 text-right select-none text-slate-400 tabular-nums shrink-0"
                      >
                        {index + 1}
                      </span>
                      <span className="text-slate-800 whitespace-pre">
                        {line || ' '}
                      </span>
                    </div>
                  ))}
                </pre>
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
