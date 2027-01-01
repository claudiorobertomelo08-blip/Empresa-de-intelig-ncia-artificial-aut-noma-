# Kaggle Brain — Runtime Real da Empresa Digital Autônoma (REV24–REV28)

Pacote executável que transforma o notebook Kaggle existente **`claudiorobertomelo/notebook47bff6217d`** (sem criar outro notebook!) no ambiente real do cérebro **OpenCode + Ollama + Qwen3-1.7B**, reaproveitando os módulos oficiais `brain/`, `gateway_bridge/` e `kaggle_worker/src/kaggle_worker/session_backup.py`.

## Módulos principais

- `notebooks/eda_kaggle_brain_rev27.ipynb` e `notebooks/kernel-metadata.rev27.json`: notebook completo de 6 células pronto para importar/enviar ao **`claudiorobertomelo/notebook47bff6217d`** (`is_private: true`, `enable_internet: true`, `enable_gpu: true`).
- `kaggle_remote_driver.py`: driver remoto oficial sem túneis públicos (`--check` com aviso honesto de escopo `KGAT_` vs `kaggle.json`, `--push-and-run [--gpu] [--wait]`, `--pull-evidence`, `--enqueue-mission` local com `remote_delivered: false` e `--stage-mission-dataset` para preparar bundle privado `isPrivate: true`). **Nota:** a fila `inbox/outbox` **não** sincroniza automaticamente entre AI Studio e Kaggle sem credencial Kaggle autenticada + upload de Dataset privado.
- `mission_checkpoint.py`: checkpoints incrementais imutáveis com redação automática de segredos e SHA-256 em `docs/entregas/mission_state/` (`current_state.json` + `checkpoints/*.json`). Use `python3 kaggle_brain/mission_checkpoint.py --brief` para retomar uma missão em nova sessão.
- `brain_session.py`: interface interativa **`BrainCoordinator`** para o fundador conversar com continuidade (`ask()`), registrar/recuperar memória (`remember()`, `recall()`, `ask_with_memory()`), executar missões idempotentes (`run_mission()`), checar saúde (`health()`) e salvar checkpoint SHA-256 (`save_checkpoint()`).
- `kaggle_access.py`: verificação segura de credenciais (booleanos), leitura e push oficial (`POST /api/v1/kernels/push`) fixados em `claudiorobertomelo/notebook47bff6217d` (`isPrivate=True` obrigatório) e download seguro de evidência `.json`.
- `opencode_v2_client.py`: cliente REST real validado contra **`opencode v2.7.0`** (`/api/info`, `/api/config`, `/api/mcp`, `/api/session`, `/prompt` e polling `/message`), com `expected_model` configurável, timeout `120 s` e auditoria de override/`"ask"`.
- `runtime_health.py`: monitor read-only de saúde dos serviços, pacote de contexto delimitado/sanitizado (lendo `"preview"` corretamente com detecção de prompt injection), validador fail-closed de manifestos MCP e blueprint futuro multi-modelo (`local_only`, externos desabilitados).
- `bootstrap_kaggle_brain.py`: detecção de hardware/GPU VRAM e `~/.opencode/bin`, checagem/instalação de `zstd` antes do Ollama, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_KEEP_ALIVE=15m`, `num_predict 2048` no fallback `8K`, inicialização do `opencode serve` em `opencode_workdir` isolado e logs sanitizados.
- `persistence.py`: backup `.tar.gz` + manifesto SHA-256, `MissionLedger` idempotente, preparação de bundle para **Dataset privado** (`isPrivate: true`) e sincronização opcional via CLI oficial `kaggle`.
- `bridge.py`: ponte privada e autenticada Gemini ↔ Cérebro (Bearer em tempo constante, HMAC-SHA256 anti-replay opcional, separação `conversation`/`planning`/`execution_proposal`, bloqueio de segredos no payload) e fila assíncrona privada `inbox/outbox` JSONL.
- `homologation_battery.py` e `run_kaggle_brain_cell.py`: bateria H1–H9 + matriz **`rev26_criteria`** (11 critérios honestos, continuidade em 2 turnos, missão controlada + restore/dedup, memória→chat e objeto global `brain`).

## Preservação do projeto oficial

- `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb`, `kaggle_worker/config/kaggle_sync_manifest.json`, `opencode.json`, `brain/ollama/Modelfile.qwen3-1.7b-32k` e `brain/opencode_bridge.py` **não foram alterados**.
- A política dedicada do cérebro no Kaggle fica isolada em `kaggle_brain/opencode.kaggle.json` (`"*": "deny"` primeiro + bloqueio explícito de `question`, `skill` e `execute`, zero `"ask"`, segredos negados por último — *last-match-wins*), comprovada em runtime no **`opencode v2.7.0`** expondo apenas **`["read"]`**.

## Como iniciar o cérebro em uma nova sessão do Kaggle (inclusive pelo celular)

1. Abra o notebook existente **`claudiorobertomelo/notebook47bff6217d`** no Kaggle.
2. Em **Settings**, ligue **Internet: ON** *(avalie GPU T4 x2 apenas se desejar aceleração dentro da cota gratuita)*.
3. *(Opcional)* Para sincronizar backups automaticamente em Dataset privado, configure `KAGGLE_USERNAME`/`KAGGLE_KEY` ou `KAGGLE_API_TOKEN` em **Add-ons → Secrets** (nunca no chat ou no GitHub).
4. Clone ou atualize o repositório oficial em `/kaggle/working/eda_repo`.
5. Execute **uma única célula**:
   ```python
   ENABLE_INTERNET_INSTALL = True
   ENABLE_START_SERVICES = True
   ENABLE_LIVE_CHAT = True
   ENABLE_PRIVATE_DATASET_SYNC = False  # True se Kaggle Secrets estiver configurado
   SESSION_ID = "kaggle-brain-rev27-001"
   exec(open("/kaggle/working/eda_repo/kaggle_brain/run_kaggle_brain_cell.py").read())
   print(brain.ask("Olá! Resuma em 2 frases seu papel na Empresa Digital Autônoma."))
   ```

Ou importe diretamente **`kaggle_brain/notebooks/eda_kaggle_brain_rev27.ipynb`** em **`claudiorobertomelo/notebook47bff6217d`** (File → Import Notebook) ou acione via API oficial (quando `KAGGLE_API_TOKEN` estiver configurado no ambiente seguro):
`python3 kaggle_brain/kaggle_remote_driver.py --push-and-run --gpu --wait`

## Persistência privada e recuperação entre sessões

- Tudo que precisa sobreviver ao fim da sessão fica em `/kaggle/working/eda_brain_state/`.
- Ao final da célula, um arquivo **`.tar.gz` + manifesto SHA-256** é salvo em `/kaggle/working/eda_brain_backups/` **e** preparado em `private_dataset_bundle/` com `dataset-metadata.json` (`"isPrivate": true`, zero segredos).
- Salve o Output (**Save Version**) ou versione o Dataset privado `claudiorobertomelo/eda-brain-private-state`. Na sessão seguinte, anexe-o em **Input** para restauração automática com **merge monotônico** e **anti-duplicação**.

## Comunicação Gemini ↔ Cérebro (segurança)

- Nenhuma porta pública ou túnel inseguro é aberto: Ollama (`11434`), OpenCode (`4096`) e a ponte HTTP (`4097`) escutam apenas em `127.0.0.1` com credenciais em memória.
- Para comunicação remota sem exposição pública, utilize HTTPS privado com Bearer + HMAC ou a fila assíncrona privada `inbox/outbox` JSONL dentro do estado/Dataset privado.
- Para auditoria desta rodada, compartilhe apenas o JSON sanitizado `artifacts/<SESSION_ID>_h1_h9_evidence.json`.

## Reversão

Basta remover a pasta `kaggle_brain/`. Nenhum arquivo oficial protegido foi modificado.
