import { useCallback, useEffect, useState } from 'react';
import { Download } from 'lucide-react';
import { PACKAGE_FILES } from './data/packageBundle';
import { buildPackageZipBlob, triggerDownload } from './utils/zipBuilder';
import { BrainSection } from './components/BrainSection';
import { HealthMonitorSection } from './components/HealthMonitorSection';
import { CommerceSection } from './components/CommerceSection';
import { LiveConsoleSection } from './components/LiveConsoleSection';
import { GoogleEnvsSection } from './components/GoogleEnvsSection';
import { FilesHubSection } from './components/FilesHubSection';
import { BrainChatView } from './components/BrainChatView';
import type { AuthStatus } from './components/AuthGateCard';

type TabId = 'chat' | 'brain' | 'health' | 'commerce' | 'live' | 'envs' | 'files';

const NAV_ITEMS: { id: TabId; label: string }[] = [
  { id: 'chat', label: 'Chat' },
  { id: 'brain', label: 'Cérebro' },
  { id: 'health', label: 'Saúde' },
  { id: 'commerce', label: 'Comercial' },
  { id: 'live', label: 'Execução' },
  { id: 'envs', label: 'Ambientes' },
  { id: 'files', label: 'Arquivos' },
];

export default function App() {
  const [activeTab, setActiveTab] = useState<TabId>('chat');
  const [selectedPath, setSelectedPath] = useState<string>('kaggle_worker/README.md');

  // Admin session token held strictly in JS/React memory (never localStorage or sessionStorage).
  const [adminToken, setAdminToken] = useState<string | null>(null);
  const [authStatus, setAuthStatus] = useState<AuthStatus | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [healthUnackCount, setHealthUnackCount] = useState(0);

  const checkAuthStatus = useCallback(async (tokenOverride?: string | null) => {
    const active = tokenOverride === undefined ? adminToken : tokenOverride;
    try {
      const headers: Record<string, string> = {};
      if (active) headers.Authorization = `Bearer ${active}`;
      const res = await fetch('/api/auth/status', { headers });
      if (res.ok) {
        const data = (await res.json()) as AuthStatus;
        setAuthStatus(data);
        if (!data.authenticated && active) {
          setAdminToken(null);
        }
      }
    } catch {
      // Keep clean state offline.
    } finally {
      setAuthLoading(false);
    }
  }, [adminToken]);

  useEffect(() => {
    void checkAuthStatus();
  }, [checkAuthStatus]);

  const handleAuthenticated = useCallback((token: string, nextStatus: AuthStatus) => {
    setAdminToken(token);
    setAuthStatus(nextStatus);
    setAuthLoading(false);
  }, []);

  const handleUnauthorized = useCallback(() => {
    setAdminToken(null);
    void checkAuthStatus(null);
  }, [checkAuthStatus]);

  const handleLogout = useCallback(() => {
    const headers: Record<string, string> = { 'X-Requested-With': 'eda-console' };
    if (adminToken) headers.Authorization = `Bearer ${adminToken}`;
    void fetch('/api/auth/logout', { method: 'POST', headers }).finally(() => {
      setAdminToken(null);
      void checkAuthStatus(null);
    });
  }, [adminToken, checkAuthStatus]);

  const handleDownloadZip = () => {
    const blob = buildPackageZipBlob(PACKAGE_FILES);
    triggerDownload(blob, 'kaggle_worker_package.zip');
  };

  return (
    <div className="min-h-screen bg-[#f8fafc] text-slate-900 flex flex-col">
      <header className="sticky top-0 z-20 bg-white border-b border-slate-200">
        <div className="max-w-[1360px] mx-auto px-4 sm:px-6 h-14 sm:h-16 flex items-center justify-between gap-4 sm:gap-8">
          <a
            href="#top"
            onClick={(e) => {
              e.preventDefault();
              setActiveTab('chat');
            }}
            className="text-sm sm:text-base font-semibold tracking-tight text-slate-900 whitespace-nowrap shrink-0"
          >
            Empresa Digital Autônoma
          </a>

          <nav aria-label="Navegação principal" className="hidden md:flex items-center gap-5">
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
                {item.id === 'health' && healthUnackCount > 0
                  ? `${item.label} (${healthUnackCount})`
                  : item.label}
              </button>
            ))}
          </nav>

          <button
            type="button"
            onClick={handleDownloadZip}
            className="inline-flex items-center gap-1.5 min-h-[40px] px-3 sm:px-4 py-2 text-xs font-medium text-white bg-[#0f4c5c] rounded-md hover:bg-[#0a3642] transition-colors whitespace-nowrap shrink-0 cursor-pointer"
          >
            <Download className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">Baixar ZIP</span>
            <span className="sm:hidden">ZIP</span>
          </button>
        </div>

        <nav
          aria-label="Navegação mobile"
          className="md:hidden border-t border-slate-100 px-3 py-1.5 flex items-center gap-1.5 overflow-x-auto"
        >
          {NAV_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setActiveTab(item.id)}
              className={`min-h-[44px] px-3.5 text-xs font-medium rounded-md whitespace-nowrap shrink-0 cursor-pointer ${
                activeTab === item.id
                  ? 'bg-[#0f4c5c] text-white'
                  : 'text-slate-600 hover:bg-slate-100'
              }`}
            >
              {item.id === 'health' && healthUnackCount > 0
                ? `${item.label} (${healthUnackCount})`
                : item.label}
            </button>
          ))}
        </nav>
      </header>

      <main className="flex-1 max-w-[1360px] w-full mx-auto px-4 sm:px-6 py-5 sm:py-8">
        {activeTab === 'chat' && (
          <BrainChatView
            adminToken={adminToken}
            authStatus={authStatus}
            authLoading={authLoading}
            onAuthenticated={handleAuthenticated}
            onUnauthorized={handleUnauthorized}
            onLogout={handleLogout}
          />
        )}
        {activeTab === 'brain' && (
          <BrainSection
            adminToken={adminToken}
            authStatus={authStatus}
            authLoading={authLoading}
            onAuthenticated={handleAuthenticated}
            onUnauthorized={handleUnauthorized}
            onLogout={handleLogout}
          />
        )}
        {activeTab === 'health' && (
          <HealthMonitorSection
            adminToken={adminToken}
            authStatus={authStatus}
            authLoading={authLoading}
            onAuthenticated={handleAuthenticated}
            onUnauthorized={handleUnauthorized}
            onUnackCountChange={setHealthUnackCount}
          />
        )}
        {activeTab === 'commerce' && (
          <CommerceSection
            adminToken={adminToken}
            authStatus={authStatus}
            authLoading={authLoading}
            onAuthenticated={handleAuthenticated}
            onUnauthorized={handleUnauthorized}
            onLogout={handleLogout}
          />
        )}
        {activeTab === 'live' && (
          <LiveConsoleSection
            adminToken={adminToken}
            authStatus={authStatus}
            authLoading={authLoading}
            onAuthenticated={handleAuthenticated}
            onUnauthorized={handleUnauthorized}
            onLogout={handleLogout}
          />
        )}
        {activeTab === 'envs' && <GoogleEnvsSection />}
        {activeTab === 'files' && (
          <FilesHubSection
            files={PACKAGE_FILES}
            selectedPath={selectedPath}
            onSelectPath={setSelectedPath}
            onDownloadZip={handleDownloadZip}
          />
        )}
      </main>

      <footer className="border-t border-slate-200 bg-white">
        <div className="max-w-[1360px] mx-auto px-6 py-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 text-xs text-slate-500">
          <span>Empresa Digital Autônoma · OpenCode + Qwen3-1.7B (local) · Kaggle Worker</span>
          <span className="tabular-nums">
            {PACKAGE_FILES.length} arquivos no pacote · Gates W05/W06/W07 bloqueados
          </span>
        </div>
      </footer>
    </div>
  );
}
