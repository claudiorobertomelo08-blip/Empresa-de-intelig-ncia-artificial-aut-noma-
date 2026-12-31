# REV24 — Instalação, Integração e Preparação do Cérebro Real no Kaggle (`claudiorobertomelo/notebook47bff6217d`)

## 1. Identificação e direção estratégica

- **Data:** 2026-12-31
- **Repositório oficial:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch oficial:** `main`
- **Notebook Kaggle existente (único autorizado):** `claudiorobertomelo/notebook47bff6217d`
- **Direção do fundador:** utilizar o Kaggle existente como nosso computador emprestado na nuvem, construindo e integrando o pacote executável real do cérebro (**OpenCode + Ollama + Qwen3-1.7B + memória + persistência/backup SHA-256 + contratos Gateway/Worker + bateria H1–H9**), preservando o histórico e os arquivos protegidos do projeto.
- **Impedimento externo comprovado neste sandbox (sem simulação):** este ambiente isolado do Google AI Studio **não possui** `kaggle` CLI, `KAGGLE_USERNAME`, `KAGGLE_KEY`, `KAGGLE_API_TOKEN`, `~/.kaggle/kaggle.json`, `ollama`, `opencode`, `.git` nem RAM suficiente (`4096 MB`). Portanto, a execução remota dentro do Kaggle **ainda não foi disparada daqui** — todo o motor real foi construído, integrado e testado localmente em loopback/disco e está pronto para execução em **1 única célula** no notebook existente.

## 2. O que existia antes vs o que foi entregue

### O que existia antes

- `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` (5 células, foco em `demo_noop`/Xvfb/Agent S3, travas `enable_internet: false`, `enable_gpu: false`, `--no-run`).
- `kaggle_worker/config/kaggle_sync_manifest.json` (fixado no SHA-256 `e627d364...` do notebook existente).
- `kaggle_worker/src/kaggle_worker/session_backup.py` (backup `.tar.gz`, manifesto SHA-256, merge monotônico e relógio de sessão 9h/7h).
- `brain/opencode_bridge.py` e `brain/memory.py` (clientes OpenCode/Ollama, redação de segredos, gates fail-closed e memória episódica local em Markdown).
- **Lacuna:** não existia um pacote integrador pronto para instalar/iniciar `Ollama` + `qwen3-1.7b-32k` + `OpenCode`, restaurar estado persistente, registrar missões idempotentes e executar a bateria H1–H9 dentro do notebook Kaggle existente.

### O que foi construído (pacote real `kaggle_brain/`)

1. **`kaggle_brain/kaggle_brain_config.json`:** configuração central vinculada ao notebook existente `claudiorobertomelo/notebook47bff6217d` (`allow_create_new_notebook: false`, `preserve_existing_worker_notebook: true`, `bind_host_only: "127.0.0.1"`, `kv_cache_type: "q8_0"`, `fallback_num_ctx: 8192`, `allow_public_tunnel: false`, lista explícita de modos permitidos e roadmap em fases).
2. **`kaggle_brain/opencode.kaggle.json`:** política explícita de menor privilégio para execução headless no Kaggle (15 chaves reais do schema OpenCode, 14 em `"deny"` incluindo `bash`, `edit`, `webfetch`, `external_directory` e `doom_loop`; `read` permitido **apenas** em `kaggle_brain/fixtures/*` e `brain/lab/fixtures/*`, com padrões de segredos incluindo `*kaggle.json*` negados por último — *last-match-wins*; zero `"ask"`).
3. **`kaggle_brain/bootstrap_kaggle_brain.py`:** instalador e inicializador real e idempotente (`--dry-run`, `--install --confirm-internet YES`, `--start`, `--check-services`):
   - Detecta OS, arquitetura, Python, RAM, disco, GPU NVIDIA (`nvidia-smi`) e se está rodando no Kaggle (`/kaggle`).
   - Evita reinstalar `ollama`, `opencode` ou modelos já presentes.
   - Sobe `ollama serve` (com `OLLAMA_KV_CACHE_TYPE=q8_0`) e `opencode serve --hostname 127.0.0.1 --port 4096` com `OPENCODE_CONFIG=kaggle_brain/opencode.kaggle.json` e senha efêmera em memória (nunca gravada em disco).
   - Gera inventário real dos componentes sem presumir instalação pela documentação.
4. **`kaggle_brain/persistence.py`:** reaproveita diretamente `kaggle_worker.session_backup` (`create_verified_session_backup`, `verify_session_backup`, `restore_session_backup`) sem duplicar lógica:
   - Estrutura `/kaggle/working/eda_brain_state/` (`checkpoints/`, `artifacts/`, `memory/`, `logs/`, `session_state/environment_manifest.json`, `session_state/missions/mission_ledger.jsonl`).
   - `restore_latest_backup()` procura backups em `/kaggle/working/eda_brain_backups` e `/kaggle/input`, valida SHA-256 e aplica merge monotônico (fail-closed contra adulteração).
   - `MissionLedger`: registro idempotente das missões Gemini ↔ Cérebro com `payload_sha256`, redação de segredos, prevenção de execução duplicada após reinício, detecção de conflito de payload e allowlist estrita de modos (`conversation`, `reasoning`, `memory_test`, `permission_probe`, `healthcheck`).
5. **`kaggle_brain/homologation_battery.py`:** bateria reproduzível **H1–H9** (`H1` identidade/runtime + `/api/show`, `H2` primeira conversa real, `H3` segunda conversa em sessão distinta, `H4` rubrica objetiva de raciocínio, `H5` memória Markdown cross-session, `H6` permissões e SSRF/URL, `H7` contratos Gateway/Worker, `H8` backup/SHA-256/restauração/anti-duplicação, `H9` telemetria de hardware e latências).
6. **`kaggle_brain/run_kaggle_brain_cell.py`:** **célula única** para colar e executar dentro do notebook existente `claudiorobertomelo/notebook47bff6217d` (restaura backup → gera manifesto → instala idempotentemente → sobe serviços em `127.0.0.1` → executa bateria H1–H9 → salva novo backup `.tar.gz` + SHA-256).
7. **`kaggle_brain/fixtures/sample_context.txt`**, **`kaggle_brain/README.md`** e **`kaggle_brain/tests/test_kaggle_brain.py`**.

## 3. Inventário real de componentes (sem confundir documentação com instalação)

| Componente | Estado real comprovado neste sandbox | Papel / Fase |
|---|---|---|
| **OpenCode** | `pendente` (binário ausente neste sandbox; instalador pronto no bootstrap) | Fase 1 — Cérebro central |
| **Ollama** | `pendente` (binário ausente neste sandbox; instalador pronto no bootstrap) | Fase 1 — Runtime local |
| **Qwen3-1.7B (`qwen3-1.7b-32k`)** | `pendente` (aguarda download no Kaggle com Internet ON) | Fase 1 — Modelo inicial |
| **Memória episódica Markdown** | `integrado` (`brain/memory.py`, H5 testado e aprovado; não acoplada ao chat ainda) | Fase 1 |
| **Gateway Bridge + Worker/Checkpoint** | `integrado` (`gateway_bridge/`, `kaggle_worker/src/kaggle_worker/session_backup.py`; loopback HTTP aprovado) | Fase 1 |
| **SQLite local** | `integrado` (estado provisório do Gateway) | Fase 1 (provisório) |
| **MemSearch** | `pendente` (candidato MIT pós-H3 sobre Markdown + Milvus) | Fase 2 |
| **Graphiti** | `pendente` (candidato Apache 2.0 pós-H3; FalkorDB SSPL/AGPL ou Neo4j GPLv3) | Fase 3 |
| **DBOS Transact TS / PostgreSQL** | `pendente` (MIT / exige Postgres quando adotado oficialmente) | Fase 3 |
| **MCP SDK TS (`@modelcontextprotocol/sdk`)** | `pendente` (padrão MIT recomendado para ferramentas auditáveis) | Fase 2 |
| **Playwright / Browser Use / Stagehand** | `pendente` | Fase 2 (opcional worker) |
| **Agent S3 com allowlist** | `integrado` (`allowlist_executor.py`; `gui_agents` não instalado neste sandbox) | Fase 2 |

## 4. Problemas encontrados e correções no ciclo autônomo

1. **`validate_lab_policy()` aceitava apenas `brain/lab/fixtures/*`:** ao validar `kaggle_brain/opencode.kaggle.json`, falhou no H6. **Correção:** adicionado parâmetro opcional `allowed_read_patterns` (mantendo o default estrito no laboratório) e passado `frozenset({"kaggle_brain/fixtures/*", "brain/lab/fixtures/*"})` em `kaggle_brain/homologation_battery.py`.
2. **Divergência de chaves entre `OpenCodeBrainClient.send_message()` e `kaggle_brain`:** `send_message()` retorna `provider_reported` e `model_reported` (e não `provider`/`model`). O teste loopback HTTP real detectou o erro imediatamente (`H2 = REPROVADO`). **Correção:** atualizados `brain/lab/validate_lab_policy.py`, `kaggle_brain/homologation_battery.py` e `kaggle_brain/persistence.py` para ler `provider_reported`/`model_reported`.
3. **Execução intermediária com anomalia transitória:** na primeira execução em sequência após a edição, `brain` e `kaggle_worker` acusaram falhas não reproduzíveis (em `test_helper_cli_lifecycle_and_probe_missing_url` houve saída transitória divergente). Reexecução limpa com `set -euo pipefail` aprovou **todas as 8 suítes** sem nenhuma alteração nos módulos antigos, e a chamada direta `kaggle_session_helper.py status --elapsed-seconds 25200` confirmou `state: "checkpoint_due"`.

## 5. Resultados reais dos testes e verificações

### Execução real no sandbox (`4096 MB` RAM)

- **`kaggle_brain/bootstrap_kaggle_brain.py --dry-run`:** `notebook=claudiorobertomelo/notebook47bff6217d`, `ram_mb=4096`, `gpu=False`, `safe_32k=False`, inventário honesto (`opencode`/`ollama`/`qwen3_1_7b`: `pendente`).
- **`kaggle_brain/homologation_battery.py --confirm-live-chat YES`:**
  - `live_blocked_reason`: `hardware_not_ready`
  - `H1`, `H2`, `H3`, `H4`: **`NÃO EXECUTADO`** (sem `opencode`/`ollama` e abaixo de `8192 MB`)
  - `H5` (memória Markdown cross-session + redação + prompt injection): **`APROVADO`**
  - `H6` (política `opencode.kaggle.json` + bloqueio SSRF/HTTP remoto): **`APROVADO`**
  - `H7` (contratos Gateway/Worker presentes e desacoplados): **`APROVADO`**
  - `H8` (backup `.tar.gz`, SHA-256, restauração, redação e anti-duplicação): **`APROVADO`**
  - `H9` (telemetria de hardware): **`APROVADO`**

### Regressão completa (8 suítes, `set -euo pipefail`)

- `kaggle_brain/tests`: **6** aprovados, **0** falhas (`1.081s`) — inclui teste ponta a ponta H1–H9 sobre servidores stub HTTP loopback reais e teste de adulteração SHA-256 (`BackupIntegrityError`).
- `brain/lab/tests`: **6** aprovados, **0** falhas (`0.008s`).
- `brain/tests`: **37** aprovados, **0** falhas (`4.811s`).
- `health_monitor/tests`: **13** aprovados, **0** falhas (`7.353s`).
- `commerce/tests`: **5** aprovados, **0** falhas (`0.020s`).
- `gateway_bridge/tests`: **27** aprovados, **0** falhas (`24.693s`).
- `kaggle_worker/tests`: **79** aprovados, **0** falhas, **7** skips esperados (`8.532s`).
- `scripts/ci`: **54** aprovados, **0** falhas (`8.176s`).
- **Total:** **227 testes aprovados, 0 falhas, 7 skips esperados**.
- `py_compile`, `compile_applet`, `lint_applet` (`tsc --noEmit`): **OK**.
- Varredura de segredos em `kaggle_brain/`: apenas chaves sintéticas `sk-fake*`/`sk-superSecret*` usadas para comprovar redação (nenhum segredo real).

## 6. Segurança, persistência e como a Gemini trabalha com o cérebro

- **Segurança:** `opencode.kaggle.json` bloqueia shell (`bash`), escrita (`edit`), rede (`webfetch`/`websearch`), subagentes (`task`), diretórios externos e `doom_loop`. Serviços sobem exclusivamente em `127.0.0.1` com senha efêmera em memória (`allow_public_tunnel: false`, `enable_local_env: false`, zero acesso direto ao banco).
- **Persistência sem reinstalação manual:** `/kaggle/working/eda_brain_state/` + backup `.tar.gz` com manifesto SHA-256 em `/kaggle/working/eda_brain_backups/`. Ao salvar o Output como Dataset privado ou versão do notebook, a sessão seguinte restaura tudo automaticamente (com merge monotônico e `MissionLedger` anti-duplicação).
- **Comunicação Gemini ↔ Cérebro:** o AI Studio não possui acesso direto automático ao Kaggle; enquanto não existir uma ponte HTTPS privada autenticada (sem túnel público inseguro), o fluxo seguro é o `MissionLedger` sanitizado + artefato JSON `artifacts/<SESSION_ID>_h1_h9_evidence.json`.

## 7. Limitações do Kaggle e como iniciar em nova sessão

- **Limitações:** sessões de até ~12 h (planejadas em 9 h com checkpoint em 7 h), `/kaggle/working` efêmero se não salvo como Output/Dataset, Internet exige conta verificada por telefone e GPU T4 x2 tem cota semanal limitada (~30 h).
- **Como iniciar em nova sessão no Kaggle existente (`claudiorobertomelo/notebook47bff6217d`):**
  1. Ativar **Internet: ON** nas configurações do notebook (avaliar GPU T4 x2 apenas se necessário).
  2. Clonar/atualizar o repositório em `/kaggle/working/eda_repo`.
  3. Executar uma única célula:
     ```python
     ENABLE_INTERNET_INSTALL = True
     ENABLE_START_SERVICES = True
     ENABLE_LIVE_CHAT = True
     SESSION_ID = "kaggle-brain-h1-h9-001"
     exec(open("/kaggle/working/eda_repo/kaggle_brain/run_kaggle_brain_cell.py").read())
     ```
  4. Salvar o backup `.tar.gz` + manifesto SHA-256 gerado em `/kaggle/working/eda_brain_backups/` e compartilhar `artifacts/<SESSION_ID>_h1_h9_evidence.json` para auditoria.

## 8. Integridade de arquivos (SHA-256)

**Arquivos protegidos intactos (idênticos à REV22.4/REV23):**

- `opencode.json`: `ae8ed5ca471d20849d019e69e70ad3fa2908304e18ce0943b0e4ff7bd3d085b9`
- `brain/ollama/Modelfile.qwen3-1.7b-32k`: `5a3355bed7a92b54512c2a4ad4aa11543f6962f35090b1dfae3190650c3fcd81`
- `brain/opencode_bridge.py`: `10fb1fce1ca7ec24d56fd648a030e3849931c4989dcc6015e5b7d66376677d5c`
- `brain/tests/test_brain_and_memory.py`: `04b1fc369492ab9f94c4532183c581be284104393f0ebf4effc8f24ace3a4800`
- `kaggle_worker/config/kaggle_sync_manifest.json`: `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043`
- `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb`: `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1`

**Novos arquivos `kaggle_brain/`:**

- `kaggle_brain/kaggle_brain_config.json`: `f7aaff4fe071ab60e417dbc2d8f1e91711c62946cb00f78b3b9ddb2171cc3225`
- `kaggle_brain/opencode.kaggle.json`: `3d9c2eb24cca1b342288a9c35f856a0363cda1e0cf98d485692d321989661bfa`
- `kaggle_brain/bootstrap_kaggle_brain.py`: `e330f984b478b2ca1063075ceee6afd3d6aaef7b26c81bf426186191e76816dc`
- `kaggle_brain/persistence.py`: `af8a4026bc26dbea0cd40c4eb654cc510133f39d0b7f11d1c1b8cf59d9eca8c8`
- `kaggle_brain/homologation_battery.py`: `1caf6fce43442d2c11f37a46b8726434b7cec9584ff3688087648fd279b94e74`
- `kaggle_brain/run_kaggle_brain_cell.py`: `c4df787a11bb6cca5d28346e5db4f30335f3fa492f82db181bdcdbc759f0a3c0`
- `kaggle_brain/tests/test_kaggle_brain.py`: `5db63c0fe1d69807ca6822877461a4cbc1656e5758aef33ffa03838d0ccc949d`

## 9. Pendências objetivas

- **Execução real dentro do Kaggle (`H1–H4`):** aguarda rodar a célula `run_kaggle_brain_cell.py` no notebook `claudiorobertomelo/notebook47bff6217d` (com Internet ON), pois este sandbox não possui credenciais Kaggle nem `opencode`/`ollama`.
- **Evoluções pós-H3:** `MemSearch`, `Graphiti`, `DBOS Transact TS`, `PostgreSQL`, `MCP SDK TS`, `Playwright`/`Browser Use`/`Stagehand` e ponte HTTPS privada permanente Gemini ↔ Kaggle.
- **Sincronização GitHub:** este ambiente não possui `.git`/token; commit/push devem ser feitos manualmente pelo fundador antes da auditoria do ChatGPT.
