import { useEffect, useState } from 'react';
import { WifiOff } from 'lucide-react';

export function OfflineIndicator() {
  const [isOnline, setIsOnline] = useState(
    typeof navigator !== 'undefined' ? navigator.onLine : true,
  );

  useEffect(() => {
    const handleOnline = () => setIsOnline(true);
    const handleOffline = () => setIsOnline(false);

    window.addEventListener('online', handleOnline);
    window.addEventListener('offline', handleOffline);
    return () => {
      window.removeEventListener('online', handleOnline);
      window.removeEventListener('offline', handleOffline);
    };
  }, []);

  if (isOnline) {
    return null;
  }

  return (
    <div
      role="status"
      aria-live="polite"
      className="flex items-center gap-2 px-4 py-2.5 text-xs font-medium text-amber-900 bg-amber-50 border border-amber-200 rounded-md"
    >
      <WifiOff className="w-4 h-4 shrink-0 text-amber-700" />
      <span>
        Sem conexão com a internet. O aplicativo continua acessível, mas novas mensagens só serão
        enviadas quando a conexão voltar.
      </span>
    </div>
  );
}
