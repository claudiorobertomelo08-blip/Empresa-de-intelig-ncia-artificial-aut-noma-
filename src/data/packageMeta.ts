export interface TestRecord {
  suite: string;
  name: string;
  status: 'ok' | 'skipped';
  note: string;
}

export const NOTION_URL = 'https://app.notion.com/p/442e4cae41fb81bd8e5cd919f77536d5';

export const STATIC_TEST_SUMMARY = {
  pythonVersion: 'Python 3.11.2',
  durationSeconds: '0.139s',
  total: 46,
  passed: 40,
  skipped: 6,
  failed: 0,
  bashSyntaxCheck: 'OK (3 scripts)',
  jsonValidation: 'OK (worker.config.json, allowlist.policy.json, kaggle_worker_base.ipynb)',
  notebookCellCompile: 'OK (todas as células Python compiladas)',
  astSecurityAudit: 'OK (zero eval/exec/compile/__import__/subprocess/os.system/popen/shell=True/pickle/marshal em src/kaggle_worker/)',
};

export const TEST_RECORDS: TestRecord[] = [
  { suite: 'test_allowlist_executor', name: 'test_agent_s3_factory_and_observation_loop_with_png_bytes', status: 'ok', note: 'Mock unitário validando from_installed_sdk, bytes PNG reais, AST segura, feedback e close().' },
  { suite: 'test_allowlist_executor', name: 'test_agent_s3_rejects_missing_png_without_falling_back_to_ref', status: 'ok', note: 'Garante que screenshot_bytes=None falha com ScreenshotValidationError sem enviar screenshot_ref.' },
  { suite: 'test_allowlist_executor', name: 'test_agent_s3_rejects_raw_code_and_handles_model_unavailable', status: 'ok', note: 'Rejeita código bruto e trata erro de modelo indisponível.' },
  { suite: 'test_allowlist_executor', name: 'test_authorized_actions_execute', status: 'ok', note: 'screenshot, click, scroll, press_key, type_text (com field_id) e wait.' },
  { suite: 'test_allowlist_executor', name: 'test_build_agent_s3_adapter_from_config_wiring_and_fail_closed', status: 'ok', note: 'Valida ligação config -> endpoints -> secrets_loader -> from_installed_sdk e fail-closed em placeholder.' },
  { suite: 'test_allowlist_executor', name: 'test_double_click_requires_explicit_authorization', status: 'ok', note: 'Bloqueia double_click sem autorização explícita e aceita quando autorizado.' },
  { suite: 'test_allowlist_executor', name: 'test_exact_seven_allowed_actions', status: 'ok', note: 'Allowlist contém estritamente as 7 ações do protótipo.' },
  { suite: 'test_allowlist_executor', name: 'test_mutating_action_error_raises_uncertain_effect', status: 'ok', note: 'Falha após despacho mutável gera UncertainActionEffectError.' },
  { suite: 'test_allowlist_executor', name: 'test_policy_mutation_does_not_expand_executor', status: 'ok', note: 'Mutação externa não reintroduz ações removidas.' },
  { suite: 'test_allowlist_executor', name: 'test_rejects_oversized_snippet_and_nested_forbidden_keys', status: 'ok', note: 'Aplica max_raw_action_chars e rejeita code/script/command aninhados em params.' },
  { suite: 'test_allowlist_executor', name: 'test_rejects_removed_actions_unauthorized_fields_and_code', status: 'ok', note: 'Rejeita right_click, move_to, drag_and_drop, hotkey, navigate, campos não autorizados e código.' },
  { suite: 'test_allowlist_executor', name: 'test_rejects_unsafe_or_removed_pyautogui_snippets', status: 'ok', note: 'Auditoria AST ampliada: aliases, from-import, encadeamento, bool, bounds, kwargs extras, lambda, walrus, f-string e multiline.' },
  { suite: 'test_allowlist_executor', name: 'test_static_ast_no_forbidden_calls_in_worker_package', status: 'ok', note: 'Auditoria AST aprovada em todos os módulos de src/kaggle_worker/.' },
  { suite: 'test_allowlist_executor', name: 'test_translate_upstream_pyautogui_snippets_safely_without_exec', status: 'ok', note: 'Traduz click, doubleClick, scroll, write, press, time.sleep e sentinelas exatos sem exec/eval.' },
  { suite: 'test_allowlist_executor', name: 'test_validate_page_url_enforces_domain_rules', status: 'ok', note: 'Validação de domínio HTTPS fora da allowlist de ações do modelo.' },
  { suite: 'test_allowlist_executor', name: 'test_validate_png_screenshot_bytes_strict', status: 'ok', note: 'Exige assinatura PNG, cabeçalho IHDR, dimensões > 0, chunk IEND e teto de bytes.' },
  { suite: 'test_checkpoint_resume', name: 'test_artifact_budget_limits', status: 'ok', note: 'Bloqueia excesso de screenshots/bytes por tarefa.' },
  { suite: 'test_checkpoint_resume', name: 'test_atomic_save_load_tamper_and_stale_attempt_overwrite_rejected', status: 'ok', note: 'Gravação atômica, bloqueio de overwrite por attempt/generation antigos e SHA-256.' },
  { suite: 'test_checkpoint_resume', name: 'test_cancel_requested_releases_saves_checkpoint_and_closes_adapter', status: 'ok', note: 'Cancelamento controlado salva checkpoint, libera lease e fecha adaptador.' },
  { suite: 'test_checkpoint_resume', name: 'test_full_orchestration_structural_wiring_simulated_done_only', status: 'ok', note: 'Integração estrutural SIMULADA (DONE apenas): conecta os 8 componentes na mesma HeadedChromiumSession, zero ações mutáveis, validações PlaywrightActionBackend (clicks, teclas, DISPLAY, scroll, screenshot) e teardown limpo.' },
  { suite: 'test_checkpoint_resume', name: 'test_idempotency_skips_already_executed_step_on_resume', status: 'ok', note: 'Passo já registrado com idempotency_key não é reexecutado na retomada.' },
  { suite: 'test_checkpoint_resume', name: 'test_missing_or_invalid_screenshot_stops_task_without_calling_predict', status: 'ok', note: 'None, ref textual, bytes corrompidos ou erro de captura encerram com screenshot_capture_invalid sem chamar predict().' },
  { suite: 'test_checkpoint_resume', name: 'test_runner_stops_on_blocked_authorization_with_full_contract', status: 'ok', note: 'Para em login/senha preservando os 6 campos de contrato.' },
  { suite: 'test_checkpoint_resume', name: 'test_stale_lease_rejected_by_identity_and_runner', status: 'ok', note: 'Rejeita lease_generation/lease_id antigos antes de executar.' },
  { suite: 'test_checkpoint_resume', name: 'test_uncertain_mutating_effect_classified_as_needs_reconciliation', status: 'ok', note: 'Efeito incerto classifica needs_reconciliation e exige reconciliação na retomada.' },
  { suite: 'test_config_and_contracts', name: 'test_allowlist_policy_loads_only_seven_actions', status: 'ok', note: 'Carregador fail-closed aceita somente as 7 ações aprovadas.' },
  { suite: 'test_config_and_contracts', name: 'test_contract_fields_present_in_all_gateway_calls', status: 'ok', note: 'task_id, workflow_id, idempotency_key, attempt, lease_id e lease_generation em todas as rotas.' },
  { suite: 'test_config_and_contracts', name: 'test_default_config_matches_consolidated_architecture', status: 'ok', note: '1920x1080, headed, enable_local_env=false, Python 3.11/3.12.' },
  { suite: 'test_config_and_contracts', name: 'test_exact_six_official_gateway_routes', status: 'ok', note: 'Confirma exatamente POST /v1/worker/{claim,heartbeat,checkpoint,complete,fail,release}.' },
  { suite: 'test_config_and_contracts', name: 'test_gateway_requires_https_and_exact_endpoints', status: 'ok', note: 'Recusa HTTP puro e qualquer rota fora do contrato oficial.' },
  { suite: 'test_config_and_contracts', name: 'test_notebook_json_and_python_cells_parse', status: 'ok', note: 'Notebook nbformat v4 válido, células compiláveis e run_task() ligado com PlaywrightActionBackend.' },
  { suite: 'test_config_and_contracts', name: 'test_python_version_policy_matrix', status: 'ok', note: '3.11 preferencial, 3.12 aceito; 3.9, 3.10, 3.13 e 3.14 rejeitados.' },
  { suite: 'test_config_and_contracts', name: 'test_rejects_enable_local_env_and_direct_postgres', status: 'ok', note: 'ConfigValidationError em enable_local_env=true ou postgresql://.' },
  { suite: 'test_config_and_contracts', name: 'test_requirements_in_contains_exact_direct_pins', status: 'ok', note: 'Confirma gui-agents==0.3.2, playwright==1.66.1 e PyVirtualDisplay==3.0.' },
  { suite: 'test_environment_integration', name: 'test_agent_s3_imports_and_version', status: 'skipped', note: 'Aguarda instalação real do requirements.lock no Kaggle.' },
  { suite: 'test_environment_integration', name: 'test_chromium_headed_shares_same_display', status: 'skipped', note: 'Aguarda sessão Linux com Xvfb + Playwright (KW_RUN_INTEGRATION_TESTS=1).' },
  { suite: 'test_environment_integration', name: 'test_preflight_runs_without_error', status: 'ok', note: 'Preflight verifica python_accepted e python_preferred.' },
  { suite: 'test_environment_integration', name: 'test_real_agent_s3_sdk_end_to_end_pipeline', status: 'skipped', note: 'PENDENTE (ZERO mocks): exige KW_RUN_REAL_SDK_TEST=1 com SDK 0.3.2, endpoints separados, credenciais e GPU.' },
  { suite: 'test_environment_integration', name: 'test_real_browser_orchestration_without_mutating_actions', status: 'skipped', note: 'PENDENTE (ambiente Linux): Xvfb + Chromium + PlaywrightActionBackend com DONE simulado (KW_RUN_INTEGRATION_TESTS=1).' },
  { suite: 'test_environment_integration', name: 'test_xvfb_resolution_and_pyautogui_capture', status: 'skipped', note: 'Aguarda sessão Linux com Xvfb + PyAutoGUI (KW_RUN_INTEGRATION_TESTS=1).' },
  { suite: 'test_safety_and_auth', name: 'test_allows_normal_public_page', status: 'ok', note: 'Página pública comum não gera falso bloqueio.' },
  { suite: 'test_safety_and_auth', name: 'test_detects_login_mfa_captcha_and_expired_session', status: 'ok', note: 'Classifica login, MFA, CAPTCHA, sessão expirada e campo senha como blocked_authorization.' },
  { suite: 'test_safety_and_auth', name: 'test_redacts_tokens_cookies_and_query_params', status: 'ok', note: 'Mascara Bearer, JWT, api_key, cookie e query params sensíveis.' },
  { suite: 'test_safety_and_auth', name: 'test_secret_handle_repr_is_redacted', status: 'ok', note: 'repr()/str() de SecretHandle nunca exibem valores reais.' },
  { suite: 'test_safety_and_auth', name: 'test_untrusted_web_data_never_modifies_permissions', status: 'ok', note: 'Sinaliza prompt injection e mantém can_modify_permissions=false.' },
  { suite: 'test_smoke_public_page', name: 'test_navigate_public_example_page', status: 'skipped', note: 'Desabilitado sem autorização de rede (KW_RUN_PUBLIC_SMOKE=1).' },
];

export const IMPLEMENTATION_MATRIX = [
  {
    item: '6 rotas oficiais do gateway HTTPS (Teste 18)',
    status: 'Implementado',
    scope: 'POST /v1/worker/{claim,heartbeat,checkpoint,complete,fail,release} — zero rotas extras',
  },
  {
    item: 'Contrato de retomada com 6 campos obrigatórios',
    status: 'Implementado',
    scope: 'task_id, workflow_id, idempotency_key, attempt, lease_id, lease_generation + proteção contra stale lease',
  },
  {
    item: 'Idempotência, needs_reconciliation e retomada limpa',
    status: 'Implementado',
    scope: 'Sem promessa de exactly-once em browser; reconstrução via ResumeContext (reused_live_session=False)',
  },
  {
    item: 'Allowlist restrita às 7 ações do protótipo',
    status: 'Implementado',
    scope: 'screenshot, click, double_click (autorizado), scroll, press_key, type_text (field_id autorizado), wait',
  },
  {
    item: 'Screenshots PNG obrigatórios (sem fallback textual)',
    status: 'Implementado',
    scope: 'capture_screenshot_png_bytes (Playwright/Xvfb) + validate_png_screenshot_bytes (IHDR+IEND+teto); falha com screenshot_capture_invalid',
  },
  {
    item: 'Fábrica real ligada ao notebook e AST endurecida',
    status: 'Implementado',
    scope: 'build_agent_s3_adapter_from_config -> from_installed_sdk -> create_agent_s3_sdk_client; bounds, bool, aliases, max_raw_action_chars',
  },
  {
    item: 'Orquestração completa run_task() na mesma sessão Playwright',
    status: 'Implementado',
    scope: 'PlaywrightActionBackend + HeadedChromiumSession + snapshot_provider + PNG bytes + AgentS3SessionAdapter + AllowlistExecutor + EpisodicWorkerRunner + GatewayClient',
  },
  {
    item: 'Política Python 3.11 preferencial / 3.12 aceito',
    status: 'Implementado',
    scope: 'Preflight, config, notebook, generate_lock.sh, verify_lock.sh e docs rejeitam Python 3.10 e >=3.13',
  },
  {
    item: 'Teste real gui-agents==0.3.2 (sem mocks, sem ações mutáveis)',
    status: 'Pendente',
    scope: 'Preparado em test_real_agent_s3_sdk_end_to_end_pipeline (KW_RUN_REAL_SDK_TEST=1); aguarda Kaggle/endpoints/GPU',
  },
  {
    item: 'Geração e validação real de requirements.lock com hashes',
    status: 'Pendente',
    scope: 'Ambiente atual não tem pip3 nem acesso ao PyPI; gerar em Python 3.11 ou 3.12',
  },
  {
    item: 'Testes reais de Xvfb, PyAutoGUI, Chromium, orquestração DONE e smoke público',
    status: 'Pendente',
    scope: 'Permanecem skipped conforme limites da autorização',
  },
  {
    item: 'Validação de UI-TARS-1.5-7B na GPU do Kaggle',
    status: 'Pendente',
    scope: 'Execução na GPU Kaggle ainda não comprovada (kaggle_gpu_validated=false)',
  },
];

export const INCOMPATIBILITIES = [
  {
    title: 'Testes unitários e estruturais simulados não comprovam SDK real',
    detail:
      'Os 40 testes aprovados validam contratos, segurança e ligação estrutural (DONE simulado) com objetos em memória. Execução real de AgentS3/OSWorldACI permanece pendente em KW_RUN_REAL_SDK_TEST=1.',
  },
  {
    title: 'Compatibilidade de playwright==1.66.1 e gui-agents==0.3.2 não verificada',
    detail:
      'Ambiente isolado sem pip3 ou acesso ao PyPI. Gerar requirements.lock em Linux com Python 3.11 (preferencial) ou 3.12 e confirmar ausência de conflitos.',
  },
  {
    title: 'Ações de navegador sem garantia exactly-once',
    detail:
      'Timeouts ou falhas após despacho de ações mutáveis são classificados como needs_reconciliation para impedir repetição cega.',
  },
  {
    title: 'Sandbox Linux gVisor sem pip, Xvfb, Chromium, GPU ou Secrets',
    detail:
      'Ambiente atual (Linux 4.19.0 gVisor, Python 3.11.2) tem zero pacotes de terceiros e não possui pip, Xvfb, scrot, Chromium, PyAutoGUI nem variáveis KW_*. scripts/install_system_deps.sh agora usa DRY_RUN=1 por padrão (fail-closed).',
  },
  {
    title: 'Política Python bloqueia 3.10 e >=3.13',
    detail:
      'evaluate_python_version, generate_lock.sh e verify_lock.sh aprovam 3.11 (preferencial) e 3.12 (alternativo), bloqueando 3.10 e >=3.13 por compatibilidade com gui-agents==0.3.2.',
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
  'requirements.lock gerado em Python 3.11 ou 3.12 com hashes SHA-256 e validado com verify_lock.sh + dry-run pip.',
  'Preflight aprovado na sessão Kaggle (python_accepted=True, ready_for_runtime=True).',
  'Xvfb e PyAutoGUI capturam exatamente 1920×1080.',
  'Chromium headed abre no mesmo DISPLAY do Xvfb com contexto efêmero.',
  'gui-agents==0.3.2 importa sem --enable_local_env e assinatura de predict é confirmada.',
  'As 6 rotas POST /v1/worker/{claim,heartbeat,checkpoint,complete,fail,release} preservam os 6 campos de contrato.',
  'Leases antigas são rejeitadas e efeitos externos incertos são registrados como needs_reconciliation.',
  'Allowlist aprova somente as 7 ações autorizadas e rejeita right_click, move_to, drag_and_drop, hotkey, navigate e código arbitrário.',
  'Login, MFA, CAPTCHA e sessão expirada param imediatamente como blocked_authorization.',
  'Smoke test controlado em https://example.com concluído com manifesto SHA-256.',
  'Checkpoint salvo atomicamente e retomado em nova sessão sem reutilizar estado vivo anterior.',
];
