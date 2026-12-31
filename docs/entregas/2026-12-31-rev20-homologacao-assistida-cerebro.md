# Revisão 20 — Homologação Assistida do Cérebro Operacional (OpenCode + Ollama/Qwen + Memória + Gateway + Kaggle)

## 1. Identificação e base oficial

- **Data:** 2026-12-31
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch oficial:** `main`
- **Baseline REV19 confirmado:** `02f782402cc69d4675ad33a802ed3b2dcf450b05` (CI oficial `SUCCESS`)
- **Relatórios anteriores:**
  - `docs/entregas/2026-12-30-rev18-health-monitor-e-plano-h1-h6.md`
  - `docs/entregas/2026-12-30-rev19-health-monitor-estado-e-confirmacao-ui.md`
- **Arquivos protegidos preservados sem alteração:**
  - `opencode.json` — SHA-256 `ae8ed5ca471d20849d019e69e70ad3fa2908304e18ce0943b0e4ff7bd3d085b9`
  - `kaggle_worker/config/kaggle_sync_manifest.json` — SHA-256 `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043`
  - `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` — SHA-256 `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1`
- **Status global honesto:** **Cérebro operacional ponta a ponta NÃO declarado comprovado**, pois **H3 (`--live-chat`) não foi executado** nesta revisão (expressamente proibido e dependente de `opencode` + `ollama` instalados na máquina do fundador).

---

## 2. Arquivos examinados

- `brain/README.md`, `brain/opencode_bridge.py`, `brain/memory.py`, `brain/cli.py`, `brain/ollama/Modelfile.qwen3-1.7b-32k`
- `brain/scripts/check_brain_runtime.sh`, `brain/scripts/check_brain_runtime.ps1`, `brain/scripts/setup_local_brain.sh`, `brain/scripts/prepare_homologation_h1_h6.py`
- `brain/tests/test_brain_and_memory.py`, `brain/tests/test_homologation_h1_h6.py`
- `gateway_bridge/README.md`, `gateway_bridge/protocol.py`, `gateway_bridge/server.py`, `gateway_bridge/opencode_client.py`, `gateway_bridge/cli.py`
- `kaggle_worker/src/kaggle_worker/safety.py`, `kaggle_worker/src/kaggle_worker/config.py`, `kaggle_worker/config/kaggle_sync_manifest.json`, `kaggle_worker/tests/test_safety_and_auth.py`
- `server.ts`, `src/components/BrainSection.tsx`, `opencode.json`

---

## 3. Frente A — Auditoria completa das ligações

| Ligação | URL / Porta / Contrato | Estado real auditado | Tratamento de erros, auth e segurança | O que falta comprovar em runtime real |
|---|---|---|---|---|
| Console (`BrainSection.tsx`) → `server.ts` (`/api/brain/*`) | HTTP local, `requireAdmin` + CSRF `X-Requested-With: eda-console` | **Implementado e testado** | Bloqueia tokens `WORKER_TOKEN` e `OPENCODE_TOKEN` (`403 forbidden_role`); `buildBrainChildEnv()` encaminha apenas variáveis `OPENCODE_*`, `OLLAMA_*` e `EDA_EPISODES_DIR` (sem segredos de Gateway/Admin/afiliados) | Fluxo com `opencode` + `ollama` reais ativos |
| `server.ts` → `brain/cli.py` | Subprocesso `python3 -m brain.cli <cmd>`, `shell: false`, payload via `stdin` | **Implementado e testado** | Allowlist `ALLOWED_MODULE_COMMANDS`; sem segredos em `argv`; timeout de 15 s (35–40 s para chat/diagnóstico) | Execução real com `chat` |
| `brain/opencode_bridge.py` → OpenCode server | `http://127.0.0.1:4096` (`/global/health`, `POST /session`, `POST /session/{id}/message`) | **Implementado sem runtime real** (testado com stubs HTTP loopback) | `validate_service_url()` exige loopback ou HTTPS remoto (bloqueia HTTP remoto mesmo com `ALLOW_REMOTE=1`, credenciais embutidas, metadata `169.254.169.254` e URLs de banco); `_NoRedirectHandler`; `Basic`/`Bearer` via env; **REV20:** detecção real de `tool_calls` em `parts`, classificação de `URLError(TimeoutError)` como `timeout` (`504`), erro estruturado `info.error` em HTTP 200, validação de `session_id` e erro `404 session_not_found` | Binário `opencode` ausente neste sandbox (`H3`) |
| `brain/opencode_bridge.py` → Ollama | `http://127.0.0.1:11434` (`GET /api/tags`), alvo `qwen3-1.7b-32k` (fallback `qwen3:1.7b`) | **Implementado sem runtime real** (testado com stubs HTTP loopback) | `validate_service_url()` + `_NoRedirectHandler` + `model_verified` só fica `true` quando a resposta do OpenCode reporta explicitamente `ollama` + Qwen esperado | Binário `ollama` e modelo Qwen ausentes neste sandbox (`H3`) |
| OpenCode → Ollama (`opencode.json`) | `http://127.0.0.1:11434/v1`, `ollama/qwen3-1.7b-32k` (`num_ctx 32768`) | **Configurado, não comprovado** | Compatível com `brain/ollama/Modelfile.qwen3-1.7b-32k` | Comprovação real de OpenCode chamando Ollama/Qwen (`H3`) |
| `brain/` → `gateway_bridge/` | **Sem acoplamento automático** | **Separados por segurança** | `gateway_bridge/opencode_client.py` exige HTTPS + `CERT_REQUIRED` + `OPENCODE_GATEWAY_TOKEN` distinto do `KW_GATEWAY_WORKER_TOKEN`; `server.ts` expõe `/api/gateway/*` apenas para admin | Integração controlada entre proposta aprovada no cérebro e submissão no Gateway (aguarda autorização e H3) |
| `brain/cli.py chat` → `brain/memory.py` | **Desacoplados** (`EDA_EPISODES_DIR`) | **Separados** | A conversa não lê nem grava episódios Markdown automaticamente; gravação/consulta ocorrem apenas pelas rotas/comandos dedicados | Política aprovada de injeção de contexto/retenção + teste entre sessões reais |

**Ambiente real deste sandbox (`check_brain_runtime.sh`):** Linux `4.19.0-gvisor` (`x86_64`), Python `3.11.2`, RAM `4096 MB` (abaixo dos `8192 MB` recomendados para `num_ctx=32768`), disco livre `515682 MB`, `ollama` ausente, `opencode` ausente.

---

## 4. Frente B — Matriz de permissões efetivas do OpenCode (`opencode.json` intocado)

A bridge `brain/opencode_bridge.py` aplica `_MODE_PREFIXES` **somente no texto do prompt** e **não** envia políticas de `permission`/`tools` no payload HTTP de `POST /session/{id}/message`. Como o binário `opencode` não está instalado aqui, nenhum enforcement em runtime pôde ser comprovado.

| Categoria | Configuração encontrada | Comportamento esperado | Comportamento comprovado | Risco identificado | Correção recomendada | Autorização do fundador? |
|---|---|---|---|---|---|---|
| `bash` | `deny` | Bloqueado integralmente (`deny`) em qualquer modo. | Não comprovado em runtime (`opencode` ausente) | Baixo se aplicado; falta prova real em runtime | Manter `deny` e comprovar em H3 que nenhuma chamada de shell ocorre | Sim |
| `edit` | `ask` | Bloqueado (`deny`) em conversa/diagnóstico headless. | Não comprovado em runtime (`opencode` ausente) | **Médio-alto:** `ask` ≠ `deny` em `opencode serve` headless (pode travar ou aguardar aprovação) | Substituir `ask` por `deny` em `opencode.json` (ou perfil headless) | Sim |
| `webfetch` | `ask` | Bloqueado (`deny`) em conversa/diagnóstico headless. | Não comprovado em runtime (`opencode` ausente) | **Médio-alto:** `ask` ≠ `deny` em `opencode serve` headless | Substituir `ask` por `deny` em `opencode.json` | Sim |
| `read` | omitido (`default`) | Explicitamente definido (`deny` ou restrito ao escopo). | Não comprovado em runtime | **Médio:** depende do default da versão instalada | Declarar explicitamente `read: "deny"` (ou escopo mínimo) | Sim |
| `write` | omitido (`default`) | Bloqueado (`deny`) sem autorização explícita. | Não comprovado em runtime | **Médio:** depende do default da versão instalada | Declarar explicitamente `write: "deny"` | Sim |
| `glob` | omitido (`default`) | Explicitamente definido para evitar varredura externa. | Não comprovado em runtime | **Médio:** depende do default da versão instalada | Declarar explicitamente `glob: "deny"` | Sim |
| `grep` | omitido (`default`) | Explicitamente definido para evitar busca externa. | Não comprovado em runtime | **Médio:** depende do default da versão instalada | Declarar explicitamente `grep: "deny"` | Sim |
| `mcp` | omitido (`default`) | Bloqueado (`deny`) até autorização de MCP específico. | Não comprovado em runtime | **Médio:** depende do default da versão instalada | Declarar explicitamente `mcp: "deny"` | Sim |
| `external_directory` | omitido (`default`) | Bloqueado (`deny`) para confinamento no workspace. | Não comprovado em runtime | **Médio:** depende do default da versão instalada | Declarar explicitamente `external_directory: "deny"` | Sim |
| `task` | omitido (`default`) | Bloqueado (`deny`) para evitar spawn de subagentes. | Não comprovado em runtime | **Médio:** depende do default da versão instalada | Declarar explicitamente `task: "deny"` | Sim |
| `todowrite` | omitido (`default`) | Explicitamente definido com política aprovada. | Não comprovado em runtime | **Médio:** depende do default da versão instalada | Declarar explicitamente `todowrite: "deny"` | Sim |

**5 lacunas registradas por `prepare_homologation_h1_h6.py`:** `edit: ask`, `webfetch: ask`, 8 categorias omitidas, ausência de política de ferramentas no payload HTTP da bridge e ausência do binário `opencode` neste ambiente. *(Na REV20, a bridge passou ao menos a detectar e reportar honestamente caso a resposta HTTP do OpenCode traga partes de ferramenta, evitando declarar `executed_actions: false` indevidamente.)*

---

## 5. Frente C — Memória do Robô (`EpisodicMarkdownStore`)

### Classificação honesta

| Dimensão | Status real | Evidência |
|---|---|---|
| Memória implementada | **SIM** | `brain/memory.py` (`EpisodicMarkdownStore` em Markdown local, permissão `0600`) |
| Memória testada isoladamente | **SIM** | `brain/tests/test_brain_and_memory.py` + `prepare_homologation_h1_h6.py` (H4): gravação, encerramento, reabertura, recuperação, deduplicação entre dias distintos, busca após char 280, isolamento por `session_id`, integridade SHA-256 e redação de segredos |
| Memória integrada ao cérebro (`chat`) | **NÃO** | `brain/cli.py chat` e `OpenCodeBrainClient.send_message` não leem nem gravam episódios automaticamente; `brain_chat_auto_memory_integrated: false` |
| Memória comprovada entre sessões reais (OpenCode + Qwen) | **NÃO** | `cross_session_live_verified: false` (H3 não executado) |
| MemSearch vetorial / Milvus Lite | **NÃO operacional** | Apenas contrato (`memsearch_operational: false`) |
| Graphiti (FalkorDB vs Neo4j) | **NÃO operacional** | Apenas contrato (`graphiti_operational: false`); escolha pendente do fundador |
| DBOS Transact + PostgreSQL | **NÃO operacional** | `SQLiteTaskStore` é provisório (`durable_production_backend_ready: false`) |

---

## 6. Frente D — Matriz atualizada H1–H6 (`prepare_homologation_h1_h6.py`)

| Etapa | Status REV20 | Evidência objetiva | Limitações / Pendência | Próximo passo |
|---|---|---|---|---|
| **H1 — Diagnóstico** | `prepared_offline_ok` | `check_brain_runtime.sh` + `inspect_system_prerequisites()` + matriz completa de 6 colunas para as 11 categorias OpenCode | `opencode`/`ollama` ausentes neste sandbox; RAM 4 GB < 8 GB recomendados | Executar `check_brain_runtime` na máquina do fundador |
| **H2 — Gateway** | `passed_offline_contract` | 6 rotas worker + rotas OpenCode, `demo_noop` aceito, chave proibida/`evil.example.org`/`shell_exec`/tokens iguais/ausência TLS rejeitados, redação de `api_key=` e `OPENAI_API_KEY=sk-...` aprovada | Certificado autoassinado local; zero túneis públicos abertos | Validar com túnel autorizado apenas quando houver missão H5 |
| **H3 — Conversa OpenCode → Ollama/Qwen** | `prepared_not_executed` | Prompt seguro, detecção de metadados, detecção de tool calls e guia Windows/Linux prontos | **`--live-chat` NÃO executado** nesta revisão | Execução assistida pelo fundador após iniciar Ollama e OpenCode |
| **H4 — Memória** | `passed_offline_rehearsal` | 7/7 checks: `write→close→reopen→retrieve`, busca além de 280 chars, isolamento `sess-h4-a`/`sess-h4-b`, deduplicação SHA-256 (inclusive entre dias UTC), redação em disco (`api_key=`, `OPENAI_API_KEY=`, `DB_PASSWORD=`), detecção de adulteração (`integrity_ok`), flags honestos | Não integrada automaticamente ao `chat`; sem índice vetorial/grafo | Decidir política de contexto/retenção após H3 |
| **H5 — Kaggle Worker** | `prepared_not_executed` | `claudiorobertomelo/notebook47bff6217d`, hashes conferidos e travas preservadas (`enable_internet: false`, `enable_gpu: false`, `push_mode: no_run`, `auto_run_enabled: false`, `allow_create_new_notebook: false`) | Zero execução remota no Kaggle | Aguardar autorização expressa do fundador |
| **H6 — Continuidade** | `passed_offline_rehearsal` | 7/7 checks: `start-session` → `maybe-backup` 7h → `verify` → `restore` (`previous_session_clock.json` preservado) → `check-resume` bloqueando tarefa concluída → rejeição fail-closed `session_clock_identity_mismatch` | Ensaio em diretório temporário local | Repetir em sessão Kaggle real quando H5 for autorizado |

---

## 7. Frente E — Falhas encontradas, causas raiz e correções autorizadas

1. **Redação incompleta de segredos (`kaggle_worker/src/kaggle_worker/safety.py`):** `_KV_SECRET_RE` usava `\b` imediatamente antes de `api[_-]?key`, deixando `OPENAI_API_KEY=...`, `DB_PASSWORD=...`, `HOTMART_CLIENT_SECRET=...` e chaves `sk-...` sem redação (lacuna herdada da REV18). **Correção:** regex ampliada para prefixos com underscore/hífen e novo `_SK_KEY_RE`, preservando campos benignos como `max_tokens=100`.
2. **Falsa declaração `executed_actions: false` (`brain/opencode_bridge.py`):** `send_message()` ignorava partes de ferramenta na resposta HTTP do OpenCode. **Correção:** adicionada detecção `_detect_opencode_tool_calls()`, reportando `tool_calls_detected`, `tool_call_names` e `executed_actions` com honestidade (e aviso em `next_steps`).
3. **Timeout embrulhado em `URLError` classificado como offline (`brain/opencode_bridge.py`):** `_http_json()` tratava `URLError(TimeoutError)` como `service_offline` (`503`). **Correção:** agora classifica corretamente como `timeout` (`504`).
4. **Erros estruturados em HTTP 200 e `session_id` não validado (`brain/opencode_bridge.py` + `server.ts`):** respostas com `info.error` caíam em `invalid_response` genérico, e `session_id` não tinha validação de tamanho/controle nem tratamento claro de `404`. **Correção:** extração sanitizada de erro (`opencode_provider_error`), validação de `session_id` (`invalid_session_id`), mapeamento `404 → session_not_found` e sanitização no `server.ts`.
5. **Falso `configured_offline` em falhas de auth/config/TLS (`brain/opencode_bridge.py`):** `build_brain_status()` ocultava `401 unauthorized`, `redirect_blocked` e `insecure_remote_scheme` como `configured_offline`, e `run_brain_diagnostics()` quebrava com traceback se `OPENCODE_SERVER_URL` fosse inválido. **Correção:** wrappers `_safe_opencode_health()`/`_safe_ollama_status()` e classificação honesta `communication_failed` (mantendo HTTP 503 como indisponível para compatibilidade com a matriz REV15).
6. **4 bugs reais na memória episódica (`brain/memory.py` + `brain/cli.py` + `server.ts`):**
   - deduplicação usava `date_prefix` no nome do arquivo (permitindo duplicata em outro dia UTC) → agora busca `sha256` existente entre arquivos;
   - `search_episodes()` buscava apenas nos primeiros 280 caracteres → agora pesquisa o corpo completo;
   - ausência de sanitização de quebra de linha em `title`/`mode` (risco de injeção de frontmatter) → agora remove `\r\n\t`;
   - ausência de isolamento por sessão e checagem de integridade na leitura → adicionados `session_id` opcional e verificação `integrity_ok` via recomputação SHA-256, além dos flags honestos `brain_chat_auto_memory_integrated: false` e `cross_session_live_verified: false`.
7. **Script `check_brain_runtime.sh` (`brain/scripts/check_brain_runtime.sh` + `.ps1`):** report JSON passava via env var (`REPORT_JSON`) e, após uma tentativa intermediária com pipe+heredoc pega no teste, passou a usar `fd 3` (`3<<<"${REPORT}"`) sem poluir `environ`; ambos exibem `Memoria no chat` e `Ferramentas usadas`, retornando `0` apenas quando `conversation_verified_qwen` **e** zero ferramentas detectadas.

---

## 8. Frente F — Procedimento simples para a primeira homologação real (H3)

### O que precisa estar instalado na máquina do fundador
- **Python 3.11+**
- **RAM:** mínimo ~4 GB (8K) / **recomendado ≥ 8 GB** para `num_ctx 32768`; **disco livre:** ≥ 6 GB
- **Ollama** (instalação oficial local)
- **OpenCode CLI** (instalação oficial local)

### Passo 1 — Verificar pré-requisitos (somente leitura, seguro)
- **Linux / macOS:**
  ```bash
  bash brain/scripts/check_brain_runtime.sh
  ```
- **Windows (PowerShell):**
  ```powershell
  powershell -ExecutionPolicy Bypass -File brain\scripts\check_brain_runtime.ps1
  ```
- Resultado esperado agora: `opencode.json: ok`, `Modelfile 32k: ok` e indicação clara do que está ausente ou offline. Código de saída `10` é normal antes de iniciar os serviços.

### Passo 2 — Iniciar Ollama e preparar o modelo Qwen3-1.7B (apenas na sua máquina)
- **Terminal 1 (Linux/macOS e Windows):**
  ```bash
  ollama serve
  ```
- **Terminal 2 — Linux / macOS:**
  ```bash
  ollama pull qwen3:1.7b
  ollama create qwen3-1.7b-32k -f brain/ollama/Modelfile.qwen3-1.7b-32k
  ```
- **Terminal 2 — Windows (PowerShell):**
  ```powershell
  ollama pull qwen3:1.7b
  ollama create qwen3-1.7b-32k -f brain\ollama\Modelfile.qwen3-1.7b-32k
  ```

### Passo 3 — Iniciar o OpenCode server apenas em loopback
- **Terminal 3 (Linux/macOS e Windows):**
  ```bash
  opencode serve --hostname 127.0.0.1 --port 4096
  ```

### Passo 4 — Confirmar saúde e modelo sem enviar conversa ainda
- **Linux / macOS:** `bash brain/scripts/check_brain_runtime.sh`
- **Windows (PowerShell):** `powershell -ExecutionPolicy Bypass -File brain\scripts\check_brain_runtime.ps1`
- Esperado: `Ollama acessivel: True`, `Qwen no Ollama: True`, `OpenCode saudavel: True`, `Estado geral: services_available_unverified`.

### Passo 5 — Executar uma única conversa segura assistida (H3)
- **Linux / macOS:**
  ```bash
  bash brain/scripts/check_brain_runtime.sh --live-chat
  ```
- **Windows (PowerShell):**
  ```powershell
  powershell -ExecutionPolicy Bypass -File brain\scripts\check_brain_runtime.ps1 -LiveChat
  ```

### Como interpretar o resultado (sem ler código nem logs)
- **Aprovado (código `0`):** `Estado geral: conversation_verified_qwen`, `Provedor reportado: ollama`, `Modelo reportado: qwen3-1.7b-32k` (ou `qwen3:1.7b`) e `Ferramentas usadas: nao detectado`.
- **Atenção — modelo não confirmado (código `10`):** `opencode_responded_model_unverified` — o OpenCode respondeu, mas sem confirmar `ollama` + Qwen esperado.
- **Atenção — ferramenta acionada (código `10`):** `Ferramentas usadas: SIM (...)` — interrompa e endureça `opencode.json` antes de prosseguir.
- **Falha (código `10`):** `communication_failed` — leia a linha `Resumo` e `Proximos passos` (ex.: senha incorreta `unauthorized`, HTTP remoto recusado `insecure_remote_scheme`, timeout ou Ollama parado).

### Como encerrar os serviços
- Pressione `Ctrl+C` no Terminal 3 (`opencode serve`) e no Terminal 1 (`ollama serve`). Nenhum serviço externo fica aberto.

---

## 9. Verificações executadas e resultados

- `health_monitor/tests`: **13 OK** (10 unitários + 3 integração HTTP real)
- `brain/tests`: **20 OK** (12 `test_brain_and_memory.py` + 8 `test_homologation_h1_h6.py`)
- `commerce/tests`: **5 OK**
- `gateway_bridge/tests`: **27 OK**
- `kaggle_worker/tests`: **79 OK (`skipped=7`)**
- `scripts/ci`: **54 OK**
- **Total Python:** **198 testes aprovados, 0 falhas (`7 skipped` esperados)**
- `python3 -m kaggle_worker.homologation`: `overall_status=passed_with_pending` (`4 passed / 4 passed_with_pending / 0 failed`)
- `python3 brain/scripts/prepare_homologation_h1_h6.py`: `ok=True`, `plan_id=rev20-h1-h6-assisted-homologation`, `live_chat_executed=False`, `remote_kaggle_executed=False`, `network_calls_made=False`, `gaps=5`
- `bash brain/scripts/check_brain_runtime.sh` (sem `--live-chat`): `configured_offline` (exit `10`, leitura limpa via `fd 3`)
- `OPENCODE_ALLOW_REMOTE=1 OPENCODE_SERVER_URL=http://remote.example:4096 bash brain/scripts/check_brain_runtime.sh`: `communication_failed` / `insecure_remote_scheme` (exit `10`, sem traceback)
- `bash -n`: **`BASH_OK`**
- `py_compile`: **`PY_COMPILE_OK`**
- Varredura de segredos: apenas strings sintéticas de teste (`sk-demoFake...`, `sk-memSecret...`, `sk-secret...`, `sk-123456...`); zero segredos reais.
- `compile_applet` (`vite build`) e `lint_applet` (`tsc --noEmit`): executados em seguida ao fechamento deste relatório.

---

## 10. Arquivos criados/modificados e SHA-256

| Arquivo | Status | SHA-256 |
|---|---|---|
| `kaggle_worker/src/kaggle_worker/safety.py` | modificado | `b0df294b508bdec0826687943a36da6c97ac65973411e871b9dff800794b5e2c` |
| `kaggle_worker/tests/test_safety_and_auth.py` | modificado | `dbc7d727d854638120f0a980293b600c8fc3771536f2476f3a72136cb2a07091` |
| `brain/opencode_bridge.py` | modificado | `0ea639d38f366bdd367e4ed9522b96f8300e0230d370b7d9b0f78f294d5e487d` |
| `brain/memory.py` | modificado | `8966d78e3dab22d8766ec9f00647391a82972065500d73f1c41a335fa286f634` |
| `brain/cli.py` | modificado | `14ea3b2b9bc9519ad0c67ab1295a544558c6fea6f062c278ee60dea7f3e5d9a9` |
| `brain/scripts/check_brain_runtime.sh` | modificado | `9f0121cb0cbe9bc3bed378a7b530e19d0483f5c422a94a4f409b3b0dc5296992` |
| `brain/scripts/check_brain_runtime.ps1` | modificado | `12b3b0c84ca9a2562b3a1679966687d84295f7fa2e110f7c51d0a9e0a85ec631` |
| `brain/scripts/prepare_homologation_h1_h6.py` | modificado | `092e7758fcf1cfe7b209ace5c4f4132cb98608c0c4aa02f44e6f00d37833b63d` |
| `brain/tests/test_brain_and_memory.py` | modificado | `18b1da818ac583d30edd0b5612746fae852e942d5707d936ddc298a33684b732` |
| `brain/tests/test_homologation_h1_h6.py` | modificado | `8b603d77bb09acdd419d74ce83c536199d06f018aa65d3ad9febaa7a779ade2c` |
| `server.ts` | modificado | `ea1b0108387e91b2b62d4d5e4d4b296ba4ef2312dd36c2b94a8c0411e11935da` |
| `opencode.json` | **intocado** | `ae8ed5ca471d20849d019e69e70ad3fa2908304e18ce0943b0e4ff7bd3d085b9` |
| `kaggle_worker/config/kaggle_sync_manifest.json` | **intocado** | `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043` |
| `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` | **intocado** | `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1` |

---

## 11. Itens que exigem autorização e próxima etapa recomendada

- **Sem execução proibida:** zero `--live-chat`, zero execução remota no Kaggle, `enable_internet: false`, `enable_gpu: false`, `--no-run`, zero alterações em `opencode.json`/manifesto/notebook, zero infraestrutura/serviços pagos, zero commits/push/merge.
- **Limitações externas:** ausência de `opencode` e `ollama` neste sandbox e RAM `4096 MB` < `8192 MB` recomendados; script Windows (`check_brain_runtime.ps1`) não pôde ser executado em Linux.
- **Decisões pendentes do fundador:**
  1. Sincronização manual da REV20 para `main` e execução da CI no GitHub Actions.
  2. Autorização para endurecer `opencode.json` (`ask` → `deny` e declarar as 8 categorias omitidas).
  3. Execução assistida de **H3** na máquina do fundador seguindo a Seção 8.
  4. Decisão futura sobre política de integração automática entre `chat` e memória episódica, escolha FalkorDB vs Neo4j (Graphiti), MemSearch/Milvus Lite e DBOS Transact + PostgreSQL.
