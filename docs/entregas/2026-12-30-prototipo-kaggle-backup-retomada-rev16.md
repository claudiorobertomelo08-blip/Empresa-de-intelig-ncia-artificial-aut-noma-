# Entrega — Revisão 16: Preparação do Protótipo Kaggle (Sessão 9h / Checkpoint 7h, Backup Verificável e Retomada)

## 1. Identificação e confirmação definitiva de `owner`

- **Data:** 2026-12-30
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch de referência:** `main`
- **Notebook oficial existente (nenhum notebook novo criado):** **`claudiorobertomelo/notebook47bff6217d`**
  - **Confirmação definitiva do fundador (resolução da divergência):** o username oficial exato da conta Kaggle é **`claudiorobertomelo`** (com o trecho `melo`, tudo junto, sem espaços).
  - **Ocorrências da grafia anterior (`claudioroberto/notebook47bff6217d`) encontradas na varredura do repositório:**
    - `kaggle_worker/config/kaggle_sync_manifest.json` e `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` — **já usavam `claudiorobertomelo`**; permaneceram **100% intactos** (hashes idênticos aos originais).
    - `docs/entregas/2026-12-29-kaggle-worker-homologacao-rev5.md:57` — **relatório histórico preservado intacto** (já documenta `claudiorobertomelo` como canônico).
    - `kaggle_worker/config/session_lifecycle.config.json`, `kaggle_worker/docs/09_SESSAO_KAGGLE_BACKUP_E_RETOMADA.md`, este relatório (`rev16`) e `docs/entregas/README.md` (linha 38) — **atualizados** para refletir `claudiorobertomelo/notebook47bff6217d` como confirmado pelo fundador.
- **Restrições preservadas:** Sem commit/push/merge/aprovação de PR, sem execução remota no Kaggle, sem habilitação de Internet/GPU (`enable_internet: false`, `enable_gpu: false`, `push_mode: "no_run"`, `auto_run_enabled: false`, `allow_create_new_notebook: false`), sem contas comerciais, sem publicação/mensagens/anúncios/gastos e sem exposição de segredos.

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
| **Ciclo de sessão 9h/7h + backup/retomada portátil** | **Lacuna identificada** (existia apenas checkpoint individual por tarefa) | **Resolvida e auditada nesta rev16** (`session_backup.py`, `session_lifecycle.config.json`, `kaggle_session_helper.py`, guia `09_SESSAO_KAGGLE_BACKUP_E_RETOMADA.md` e testes). |

## 3. Adaptações implementadas e rastreabilidade SHA-256

### 3.1 Baseline inicial da REV16 (preservado para auditoria)

| Arquivo | Ação inicial | SHA-256 inicial |
|---|---|---|
| `kaggle_worker/config/session_lifecycle.config.json` | Criado | `1a2ed098acd8a07c408787eb567e705468dec8b01aef0407f265b8bc0becfe33` |
| `kaggle_worker/src/kaggle_worker/session_backup.py` | Criado | `9a9027a5128d323b800d41bfaa3be7d88cc2b1eba7ded48ff30db1c0c888488d` |
| `kaggle_worker/src/kaggle_worker/safety.py` | Modificado (hardening) | `cfe4e3e96d00ffc4d99b69b0a331ae8ec67a04efd2a65f738cdc6e78679621a4` |
| `kaggle_worker/src/kaggle_worker/__init__.py` | Modificado | `a53c8982b2ac3d3d263a2d5696daeb73ef7cf7b80ba8752ec6f58113dae618ae` |
| `kaggle_worker/scripts/kaggle_session_helper.py` | Criado | `789c2667c80ae56b7626be39b5cce8a8eae82b207732fcd39a0ab30feb182b4a` |
| `kaggle_worker/docs/09_SESSAO_KAGGLE_BACKUP_E_RETOMADA.md` | Criado | `dfef49bb185c476d4e87c0173f26bdacfca154cd7a041c61af0c9c9a294a6c8d` |
| `kaggle_worker/tests/test_session_backup_resume.py` | Criado | `c8e12222534bc136d3556e5e41d6259043db8633c05fba361cc4cf7707ff9b93` |

### 3.2 Rodada de confirmação do notebook e auditoria (hashes antes → depois)

| Arquivo | Alteração da auditoria | SHA-256 anterior | SHA-256 atual |
|---|---|---|---|
| `kaggle_worker/config/session_lifecycle.config.json` | Registra `confirmed_owner: "claudiorobertomelo"` e `owner_confirmation_status: "confirmed_by_founder"` (travas preservadas) | `1a2ed098acd8a07c408787eb567e705468dec8b01aef0407f265b8bc0becfe33` | `c72ca43c94e9f87cfd5b96ccb7ba7a97295d85b6d89116975c3b46c4f7cc0fa0` |
| `kaggle_worker/src/kaggle_worker/session_backup.py` | Verifica hash canônico `payload_sha256` antes de dispensar redação em `_sanitize_export_bytes()`; arquiva `session_clock.json` como `previous_session_clock.json` na restauração | `9a9027a5128d323b800d41bfaa3be7d88cc2b1eba7ded48ff30db1c0c888488d` | `d7c305ef737a4135f33ec378f5103bd42d410535f15b8885da6d3392aa579271` |
| `kaggle_worker/scripts/kaggle_session_helper.py` | Adiciona relógio persistido (`session_clock.json`), subcomandos `start-session` e `maybe-backup` idempotentes (acionáveis no loop ativo — **não** são cron em segundo plano); `status`/`backup` leem o relógio automaticamente | `789c2667c80ae56b7626be39b5cce8a8eae82b207732fcd39a0ab30feb182b4a` | `130d5e554af3713883af17f9ea81d4366322c2f78324988d8a13a167919386b8` |
| `kaggle_worker/docs/09_SESSAO_KAGGLE_BACKUP_E_RETOMADA.md` | Atualiza identificador oficial confirmado e documenta `start-session`, `maybe-backup` e `previous_session_clock.json` | `dfef49bb185c476d4e87c0173f26bdacfca154cd7a041c61af0c9c9a294a6c8d` | `2c0d8e97a1279520014b578cc3aabbe3a7c77ab078d9e31de7cf108a4c382b01` |
| `kaggle_worker/tests/test_session_backup_resume.py` | Adiciona teste `test_start_session_idempotent_maybe_backup_clock_archive_and_forged_wrapper_redaction` | `c8e12222534bc136d3556e5e41d6259043db8633c05fba361cc4cf7707ff9b93` | `8d19577f3577b0f2a17f409e01e277005d70e5782621a2b08c71249919a9323e` |

**Arquivos preservados intactos (hashes idênticos confirmados via `sha256sum`):**
- `kaggle_worker/config/kaggle_sync_manifest.json` — `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043`
- `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` — `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1`
- `kaggle_worker/src/kaggle_worker/safety.py` — `cfe4e3e96d00ffc4d99b69b0a331ae8ec67a04efd2a65f738cdc6e78679621a4` (inalterado na rodada de auditoria)
- `kaggle_worker/src/kaggle_worker/__init__.py` — `a53c8982b2ac3d3d263a2d5696daeb73ef7cf7b80ba8752ec6f58113dae618ae` (inalterado na rodada de auditoria)

### 3.3 Correções reais de segurança e robustez encontradas na auditoria

1. **`safety.py` (`_KV_SECRET_RE`, rodada inicial):** passou a mascarar `token=`, `worker_token=`, `id_token=` e `passwd=` em logs, checkpoints, memória e backups.
2. **`session_backup.py` (`_sanitize_export_bytes`, rodada de auditoria):** antes, qualquer JSON com as chaves `payload_sha256` e `checkpoint` pulava a redação de segredos. Agora a dispensa só ocorre se `payload_sha256` coincidir exatamente com o SHA-256 canônico recalculado de `checkpoint`; wrappers forjados ou corrompidos sofrem redação integral.
3. **`session_backup.py` (`restore_session_backup`, rodada de auditoria):** passou a arquivar `session_state/session_clock.json` como `session_state/previous_session_clock.json` ao restaurar em nova sessão, evitando que uma sessão nova herde o relógio vencido (`>= 7h`/`9h`) da sessão anterior.
4. **`kaggle_session_helper.py` (rodada de auditoria):** antes, `--elapsed-seconds` usava padrão `0.0` sem persistir o início da sessão. Agora `start-session` grava `session_state/session_clock.json` (atômico, `0600`, idempotente) e `maybe-backup` dispara o backup preventivo idempotente dentro do loop ativo quando o tempo decorrido atinge `>= 7h` (sem confundir isso com agendamento em segundo plano garantido pela plataforma).

## 4. Mecanismo de backup, verificação e retomada (stdlib pura)

- **Relógio de sessão (`SessionBudgetTracker` + `session_clock.json`):** `9h` (`32400s`) máximo, checkpoint preventivo aos `7h` (`25200s`, estado `checkpoint_due`), margem de encerramento seguro de `15 min` (`900s`, estado `shutdown_imminent`) e estado `expired`.
- **Backup atômico verificável (`create_verified_session_backup`):** gera `.tar.gz` + `.manifest.json` com SHA-256 individual e global, inclui `checkpoints/`, `artifacts/`, `memory/`, `logs/` e `session_state/` (ledger e relógio). Exclui `.env*`, `kaggle.json`, chaves `*.pem`/`*.key`, cookies, perfis Chromium, `.git`, `__pycache__` e symlinks; redige segredos inline em textos (dispensando apenas wrappers de checkpoint com `payload_sha256` criptograficamente íntegro).
- **Verificação e segurança (`verify_session_backup`):** valida SHA-256 global, presença do manifesto, ausência de caminhos absolutos/`..`/symlinks/hardlinks, tetos de arquivos/bytes e SHA-256 de cada membro **antes** de qualquer extração.
- **Restauração e proteção contra duplicação (`restore_session_backup` + `evaluate_task_resume_eligibility`):** extrai via staging temporário, arquiva `session_clock.json` como `previous_session_clock.json`, executa **merge monotônico** nos checkpoints (backup antigo nunca sobrescreve estado mais recente) e produz ledger de deduplicação com decisões fail-closed (`skip_already_completed`, `block_needs_reconciliation`, `block_authorization_required`, `allow_resume_from_checkpoint`, `allow_new_task`). Nunca reutiliza sessão gráfica/Agent S3 nem leases antigas (`reused_live_session=false`).
- **Diagnóstico e operação (`kaggle_worker/scripts/kaggle_session_helper.py`):** subcomandos `start-session`, `status`, `maybe-backup`, `backup`, `verify`, `restore`, `check-resume` e `probe-gateway` (sem expor tokens, sem acesso direto a DB e sem execução automática).

## 5. Instruções resumidas (iniciar, salvar em 7h e recuperar)

Guia completo em `kaggle_worker/docs/09_SESSAO_KAGGLE_BACKUP_E_RETOMADA.md`:
1. Iniciar relógio da sessão (idempotente): `python3 kaggle_worker/scripts/kaggle_session_helper.py start-session --session-id sessao-001 --session-root <dir>`
2. Consultar orçamento restante: `python3 kaggle_worker/scripts/kaggle_session_helper.py status --session-id sessao-001 --session-root <dir>`
3. Acionar backup preventivo dentro do loop ativo (idempotente; executa e verifica quando `>= 7h`): `python3 kaggle_worker/scripts/kaggle_session_helper.py maybe-backup --session-id sessao-001 --session-root <dir> --backup-dir <backups>`
4. Verificar integridade: `python3 kaggle_worker/scripts/kaggle_session_helper.py verify --archive <arquivo.tar.gz>`
5. Restaurar em nova sessão (arquiva relógio anterior): `python3 kaggle_worker/scripts/kaggle_session_helper.py restore --archive <arquivo.tar.gz> --target-root <novo_dir>`
6. Checar deduplicação antes de retomar tarefa: `python3 kaggle_worker/scripts/kaggle_session_helper.py check-resume --session-root <novo_dir> --task-id <id> --idempotency-key <chave>`
7. Testar Gateway (somente quando autorizado e com Internet liberada): `KW_GATEWAY_BASE_URL="https://..." python3 kaggle_worker/scripts/kaggle_session_helper.py probe-gateway`

## 6. Resultados reais de testes locais

### 6.1 Rodada atual pós-auditoria (total: **171 testes, 0 falhas, 7 skipped**)

| Suíte / Verificação | Resultado real |
|---|---|
| `kaggle_worker/tests` | `Ran 76 tests in 6.079s — OK (skipped=7)` (inclui `8` testes em `test_session_backup_resume.py`) |
| `scripts/ci` | `Ran 54 tests in 7.796s — OK` (manifesto e SHA-256 do notebook preservados) |
| `gateway_bridge/tests` | `Ran 27 tests in 24.823s — OK` |
| `brain/tests` | `Ran 9 tests in 3.148s — OK` |
| `commerce/tests` | `Ran 5 tests in 0.020s — OK` |
| `kaggle_worker.homologation` | `total: 8`, `passed: 4` (`H5–H8`), `passed_with_pending: 4` (`H1–H4`), `failed: 0` (`remote_kaggle_execution: false`, `kaggle_internet_enabled: false`, `external_missions_started: false`) |
| `bash -n` / `py_compile` / secret scan | `BASH_OK`, `PY_COMPILE_OK`, `NO_SECRETS` |

*(Baseline inicial da rev16 antes da auditoria: `170` testes OK, sendo `kaggle_worker`: `75 / 7 skipped`.)*

## 7. Separação entre o que foi validado localmente vs. pendente no Kaggle real

- **Validado localmente (real, stdlib/Python):** ciclo de sessão 9h/7h com `session_clock.json`, gatilho idempotente `maybe-backup`, exclusão e redação de segredos (incluindo wrappers JSON forjados), verificação SHA-256 pré-extração, merge monotônico, arquivamento de `previous_session_clock.json`, ledger de deduplicação, invariantes `H5–H8` e integridade dos hashes do manifesto/notebook.
- **Limitações de plataforma (não garantidas pelo Kaggle):**
  - O Kaggle **não garante** cron/agendamento em segundo plano; `maybe-backup` precisa ser chamado explicitamente no loop ativo da sessão.
  - `/kaggle/working` é **efêmero**; o `.tar.gz` e o `.manifest.json` devem ser exportados como Output de versão, Dataset privado ou sincronizados via Gateway HTTPS antes do encerramento.
- **Pendente de sessão Kaggle real e infraestrutura externa:**
  - Nenhuma execução remota no Kaggle ocorreu; `enable_internet: false`, `enable_gpu: false` e `--no-run` permanecem travados.
  - Provisionar endpoint HTTPS público válido para o Gateway, configurar Secrets no Kaggle (sem commitar valores), validar `requirements.lock` + Xvfb/Chromium/GPU (`UI-TARS-1.5-7B`) em sessão controlada autorizada, decidir sobre DBOS/PostgreSQL e validar OpenCode + Qwen3-1.7B/Ollama na máquina do fundador.

## 8. Procedimento exato para a primeira execução controlada futura (quando autorizada)

1. Sincronizar manualmente as alterações desta rev16 para o repositório oficial e confirmar no GitHub que `kaggle_sync_manifest.json` (`9f3c60dc...`) e `kaggle_worker_live_demo.ipynb` (`e627d364...`) permanecem intactos e com CI aprovado.
2. Disponibilizar endpoint HTTPS público válido para o `gateway_bridge/` (com tokens separados e certificado `CERT_REQUIRED`; nunca expor DB diretamente ao Kaggle) e validar localmente `probe-gateway`.
3. Configurar apenas os Secrets necessários no notebook `claudiorobertomelo/notebook47bff6217d` (sem gravar em arquivos versionados) e definir explicitamente se/quando o fundador autoriza habilitar Internet e/ou GPU para a sessão única de validação.
4. Na sessão autorizada: executar `start-session`, confirmar `status` e `probe-gateway`, executar um único ciclo controlado com tarefa não destrutiva e chamar `maybe-backup` periodicamente (e antes de completar 7h).
5. Antes do encerramento da sessão, rodar `verify` sobre o `.tar.gz` gerado e exportar `.tar.gz` + `.manifest.json` fora de `/kaggle/working` (Output de versão ou Dataset privado).
6. Na sessão seguinte, testar `restore`, confirmar `previous_session_clock.json` criado, iniciar novo relógio com `start-session` e conferir `check-resume` para cada tarefa antes de retomar.
