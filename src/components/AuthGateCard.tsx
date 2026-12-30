import { useState } from 'react';
import { Lock } from 'lucide-react';

export interface AuthStatus {
  configured: boolean;
  mode: 'env' | 'unconfigured' | 'claimed' | 'unclaimed';
  setupEnabled?: boolean;
  authenticated: boolean;
  role: 'admin' | null;
}

interface AuthGateCardProps {
  authStatus: AuthStatus | null;
  loading: boolean;
  contextTitle?: string;
  onAuthenticated: (token: string, nextStatus: AuthStatus) => void;
}

export function AuthGateCard({
  authStatus,
  loading,
  contextTitle = 'Entrar no console da Empresa Digital Autônoma',
  onAuthenticated,
}: AuthGateCardProps) {
  const [passwordInput, setPasswordInput] = useState('');
  const [passwordConfirm, setPasswordConfirm] = useState('');
  const [authBusy, setAuthBusy] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);

  if (loading) {
    return (
      <div className="bg-white border border-slate-200 rounded-md p-8 text-sm text-slate-600">
        Verificando sessão administrativa...
      </div>
    );
  }

  if (authStatus?.mode === 'unconfigured') {
    return (
      <div className="max-w-lg mx-auto py-8">
        <div className="bg-white border border-slate-200 rounded-md p-8 space-y-4">
          <div className="flex items-center gap-2 text-xs font-medium text-amber-800">
            <Lock className="w-3.5 h-3.5" />
            <span>Console administrativo bloqueado em produção</span>
          </div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-900">
            CONSOLE_ADMIN_PASSWORD não configurada
          </h1>
          <p className="text-xs leading-relaxed text-slate-600">
            Por segurança, o cadastro público inicial está desabilitado em produção e não existe
            senha padrão. Defina a variável <span className="font-mono">CONSOLE_ADMIN_PASSWORD</span>{' '}
            (separada dos tokens de OpenCode e Worker) nas configurações do servidor para habilitar
            o login administrativo.
          </p>
          <p className="text-xs text-slate-500 pt-2 border-t border-slate-100 leading-relaxed">
            As seis rotas oficiais do Worker (<span className="font-mono">/v1/worker/*</span>)
            permanecem isoladas e autenticadas apenas por{' '}
            <span className="font-mono">KW_GATEWAY_WORKER_TOKEN</span>.
          </p>
        </div>
      </div>
    );
  }

  const isSetup = authStatus?.mode === 'unclaimed' && authStatus.setupEnabled !== false;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthError(null);
    if (passwordInput.length < (isSetup ? 12 : 1)) {
      setAuthError(
        isSetup
          ? 'A senha administrativa inicial deve ter ao menos 12 caracteres.'
          : 'Informe a senha administrativa.',
      );
      return;
    }
    if (isSetup && passwordInput !== passwordConfirm) {
      setAuthError('As senhas não coincidem.');
      return;
    }

    setAuthBusy(true);
    try {
      const endpoint = isSetup ? '/api/auth/setup' : '/api/auth/login';
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Requested-With': 'eda-console',
        },
        body: JSON.stringify({ password: passwordInput }),
      });
      const json = await res.json();
      if (!res.ok || !json.token) {
        setAuthError(json.reason || 'Falha na autenticação.');
        return;
      }
      setPasswordInput('');
      setPasswordConfirm('');
      onAuthenticated(String(json.token), {
        configured: true,
        mode: json.mode || (isSetup ? 'claimed' : 'env'),
        authenticated: true,
        role: 'admin',
      });
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : 'Erro ao autenticar.');
    } finally {
      setAuthBusy(false);
    }
  };

  return (
    <div className="max-w-lg mx-auto py-8">
      <div className="bg-white border border-slate-200 rounded-md p-8 space-y-6">
        <div className="space-y-2">
          <div className="flex items-center gap-2 text-xs font-medium text-slate-500">
            <Lock className="w-3.5 h-3.5" />
            <span>Acesso administrativo protegido · Papel separado do Worker</span>
          </div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-900">
            {isSetup ? 'Definir senha administrativa inicial' : contextTitle}
          </h1>
          <p className="text-xs leading-relaxed text-slate-600">
            {isSetup
              ? 'Ambiente de desenvolvimento controlado: CONSOLE_ADMIN_PASSWORD não está definida. Crie uma senha local (mínimo 12 caracteres) para proteger as rotas /api/brain/*, /api/commerce/* e /api/gateway/*.'
              : 'As áreas de Cérebro, Comercial e Execução exigem sessão administrativa autenticada, separada das credenciais do Worker e do OpenCode.'}
          </p>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
          <label className="block space-y-1.5">
            <span className="text-xs font-medium text-slate-700">
              {isSetup ? 'Nova senha administrativa (mín. 12 caracteres)' : 'Senha administrativa'}
            </span>
            <input
              type="password"
              autoComplete={isSetup ? 'new-password' : 'current-password'}
              value={passwordInput}
              onChange={(e) => setPasswordInput(e.target.value)}
              className="w-full px-3 py-2 text-sm border border-slate-200 rounded-md bg-white text-slate-900 focus:outline-none focus:ring-2 focus:ring-[#0f4c5c]/30 focus:border-[#0f4c5c]"
              required
            />
          </label>

          {isSetup && (
            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-slate-700">Confirmar senha</span>
              <input
                type="password"
                autoComplete="new-password"
                value={passwordConfirm}
                onChange={(e) => setPasswordConfirm(e.target.value)}
                className="w-full px-3 py-2 text-sm border border-slate-200 rounded-md bg-white text-slate-900 focus:outline-none focus:ring-2 focus:ring-[#0f4c5c]/30 focus:border-[#0f4c5c]"
                required
              />
            </label>
          )}

          {authError && (
            <p className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-md p-3">
              {authError}
            </p>
          )}

          <button
            type="submit"
            disabled={authBusy}
            className="w-full px-4 py-2 text-xs font-medium text-white bg-[#0f4c5c] rounded-md hover:bg-[#0a3642] disabled:opacity-50 transition-colors cursor-pointer"
          >
            {authBusy ? 'Validando...' : isSetup ? 'Salvar e abrir console' : 'Entrar'}
          </button>
        </form>

        <p className="text-xs text-slate-500 pt-2 border-t border-slate-100 leading-relaxed">
          O token de sessão permanece apenas na memória desta aba (nunca em localStorage ou
          sessionStorage). Tokens de provedores e redes nunca são expostos ao navegador.
        </p>
      </div>
    </div>
  );
}
