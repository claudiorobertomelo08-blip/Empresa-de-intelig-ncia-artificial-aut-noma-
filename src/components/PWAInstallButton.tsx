import { useEffect, useState } from 'react';
import { Download, Share2, X } from 'lucide-react';

interface BeforeInstallPromptEvent extends Event {
  readonly platforms: string[];
  readonly userChoice: Promise<{ outcome: 'accepted' | 'dismissed'; platform: string }>;
  prompt: () => Promise<void>;
}

export function PWAInstallButton() {
  const [deferredPrompt, setDeferredPrompt] = useState<BeforeInstallPromptEvent | null>(null);
  const [isInstalled, setIsInstalled] = useState(false);
  const [showIosGuide, setShowIosGuide] = useState(false);
  const [showGenericGuide, setShowGenericGuide] = useState(false);

  const isIos =
    typeof navigator !== 'undefined' &&
    /iPad|iPhone|iPod/.test(navigator.userAgent) &&
    !(window as unknown as { MSStream?: unknown }).MSStream;

  useEffect(() => {
    const standalone =
      window.matchMedia?.('(display-mode: standalone)').matches ||
      (window.navigator as unknown as { standalone?: boolean }).standalone === true;
    if (standalone) {
      setIsInstalled(true);
      return;
    }

    const handleBeforeInstall = (e: Event) => {
      e.preventDefault();
      setDeferredPrompt(e as BeforeInstallPromptEvent);
    };

    const handleAppInstalled = () => {
      setIsInstalled(true);
      setDeferredPrompt(null);
      setShowIosGuide(false);
      setShowGenericGuide(false);
    };

    window.addEventListener('beforeinstallprompt', handleBeforeInstall);
    window.addEventListener('appinstalled', handleAppInstalled);
    return () => {
      window.removeEventListener('beforeinstallprompt', handleBeforeInstall);
      window.removeEventListener('appinstalled', handleAppInstalled);
    };
  }, []);

  if (isInstalled) {
    return null;
  }

  const handleInstallClick = async () => {
    if (deferredPrompt) {
      await deferredPrompt.prompt();
      const { outcome } = await deferredPrompt.userChoice;
      if (outcome === 'accepted') {
        setIsInstalled(true);
      }
      setDeferredPrompt(null);
      return;
    }
    if (isIos) {
      setShowIosGuide((prev) => !prev);
      setShowGenericGuide(false);
      return;
    }
    setShowGenericGuide((prev) => !prev);
    setShowIosGuide(false);
  };

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => void handleInstallClick()}
        className="inline-flex items-center justify-center gap-2 min-h-[44px] px-3.5 py-2 text-xs font-medium text-[#0f4c5c] bg-white border border-[#0f4c5c]/30 rounded-md hover:bg-slate-50 active:bg-slate-100 transition-colors cursor-pointer whitespace-nowrap"
        aria-label="Instalar aplicativo no celular"
      >
        {isIos ? <Share2 className="w-4 h-4 shrink-0" /> : <Download className="w-4 h-4 shrink-0" />}
        <span>Instalar app</span>
      </button>

      {showIosGuide && (
        <div
          role="dialog"
          aria-label="Como instalar no iPhone ou iPad"
          className="fixed inset-x-4 bottom-4 sm:absolute sm:inset-x-auto sm:right-0 sm:bottom-auto sm:top-full sm:mt-2 sm:w-72 z-40 bg-white border border-slate-200 rounded-md shadow-lg p-4 space-y-2 text-xs text-slate-700"
        >
          <div className="flex items-start justify-between gap-2">
            <p className="font-semibold text-slate-900">Adicionar à tela inicial</p>
            <button
              type="button"
              onClick={() => setShowIosGuide(false)}
              className="p-1 text-slate-500 hover:text-slate-900 cursor-pointer"
              aria-label="Fechar instruções"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
          <ol className="list-decimal list-inside space-y-1 text-slate-600 leading-relaxed">
            <li>Toque no ícone Compartilhar do Safari.</li>
            <li>Escolha &ldquo;Adicionar à Tela de Início&rdquo;.</li>
            <li>Confirme em &ldquo;Adicionar&rdquo;.</li>
          </ol>
        </div>
      )}

      {showGenericGuide && (
        <div
          role="dialog"
          aria-label="Como instalar no Android"
          className="fixed inset-x-4 bottom-4 sm:absolute sm:inset-x-auto sm:right-0 sm:bottom-auto sm:top-full sm:mt-2 sm:w-72 z-40 bg-white border border-slate-200 rounded-md shadow-lg p-4 space-y-2 text-xs text-slate-700"
        >
          <div className="flex items-start justify-between gap-2">
            <p className="font-semibold text-slate-900">Instalar no Android (Chrome)</p>
            <button
              type="button"
              onClick={() => setShowGenericGuide(false)}
              className="p-1 text-slate-500 hover:text-slate-900 cursor-pointer"
              aria-label="Fechar instruções"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
          <ol className="list-decimal list-inside space-y-1 text-slate-600 leading-relaxed">
            <li>Abra este endereço no Chrome pelo celular.</li>
            <li>Toque no menu (três pontos) no canto superior.</li>
            <li>Toque em &ldquo;Instalar aplicativo&rdquo; ou &ldquo;Adicionar à tela inicial&rdquo;.</li>
          </ol>
          <p className="text-[11px] text-slate-500 pt-1 border-t border-slate-100">
            O botão automático aparece quando o site é aberto em HTTPS fora de iframe.
          </p>
        </div>
      )}
    </div>
  );
}
