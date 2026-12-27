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
| `agent_s3` | `expected_version: "0.3.2"`, `enable_local_env: false`, `execute_model_code: false`, `max_raw_action_chars: 2048` | Bloqueia `enable_local_env`, `exec/eval` e snippets acima do limite |
| `models.main_model` | `CONFIGURE_MAIN_MODEL_ID` / `CONFIGURE_MAIN_MODEL_HTTPS_ENDPOINT` | Nenhum provedor pago é obrigatório; placeholder dispara `dependency_unavailable` |
| `models.grounding_model` | `UI-TARS-1.5-7B`, `kaggle_gpu_validated: false` | Grounding de referência separado do modelo principal; GPU Kaggle ainda não comprovada |
| `artifacts_and_logs` | `max_screenshots: 60`, `2 MB/img`, `120 MB total`, `5000 linhas`, `5 MB log` | Validação estrita de bytes PNG (`IHDR` + `IEND` + teto `max_screenshot_bytes`); ausência/corrupção interrompe com `screenshot_capture_invalid` |
| `checkpoint` | Escrita atômica (`tmp + fsync + replace`), manifesto SHA-256, retenção local `5` | Cópia enviada ao gateway HTTPS |
| `python_policy` | `preferred: "3.11"`, `accepted: ["3.11", "3.12"]` | Rejeita Python 3.10 e >=3.13 (`gui-agents==0.3.2`) |
| `gateway` | `POST /v1/worker/{claim,heartbeat,checkpoint,complete,fail,release}` | Exatamente as 6 rotas oficiais do Teste 18 com os 6 campos de contrato |
| `safety` | `blocked_authorization` e `needs_reconciliation` | Conteúdo web nunca altera permissões |

## Política imutável (`allowlist.policy.json`)

- **Ações permitidas (somente 7):** `screenshot`, `click`, `double_click` (somente quando autorizado), `scroll`, `press_key`, `type_text` (em campo autorizado), `wait`.
- **Ações removidas e bloqueadas:** `right_click`, `move_to`, `drag_and_drop`, `hotkey`, `navigate`.
- **Bloqueio de código:** campos `code`, `script` ou `command` e padrões como `exec(`, `eval(`, `subprocess`, `os.system`, `shell`, `enable_local_env` são rejeitados antes de qualquer execução.
- **Domínios e campos:** URLs são validadas apenas por `validate_page_url` (`https`, sem IP literal, sem host privado e fail-closed sem `allowed_domains`); `type_text` exige `field_id` autorizado e bloqueia campos `password`.
