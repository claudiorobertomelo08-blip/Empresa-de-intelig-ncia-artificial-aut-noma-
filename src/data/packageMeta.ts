export interface TestRecord {
  suite: string;
  name: string;
  status: 'ok' | 'skipped';
  note: string;
}

export const NOTION_URL = 'https://app.notion.com/p/442e4cae41fb81bd8e5cd919f77536d5';

export const STATIC_TEST_SUMMARY = {
  pythonVersion: 'Python 3.11.2',
  durationSeconds: '0.052s',
  total: 23,
  passed: 19,
  skipped: 4,
  failed: 0,
  bashSyntaxCheck: 'OK (3 scripts)',
  jsonValidation: 'OK (worker.config.json, allowlist.policy.json, kaggle_worker_base.ipynb)',
  notebookCellCompile: 'OK (todas as células Python compiladas)',
  astSecurityAudit: 'OK (zero eval/exec/compile/__import__/subprocess/os.system/popen/shell=True/pickle/marshal em src/kaggle_worker/)',
};

export const TEST_RECORDS: TestRecord[] = [
  { suite: 'test_allowlist_executor', name: 'test_allowed_actions_execute', status: 'ok', note: 'Click, type_text, press_key, hotkey e navigate permitidos.' },
  { suite: 'test_allowlist_executor', name: 'test_fail_closed_without_allowed_domains', status: 'ok', note: 'Rejeita navegação quando allowed_domains está vazio.' },
  { suite: 'test_allowlist_executor', name: 'test_policy_mutation_does_not_expand_executor', status: 'ok', note: 'Mutação externa na política não altera o executor em memória.' },
  { suite: 'test_allowlist_executor', name: 'test_rejects_arbitrary_code_and_disallowed_actions', status: 'ok', note: 'Rejeita code/script/command, shell, hosts privados, HTTP e fora da resolução.' },
  { suite: 'test_allowlist_executor', name: 'test_static_ast_no_forbidden_calls_in_worker_package', status: 'ok', note: 'Auditoria AST aprovada em todos os módulos de src/kaggle_worker/.' },
  { suite: 'test_checkpoint_resume', name: 'test_artifact_budget_limits', status: 'ok', note: 'Bloqueia excesso de screenshots/bytes por tarefa.' },
  { suite: 'test_checkpoint_resume', name: 'test_atomic_save_load_and_tamper_detection', status: 'ok', note: 'Escrita atômica, redação automática e falha em hash SHA-256 adulterado.' },
  { suite: 'test_checkpoint_resume', name: 'test_runner_stops_on_blocked_authorization_and_saves_resume_checkpoint', status: 'ok', note: 'Para em login/senha e preserva step_index para retomada.' },
  { suite: 'test_config_and_contracts', name: 'test_default_config_matches_consolidated_architecture', status: 'ok', note: '1920x1080, headed, enable_local_env=false, provedor pago não obrigatório.' },
  { suite: 'test_config_and_contracts', name: 'test_gateway_requires_https_and_rejects_db_url', status: 'ok', note: 'Recusa HTTP puro e URLs de banco; valida dry-run.' },
  { suite: 'test_config_and_contracts', name: 'test_notebook_json_and_python_cells_parse', status: 'ok', note: 'Notebook nbformat v4 válido e todas as células Python compiláveis.' },
  { suite: 'test_config_and_contracts', name: 'test_rejects_enable_local_env_and_direct_postgres', status: 'ok', note: 'ConfigValidationError em enable_local_env=true ou postgresql://.' },
  { suite: 'test_config_and_contracts', name: 'test_requirements_in_contains_exact_direct_pins', status: 'ok', note: 'Confirma gui-agents==0.3.2, playwright==1.66.1 e PyVirtualDisplay==3.0.' },
  { suite: 'test_environment_integration', name: 'test_preflight_runs_without_error', status: 'ok', note: 'Preflight somente leitura executado sem erros.' },
  { suite: 'test_environment_integration', name: 'test_agent_s3_imports_and_version', status: 'skipped', note: 'Aguarda instalação real do requirements.lock no Kaggle.' },
  { suite: 'test_environment_integration', name: 'test_chromium_headed_shares_same_display', status: 'skipped', note: 'Aguarda sessão Linux com Xvfb + Playwright (KW_RUN_INTEGRATION_TESTS=1).' },
  { suite: 'test_environment_integration', name: 'test_xvfb_resolution_and_pyautogui_capture', status: 'skipped', note: 'Aguarda sessão Linux com Xvfb + PyAutoGUI (KW_RUN_INTEGRATION_TESTS=1).' },
  { suite: 'test_safety_and_auth', name: 'test_allows_normal_public_page', status: 'ok', note: 'Página pública comum não gera falso bloqueio.' },
  { suite: 'test_safety_and_auth', name: 'test_detects_login_mfa_captcha_and_expired_session', status: 'ok', note: 'Classifica login, MFA, CAPTCHA, sessão expirada e campo senha como blocked_authorization.' },
  { suite: 'test_safety_and_auth', name: 'test_redacts_tokens_cookies_and_query_params', status: 'ok', note: 'Mascara Bearer, JWT, api_key, cookie e query params sensíveis.' },
  { suite: 'test_safety_and_auth', name: 'test_secret_handle_repr_is_redacted', status: 'ok', note: 'repr()/str() de SecretHandle nunca exibem valores reais.' },
  { suite: 'test_safety_and_auth', name: 'test_untrusted_web_data_never_modifies_permissions', status: 'ok', note: 'Sinaliza tentativa de prompt injection e mantém can_modify_permissions=false.' },
  { suite: 'test_smoke_public_page', name: 'test_navigate_public_example_page', status: 'skipped', note: 'Desabilitado sem autorização de rede (KW_RUN_PUBLIC_SMOKE=1).' },
];

export const IMPLEMENTATION_MATRIX = [
  {
    item: 'Notebook-base com 11 etapas em modo seguro',
    status: 'Implementado',
    scope: 'notebooks/kaggle_worker_base.ipynb (SAFE_PREP_MODE=True por padrão)',
  },
  {
    item: 'Pins diretos em requirements.in e scripts de lockfile',
    status: 'Implementado',
    scope: 'gui-agents==0.3.2, playwright==1.66.1, PyVirtualDisplay==3.0 + TEMPLATE sem hashes falsos',
  },
  {
    item: 'Configuração não secreta e política imutável',
    status: 'Implementado',
    scope: '1920x1080, Chromium headed, limites, allowlist e bloqueio de Postgres direto',
  },
  {
    item: 'Executor restrito, redação e blocked_authorization',
    status: 'Implementado',
    scope: 'Zero exec/eval/shell/subprocess em src/kaggle_worker/ + 19 testes locais aprovados',
  },
  {
    item: 'Checkpoint atômico, SHA-256 e contrato HTTPS do gateway',
    status: 'Implementado',
    scope: 'Escrita temp+fsync+replace, manifesto, cotas e dry-run do gateway',
  },
  {
    item: 'Confirmação dos detalhes finais dos Testes 17–20 no Notion',
    status: 'Pendente',
    scope: 'Página privada inacessível; endpoints, secrets e campos finais aguardam o fundador',
  },
  {
    item: 'Geração e validação real de requirements.lock com hashes',
    status: 'Pendente',
    scope: 'Ambiente atual não tem pip3 nem acesso ao PyPI; executar em Linux compatível',
  },
  {
    item: 'Bootstrap APT, Xvfb 1920x1080, PyAutoGUI e Chromium no Kaggle',
    status: 'Pendente',
    scope: 'Não executado conforme limites da autorização',
  },
  {
    item: 'Import real do Agent S3 e smoke test em página pública',
    status: 'Pendente',
    scope: 'Depende da instalação do lockfile e autorização de rede',
  },
  {
    item: 'Validação de UI-TARS-1.5-7B na GPU do Kaggle',
    status: 'Pendente',
    scope: 'Execução na GPU Kaggle ainda não comprovada (kaggle_gpu_validated=false)',
  },
];

export const INCOMPATIBILITIES = [
  {
    title: 'Acesso à documentação no Notion indisponível',
    detail:
      'Sem conexão autenticada à página privada do Notion. Nenhuma decisão ausente foi inventada; parâmetros específicos usam placeholders CONFIGURE_*.',
  },
  {
    title: 'Compatibilidade de playwright==1.66.1 e gui-agents==0.3.2 não verificada',
    detail:
      'Ambiente isolado sem pip3 ou acesso ao PyPI. Ao rodar scripts/generate_lock.sh em Linux compatível com o Kaggle, confirme existência da versão exata e ausência de conflitos transitivos.',
  },
  {
    title: 'Parser de saída real do Agent S3 ainda pendente',
    detail:
      'agent_s3_adapter.py valida versão, imports e flags (enable_local_env=false), mas a tradução do formato exato de resposta do gui-agents==0.3.2 requer inspeção do pacote instalado.',
  },
  {
    title: 'Separação entre bootstrap do notebook e runtime em src/',
    detail:
      'O notebook usa subprocess.run apenas para scripts fixos de instalação (APT, verify_lock.sh, pip, playwright install). Todos os módulos em src/kaggle_worker/ não importam subprocess.',
  },
];

export const DIRECTORY_TREE = `kaggle_worker/
├── README.md
├── requirements.in
├── requirements.lock.TEMPLATE
├── config/
│   ├── allowlist.policy.json
│   └── worker.config.json
├── docs/
│   ├── 01_INICIALIZACAO_NOTEBOOK.md
│   ├── 02_DEPENDENCIAS_E_VERSOES.md
│   ├── 03_CONFIGURACAO_NAO_SECRETA.md
│   ├── 04_SECRETS_FUTUROS.md
│   ├── 05_CHECKPOINT_E_RETOMADA.md
│   ├── 06_LIMITACOES_E_CRITERIOS_ACEITE.md
│   └── 07_TRANSFERENCIA_GITHUB.md
├── notebooks/
│   └── kaggle_worker_base.ipynb
├── scripts/
│   ├── generate_lock.sh
│   ├── install_system_deps.sh
│   └── verify_lock.sh
├── src/
│   └── kaggle_worker/
│       ├── __init__.py
│       ├── agent_s3_adapter.py
│       ├── allowlist_executor.py
│       ├── browser.py
│       ├── checkpoint.py
│       ├── config.py
│       ├── display.py
│       ├── gateway_client.py
│       ├── model_endpoints.py
│       ├── preflight.py
│       ├── safety.py
│       ├── secrets_loader.py
│       └── worker_runner.py
└── tests/
    ├── test_allowlist_executor.py
    ├── test_checkpoint_resume.py
    ├── test_config_and_contracts.py
    ├── test_environment_integration.py
    ├── test_safety_and_auth.py
    └── test_smoke_public_page.py`;

export const ACCEPTANCE_CRITERIA = [
  'Fundador confirma detalhes pendentes dos Testes 17–20 (Notion).',
  'requirements.lock gerado com hashes SHA-256 e validado com verify_lock.sh + dry-run pip.',
  'Preflight aprovado na sessão Kaggle (ready_for_runtime=True).',
  'Xvfb e PyAutoGUI capturam exatamente 1920×1080.',
  'Chromium headed abre no mesmo DISPLAY do Xvfb com contexto efêmero.',
  'gui-agents==0.3.2 importa sem --enable_local_env.',
  'Modelo principal e grounding respondem ou interrompem com dependency_unavailable.',
  'Allowlist aprova ações válidas e rejeita código arbitrário, hosts privados e domínios não listados.',
  'Login, MFA, CAPTCHA e sessão expirada param imediatamente como blocked_authorization.',
  'Smoke test controlado em https://example.com concluído com manifesto SHA-256.',
  'Checkpoint salvo atomicamente e retomado em nova sessão via gateway HTTPS.',
];
