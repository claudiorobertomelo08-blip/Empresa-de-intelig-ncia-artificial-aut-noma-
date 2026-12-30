# 09. Sessão Temporária Kaggle (9h / Checkpoint 7h), Backup Verificável e Retomada

> **Objetivo:** Preparar o protótipo da Empresa Digital Autônoma para uma primeira execução controlada no notebook Kaggle existente, **sem transformar o Kaggle em servidor permanente**, sem perder trabalho em encerramentos de sessão e mantendo todas as travas de segurança.

## 1. Alvo preservado e alerta de divergência de `owner`

- **Notebook existente preservado (nenhum notebook novo será criado):**
  - Manifesto oficial sincronizado na `main` (`kaggle_worker/config/kaggle_sync_manifest.json`) e histórico de Runs (`52524230466`, `52530659386`): **`claudiorobertomelo/notebook47bff6217d`**.
  - A solicitação mais recente mencionou **`claudioroberto/notebook47bff6217d`**.
  - **Ação segura aplicada:** `kaggle_sync_manifest.json` e `kaggle_worker_live_demo.ipynb` foram **preservados intactos** (SHA-256 `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1`, `enable_internet: false`, `enable_gpu: false`, `push_mode: "no_run"`). Confirme o username exato na conta Kaggle antes de qualquer sincronização futura.

## 2. Limitações reais da plataforma Kaggle (o que NÃO presumir)

1. **Sem tarefas agendadas garantidas em segundo plano:** o Kaggle **não** garante `cron`, daemons persistentes ou execução periódica fora da célula ativa. O checkpoint preventivo de 7h deve ser acionado pelo próprio loop/operador antes do encerramento previsto.
2. **Armazenamento `/kaggle/working` efêmero:** ao fim da sessão (~9h–12h dependendo da modalidade/fila), arquivos locais são perdidos se não forem:
   - sincronizados para o Gateway HTTPS (checkpoints/resultados/status), ou
   - salvos como Output de versão do notebook / Dataset privado do fundador.
3. **Internet desabilitada por padrão (`enable_internet: false`):** enquanto essa flag estiver `false`, nenhuma chamada HTTPS externa (nem mesmo ao túnel do Gateway) sai do Kaggle. Habilitação exige autorização explícita do fundador.
4. **Zero acesso direto ao banco:** o Worker no Kaggle nunca recebe string de conexão PostgreSQL/SQLite (`direct_db_access_allowed: false`); toda persistência oficial passa pelo Gateway HTTPS (`POST /v1/worker/{claim,heartbeat,checkpoint,complete,fail,release}`).

## 3. O que deve ser preservado vs. o que é bloqueado no backup

| Preservado no backup (`.tar.gz` + `.manifest.json` SHA-256) | Explicitamente excluído / bloqueado |
|---|---|
| `checkpoints/` — checkpoints atômicos por tarefa (`latest.json` + histórico) | `.env`, `.env.*`, `kaggle.json`, `*.token` |
| `artifacts/` — evidências/screenshots dentro do orçamento | Chaves e certificados privados (`*.pem`, `*.key`, `*.p12`, `*.pfx`) |
| `memory/` — memória episódica em Markdown | Cookies e perfis de navegador (`*cookie*`, `*chromium_profile*`) |
| `logs/` — logs sanitizados (redação automática de segredos) | Credenciais (`*credentials*`), `.git/`, `__pycache__/`, `node_modules/` |
| `session_state/session_ledger.json` — ledger de deduplicação para retomada | Symlinks, hardlinks, caminhos absolutos e travessias `..` |

Qualquer texto (`.json`, `.log`, `.txt`, `.md`, `.csv`) exportado passa por `redact_text`/`redact_mapping` (mascarando `Bearer`, JWTs e pares `token=`/`api_key=`/`password=`/`secret=`/`cookie=`). Checkpoints já redigidos têm seu wrapper SHA-256 preservado byte a byte.

## 4. Estratégia de sessão (~9h) e checkpoint preventivo (~7h)

Configuração declarativa não secreta em `kaggle_worker/config/session_lifecycle.config.json`:

- `max_session_seconds = 32400` (`9h`)
- `preventive_checkpoint_seconds = 25200` (`7h`) → estado `checkpoint_due`
- `graceful_shutdown_margin_seconds = 900` (`15 min`) → estado `shutdown_imminent`

Fluxo recomendado:

1. **Início da sessão (t = 0h):**
   - Verifique o ambiente e o ledger local (`status`).
   - Se estiver retomando uma sessão anterior, restaure primeiro o último backup verificado (`restore`).
   - Antes de falar com o Gateway (somente quando `enable_internet: true` for autorizado), valide TLS e identidade via `probe-gateway`.
2. **Durante a execução (0h–7h):**
   - O `EpisodicWorkerRunner` grava checkpoint atômico a cada passo e envia `heartbeat`/`checkpoint` ao Gateway HTTPS.
   - Nunca armazene tokens em células, logs ou arquivos dentro de `checkpoints/`, `artifacts/`, `memory/` ou `logs/`.
3. **Checkpoint preventivo (t ≈ 7h):**
   - Quando `status` indicar `checkpoint_due`, **gere e verifique** o backup completo antes do fim da sessão.
   - Libere leases ativas com `release` (via Gateway) e preserve o `.tar.gz` + `.manifest.json` fora da sessão efêmera (Output de versão / Dataset privado).
4. **Encerramento seguro (t ≥ 8h45m):**
   - No estado `shutdown_imminent`, **não** inicie novas tarefas. Apenas finalize/verifique o backup e encerre.
5. **Retomada em nova sessão Kaggle:**
   - Restaure o backup com `restore` (o utilitário verifica SHA-256 global, segurança do tar e SHA-256 de cada arquivo **antes** de extrair e faz **merge monotônico** nos checkpoints — tentativas antigas nunca sobrescrevem estado mais recente).
   - Consulte `check-resume` para cada tarefa:
     - `skip_already_completed`: tarefa já concluída → **não reexecuta**.
     - `block_needs_reconciliation`: efeito externo incerto → exige reconciliação explícita.
     - `block_authorization_required`: login/MFA/CAPTCHA/sessão expirada → retomada automática proibida.
     - `allow_resume_from_checkpoint`: retoma com **nova lease** emitida pelo Gateway e **nova sessão gráfica** (`reused_live_session=false`).

## 5. Comandos simples (copiar e executar)

```bash
# 1. Ver estado do relógio (9h/7h) e resumo do ledger local (somente leitura)
python3 kaggle_worker/scripts/kaggle_session_helper.py status \
  --session-id sessao-001 \
  --session-root /kaggle/working/eda_session \
  --elapsed-seconds 0

# 2. Gerar backup preventivo verificável (ex.: ao atingir ~7h = 25200s)
python3 kaggle_worker/scripts/kaggle_session_helper.py backup \
  --session-id sessao-001 \
  --session-root /kaggle/working/eda_session \
  --backup-dir /kaggle/working/eda_backups \
  --elapsed-seconds 25200 \
  --notes "checkpoint preventivo 7h"

# 3. Conferir integridade SHA-256 e segurança do backup antes de encerrar
python3 kaggle_worker/scripts/kaggle_session_helper.py verify \
  --archive /kaggle/working/eda_backups/eda_session_backup_sessao-001_<UTC>.tar.gz

# 4. Restaurar em uma nova sessão limpa (merge monotônico + ledger de deduplicação)
python3 kaggle_worker/scripts/kaggle_session_helper.py restore \
  --archive /caminho/eda_session_backup_sessao-001_<UTC>.tar.gz \
  --target-root /kaggle/working/eda_session

# 5. Checar se uma tarefa pode ser retomada sem duplicação
python3 kaggle_worker/scripts/kaggle_session_helper.py check-resume \
  --session-root /kaggle/working/eda_session \
  --task-id task-001 \
  --idempotency-key idem-001

# 6. Diagnosticar conectividade HTTPS/TLS do Gateway (somente quando autorizado e com Internet ativa)
KW_GATEWAY_BASE_URL="https://<seu-gateway-autorizado>" \
python3 kaggle_worker/scripts/kaggle_session_helper.py probe-gateway
```

## 6. Pré-requisitos ainda pendentes antes da primeira execução real no Kaggle

- Confirmar o username exato (`claudiorobertomelo` vs `claudioroberto`).
- Sincronizar manualmente as alterações para `main` e atualizar `PINNED_COMMIT_SHA` no notebook apenas quando o fundador autorizar.
- Provisionar um **endpoint HTTPS público com certificado válido** (ou túnel seguro autorizado) apontando para o Gateway e configurar os Secrets `KW_GATEWAY_BASE_URL` e `KW_GATEWAY_WORKER_TOKEN` no Kaggle.
- Decidir formalmente sobre **DBOS Transact / PostgreSQL** (hoje o Gateway usa `SQLiteTaskStore` em `WAL` + `synchronous=FULL` como persistência durável provisória).
- Executar validação real de **OpenCode + Qwen3-1.7B/Ollama** na máquina do fundador (ver `brain/README.md`).
- Autorizar explicitamente qualquer alteração de `enable_internet` ou `enable_gpu` no Kaggle.
