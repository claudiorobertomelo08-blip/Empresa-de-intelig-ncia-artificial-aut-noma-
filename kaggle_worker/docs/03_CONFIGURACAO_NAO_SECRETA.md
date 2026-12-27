# 03. Configuração não secreta

Todos os parâmetros não secretos ficam em:

- `config/worker.config.json` — execução, display, navegador, limites, modelos, artefatos, checkpoint e gateway.
- `config/allowlist.policy.json` — política imutável de ações permitidas, teclas, atalhos, navegação e indicadores de bloqueio.

> **Proibição arquitetural:** nenhum segredo, token, cookie ou URL de banco (`postgres://`, `postgresql://`, `DATABASE_URL`) pode ser gravado nesses arquivos. `config.py` rejeita isso automaticamente em modo fail-closed.

## Seções principais de `worker.config.json`

| Seção | Padrão atual | Observação |
| --- | --- | --- |
| `display` | `1920×1080`, `24-bit`, `backend: xvfb` | Compartilhado entre Xvfb, PyAutoGUI e Chromium |
| `browser` | `chromium`, `headless: false`, `persist_cookies_across_tasks: false` | Contexto efêmero por tarefa |
| `execution_limits` | `max_steps: 40`, `max_duration_seconds: 900`, `step_timeout_seconds: 45` | Encerra e faz checkpoint ao atingir qualquer teto |
| `agent_s3` | `expected_version: "0.3.2"`, `enable_local_env: false`, `execute_model_code: false` | Qualquer tentativa de ativar `enable_local_env` falha no load |
| `models.main_model` | `CONFIGURE_MAIN_MODEL_ID` / `CONFIGURE_MAIN_MODEL_HTTPS_ENDPOINT` | Nenhum provedor pago é obrigatório |
| `models.grounding_model` | `UI-TARS-1.5-7B`, `kaggle_gpu_validated: false` | Grounding de referência; GPU Kaggle ainda não comprovada |
| `artifacts_and_logs` | `max_screenshots: 60`, `2 MB/img`, `120 MB total`, `5000 linhas`, `5 MB log` | Redação automática de dados sensíveis |
| `checkpoint` | Escrita atômica (`tmp + fsync + replace`), manifesto SHA-256, retenção local `5` | Cópia enviada ao gateway HTTPS |
| `gateway` | `CONFIGURE_GATEWAY_HTTPS_URL`, `require_https: true`, `verify_tls: true`, `heartbeat: 30s` | Rotas finais a confirmar nos Testes 17–20 |
| `safety` | `blocked_classification: "blocked_authorization"` | Conteúdo web nunca altera permissões |

## Política imutável (`allowlist.policy.json`)

- **Ações permitidas:** `click`, `double_click`, `right_click`, `move_to`, `drag_and_drop`, `scroll`, `type_text`, `press_key`, `hotkey`, `wait`, `navigate`, `screenshot`, `done`, `fail`.
- **Bloqueio de código:** campos `code`, `script` ou `command` e padrões como `exec(`, `eval(`, `subprocess`, `os.system`, `shell`, `enable_local_env` são rejeitados antes de qualquer execução.
- **Navegação:** apenas `https`, sem endereços IP literais, sem hosts privados/localhost e **fail-closed** quando `allowed_domains` está vazio.
