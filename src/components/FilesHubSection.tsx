import { useState } from 'react';
import { FileExplorerSection } from './FileExplorerSection';
import { VerificationSection } from './VerificationSection';
import { GithubTransferSection } from './GithubTransferSection';
import type { PackageFile } from '../data/packageBundle';

type SubTabId = 'files' | 'verification' | 'github';

interface FilesHubSectionProps {
  files: PackageFile[];
  selectedPath: string;
  onSelectPath: (path: string) => void;
  onDownloadZip: () => void;
}

const SUB_TABS: { id: SubTabId; label: string }[] = [
  { id: 'files', label: 'Explorador de arquivos' },
  { id: 'verification', label: 'Verificação' },
  { id: 'github', label: 'GitHub & ZIP' },
];

export function FilesHubSection({
  files,
  selectedPath,
  onSelectPath,
  onDownloadZip,
}: FilesHubSectionProps) {
  const [subTab, setSubTab] = useState<SubTabId>('files');

  return (
    <div className="space-y-6">
      <div className="inline-flex bg-slate-100 p-1 rounded-md border border-slate-200">
        {SUB_TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setSubTab(t.id)}
            className={`px-3 py-1.5 text-xs font-medium rounded transition-colors cursor-pointer whitespace-nowrap ${
              subTab === t.id
                ? 'bg-white text-[#0f4c5c] border border-slate-200'
                : 'text-slate-600 hover:text-slate-900 border border-transparent'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {subTab === 'files' && (
        <FileExplorerSection
          files={files}
          selectedPath={selectedPath}
          onSelectPath={onSelectPath}
        />
      )}
      {subTab === 'verification' && <VerificationSection />}
      {subTab === 'github' && <GithubTransferSection onDownloadZip={onDownloadZip} />}
    </div>
  );
}
