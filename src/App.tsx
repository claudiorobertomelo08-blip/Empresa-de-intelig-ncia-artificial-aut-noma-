import { useState } from 'react';
import { Download } from 'lucide-react';
import { PACKAGE_FILES } from './data/packageBundle';
import { buildPackageZipBlob, triggerDownload } from './utils/zipBuilder';
import { OverviewSection } from './components/OverviewSection';
import { FileExplorerSection } from './components/FileExplorerSection';
import { VerificationSection } from './components/VerificationSection';
import { GithubTransferSection } from './components/GithubTransferSection';

type TabId = 'overview' | 'files' | 'verification' | 'github';

const NAV_ITEMS: { id: TabId; label: string }[] = [
  { id: 'overview', label: 'Visão geral' },
  { id: 'files', label: 'Arquivos' },
  { id: 'verification', label: 'Verificação' },
  { id: 'github', label: 'GitHub' },
];

export default function App() {
  const [activeTab, setActiveTab] = useState<TabId>('overview');
  const [selectedPath, setSelectedPath] = useState<string>('kaggle_worker/README.md');

  const handleOpenFiles = (path?: string) => {
    if (path) {
      setSelectedPath(path);
    }
    setActiveTab('files');
  };

  const handleDownloadZip = () => {
    const blob = buildPackageZipBlob(PACKAGE_FILES);
    triggerDownload(blob, 'kaggle_worker_package.zip');
  };

  return (
    <div className="min-h-screen bg-[#f8fafc] text-slate-900 flex flex-col">
      <header className="sticky top-0 z-20 bg-white border-b border-slate-200">
        <div className="max-w-[1360px] mx-auto px-6 h-16 flex items-center justify-between gap-8">
          <a
            href="#top"
            onClick={(e) => {
              e.preventDefault();
              setActiveTab('overview');
            }}
            className="text-base font-semibold tracking-tight text-slate-900 whitespace-nowrap shrink-0"
          >
            Kaggle Worker
          </a>

          <nav aria-label="Navegação principal" className="hidden md:flex items-center gap-6">
            {NAV_ITEMS.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setActiveTab(item.id)}
                className={`text-sm font-medium transition-colors whitespace-nowrap shrink-0 py-1 cursor-pointer border-b-2 ${
                  activeTab === item.id
                    ? 'text-[#0f4c5c] border-[#0f4c5c]'
                    : 'text-slate-600 border-transparent hover:text-slate-900'
                }`}
              >
                {item.label}
              </button>
            ))}
          </nav>

          <button
            type="button"
            onClick={handleDownloadZip}
            className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-[#0f4c5c] rounded-md hover:bg-[#0a3642] transition-colors whitespace-nowrap shrink-0 cursor-pointer"
          >
            <Download className="w-3.5 h-3.5" />
            Baixar pacote ZIP
          </button>
        </div>

        <nav
          aria-label="Navegação mobile"
          className="md:hidden border-t border-slate-100 px-4 py-2 flex items-center gap-2 overflow-x-auto"
        >
          {NAV_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setActiveTab(item.id)}
              className={`px-3 py-1.5 text-xs font-medium rounded-md whitespace-nowrap shrink-0 cursor-pointer ${
                activeTab === item.id
                  ? 'bg-[#0f4c5c] text-white'
                  : 'text-slate-600 hover:bg-slate-100'
              }`}
            >
              {item.label}
            </button>
          ))}
        </nav>
      </header>

      <main className="flex-1 max-w-[1360px] w-full mx-auto px-6 py-8">
        {activeTab === 'overview' && (
          <OverviewSection
            files={PACKAGE_FILES}
            onOpenFiles={handleOpenFiles}
            onOpenVerification={() => setActiveTab('verification')}
            onOpenGithub={() => setActiveTab('github')}
          />
        )}
        {activeTab === 'files' && (
          <FileExplorerSection
            files={PACKAGE_FILES}
            selectedPath={selectedPath}
            onSelectPath={setSelectedPath}
          />
        )}
        {activeTab === 'verification' && <VerificationSection />}
        {activeTab === 'github' && (
          <GithubTransferSection onDownloadZip={handleDownloadZip} />
        )}
      </main>

      <footer className="border-t border-slate-200 bg-white">
        <div className="max-w-[1360px] mx-auto px-6 py-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 text-xs text-slate-500">
          <span>Empresa Digital Autônoma · Pacote de preparação Kaggle Worker</span>
          <span className="tabular-nums">
            {PACKAGE_FILES.length} arquivos · Nenhuma execução externa realizada
          </span>
        </div>
      </footer>
    </div>
  );
}
