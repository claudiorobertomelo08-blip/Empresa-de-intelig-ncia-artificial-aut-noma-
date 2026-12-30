# Entrega — Revisão 16: Preparação do Protótipo Kaggle (Sessão 9h / Checkpoint 7h, Backup Verificável e Retomada)

## 1. Identificação e alerta de divergência de `owner`

- **Data:** 2026-12-30
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch de referência:** `main`
- **Notebook existente (nenhum notebook novo criado):**
  - Manifesto oficial sincronizado na `main` (`kaggle_worker/config/kaggle_sync_manifest.json`) e histórico de Runs (`52524230466`, `52530659386`): **`claudiorobertomelo/notebook47bff6217d`**.
  - A solicitação mais recente mencionou **`claudioroberto/notebook47bff6217d`**.
  - **Preservação segura:** `kaggle_worker/config/kaggle_sync_manifest.json` (`9f3c60dc...`) e `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` (`e627d364...`) permaneceram **intactos**, com `enable_internet: false`, `enable_gpu: false`, `is_private: true` e `push_mode: "no_run"`. Confirmar o username exato na conta Kaggle antes de qualquer sincronização futura.
- **Restrições preservadas:** Sem commit/push/merge/aprovação de PR, sem execução remota no Kaggle, sem habilitação de Internet/GPU, sem contas comerciais, sem publicação/mensagens/gastos e sem exposição de segredos.

## 2. Diagnóstico do que já estava pronto vs. pendente

| Componente | Estado real encontrado | Integração / observação |
|---|---|---|
| **OpenCode + Qwen3-1.7B/Ollama (`brain/`)** | Integrado estruturalmente (CLI, `POST /api/brain/diagnose`, 7 estados honestos, scripts read-only Linux/Windows) | Execução real depende da máquina do fundador (binários ausentes neste sandbox). |
| **Memória episódica (`brain/memory.py`)** | Markdown funcional com deduplicação e redação | MemSearch (Milvus Lite) e Graphiti (FalkorDB vs Neo4j) permanecem apenas em contrato. |
| **Gateway HTTPS (`gateway_bridge/`)** | Funcional em `127.0.0.1` (`TLS 1.2+`, 6 rotas `POST /v1/worker/*`, tokens separados, `SQLiteTaskStore` WAL + `FULL`, SHA-256 e recuperação de leases expiradas) | Endpoint HTTPS público com certificado válido (ou túnel autorizado) ainda pendente para uso a partir do Kaggle. |
| **DBOS Transact / PostgreSQL** | **Ausente** no repositório e no sandbox | `SQLiteTaskStore` atrás do Gateway cobre persistência durável provisória; Worker nunca acessa banco diretamente (`direct_db_access_allowed: false`). |
| **Kaggle Worker (`kaggle_worker/src/`)** | Pronto e validado localmente (`preflight`, `display` Xvfb+`xauth`, `browser` Chromium headed efêmero, `agent_s3_adapter` AST-only com `enable_local_env=false`, `allowlist_executor` 7 ações, `checkpoint.py`, `gateway_client.py`, `worker_runner.py`) | `UI-TARS-1.5-7B` na GPU Kaggle (`kaggle_gpu_validated=false`), endpoints HTTPS de modelos e execução real ponta a ponta seguem pendentes. |
| **Notebook existente e sync `--no-run`** | `kaggle_worker_live_demo.ipynb` + `kaggle_sync_manifest.json` + `scripts/ci/kaggle_notebook_sync.py` | Preservados sem alteração para manter o hash verificado e os 54 testes de `scripts/ci` aprovados. |
| **Comercial (`commerce/`)** | Contratos e gates `W05`/`W06`/`W07` fail-closed (`HTTP 403`) | Sem contas/APIs reais conectadas. |
| **Ciclo de sessão 9h/7h + backup/retomada portátil** | **Lacuna identificada** (existia apenas checkpoint individual por tarefa) | **Resolvida nesta rev16** (`session_backup.py`, `session_lifecycle.config.json`, `kaggle_session_helper.py`, guia `09_SESSAO_KAGGLE_BACKUP_E_RETOMADA.md` e testes). |

## 3. Adaptações implementadas e arquivos (SHA-256)

| Arquivo | Ação | SHA-256 |
|---|---|---|
| `kaggle_worker/config/session_lifecycle.config.json` | Criado | `1a2ed098acd8a07c408787eb567e705468dec8b01aef0407f265b8bc0becfe33` |
| `kaggle_worker/src/kaggle_worker/session_backup.py` | Criado | `9a9027a5128d323b800d41bfaa3be7d88cc2b1eba7ded48ff30db1c0c888488d` |
| `kaggle_worker/src/kaggle_worker/safety.py` | Modificado (hardening) | `cfe4e3e96d00ffc4d99b69b0a331ae8ec67a04efd2a65f738cdc6e78679621a4` |
| `kaggle_worker/src/kaggle_worker/__init__.py` | Modificado | `a53c8982b2ac3d3d263a2d5696daeb73ef7cf7b80ba8752ec6f58113dae618ae` |
| `kaggle_worker/scripts/kaggle_session_helper.py` | Criado | `789c2667c80ae56b7626be39b5cce8a8eae82b207732fcd39a0ab30feb182b4a` |
| `kaggle_worker/docs/09_SESSAO_KAGGLE_BACKUP_E_RETOMADA.md` | Criado | `dfef49bb185c476d4e87c0173f26bdacfca154cd7a041c61af0c9c9a294a6c8d` |
| `kaggle_worker/tests/test_session_backup_resume.py` | Criado | `c8e12222534bc136d3556e5e41d6259043db8633c05fba361cc4cf7707ff9b93` |

**Preservados intactos (hashes verificados):**
- `kaggle_worker/config/kaggle_sync_manifest.json` — `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043`
- `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` — `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1`

### Correção real de segurança encontrada pelos novos testes

- Em `kaggle_worker/src/kaggle_worker/safety.py` (`_KV_SECRET_RE`), pares inline `token=<valor>`, `worker_token=<valor>`, `id_token=<valor>` e `passwd=<valor>` não eram mascarados automaticamente por `redact_text()`. O regex foi estendido e agora mascara esses padrões em logs, checkpoints, memória e backups exportados.

## 4. Mecanismo de backup, verificação e retomada (stdlib pura)

- **Relógio de sessão (`SessionBudgetTracker`):** `9h` (`32400s`) máximo, checkpoint preventivo aos `7h` (`25200s`, estado `checkpoint_due`), margem de encerramento seguro de `15 min` (`900s`, estado `shutdown_imminent`) e estado `expired`. Usa relógio monotônico.
- **Backup atômico verificável (`create_verified_session_backup`):** gera `.tar.gz` + `.manifest.json` com SHA-256 individual e global, inclui `checkpoints/`, `artifacts/`, `memory/`, `logs/` e `session_state/session_ledger.json`. Exclui `.env*`, `kaggle.json`, chaves `*.pem`/`*.key`, cookies, perfis Chromium, `.git`, `__pycache__` e symlinks; redige segredos inline em textos (preservando byte a byte o wrapper SHA-256 dos checkpoints).
- **Verificação e segurança (`verify_session_backup`):** valida SHA-256 global, presença do manifesto, ausência de caminhos absolutos/`..`/symlinks/hardlinks, tetos de arquivos/bytes e SHA-256 de cada membro **antes** de qualquer extração.
- **Restauração e proteção contra duplicação (`restore_session_backup` + `evaluate_task_resume_eligibility`):** extrai via staging temporário, executa **merge monotônico** nos checkpoints (backup antigo nunca sobrescreve estado mais recente) e produz ledger de deduplicação com decisões fail-closed (`skip_already_completed`, `block_needs_reconciliation`, `block_authorization_required`, `allow_resume_from_checkpoint`, `allow_new_task`). Nunca reutiliza sessão gráfica/Agent S3 nem leases antigas (`reused_live_session=false`).
- **Diagnóstico e operação (`kaggle_worker/scripts/kaggle_session_helper.py`):** subcomandos `status`, `backup`, `verify`, `restore`, `check-resume` e `probe-gateway` (sem expor tokens, sem acesso direto a DB e sem execução automática).

## 5. Instruções resumidas (iniciar, salvar em 7h e recuperar)

Guia completo em `kaggle_worker/docs/09_SESSAO_KAGGLE_BACKUP_E_RETOMADA.md`:
1. Iniciar/checar relógio: `python3 kaggle_worker/scripts/kaggle_session_helper.py status --session-id sessao-001 --session-root <dir> --elapsed-seconds 0`
2. Backup preventivo (~7h): `python3 kaggle_worker/scripts/kaggle_session_helper.py backup --session-id sessao-001 --session-root <dir> --backup-dir <backups> --elapsed-seconds 25200`
3. Verificar integridade: `python3 kaggle_worker/scripts/kaggle_session_helper.py verify --archive <arquivo.tar.gz>`
4. Restaurar em nova sessão: `python3 kaggle_worker/scripts/kaggle_session_helper.py restore --archive <arquivo.tar.gz> --target-root <novo_dir>`
5. Checar deduplicação: `python3 kaggle_worker/scripts/kaggle_session_helper.py check-resume --session-root <novo_dir> --task-id <id> --idempotency-key <chave>`
6. Testar Gateway (somente quando autorizado): `KW_GATEWAY_BASE_URL="https://..." python3 kaggle_worker/scripts/kaggle_session_helper.py probe-gateway`

## 6. Resultados reais de testes locais (total: **170 testes, 0 falhas, 7 skipped**)

| Suíte / Verificação | Resultado real |
|---|---|
| `kaggle_worker/tests` | `Ran 75 tests in 6.202s — OK (skipped=7)` (inclui `7` novos testes em `test_session_backup_resume.py`) |
| `scripts/ci` | `Ran 54 tests in 8.906s — OK` (manifesto e SHA-256 do notebook preservados) |
| `gateway_bridge/tests` | `Ran 27 tests in 23.420s — OK` |
| `brain/tests` | `Ran 9 tests in 3.144s — OK` |
| `commerce/tests` | `Ran 5 tests in 0.019s — OK` |
| `kaggle_worker.homologation` | `total: 8`, `passed: 4` (`H5–H8`), `passed_with_pending: 4` (`H1–H4`), `failed: 0` |
| `bash -n` / `py_compile` / secret scan | `BASH_OK`, `PY_COMPILE_OK`, `NO_SECRETS` |

## 7. Limitações reais e pendências

- **Kaggle não garante cron/tarefas em segundo plano:** o backup preventivo de 7h deve ser acionado explicitamente dentro da sessão ativa.
- **`/kaggle/working` é efêmero:** o `.tar.gz` + `.manifest.json` precisam ser exportados como Output de versão do notebook, Dataset privado ou sincronizados via Gateway HTTPS antes do encerramento da sessão.
- **Execução real ainda pendente:** nenhum teste remoto no Kaggle foi executado; `enable_internet: false` e `enable_gpu: false` permanecem travados.
- **Infraestrutura externa pendente:** confirmar `claudiorobertomelo` vs `claudioroberto`, provisionar endpoint HTTPS público para o Gateway, configurar Secrets no Kaggle, decidir sobre DBOS/PostgreSQL e validar OpenCode + Qwen3-1.7B/Ollama na máquina do fundador.
