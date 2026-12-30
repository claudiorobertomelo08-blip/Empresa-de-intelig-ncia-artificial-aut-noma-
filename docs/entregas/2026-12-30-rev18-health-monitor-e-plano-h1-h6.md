# Revisão 18 — GX IA Health Monitor (Alertas ao Painel Soberano) e Preparação Offline H1–H6 do Cérebro

## 1. Identificação e base aprovada

- **Data:** 2026-12-30
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch de referência:** `main`
- **Baseline REV17 confirmado via GitHub API:**
  - Commit: `70629236e4bd3a809fad63b3431b84a7697cf961`
  - Run `52763614495` (`Homologate Kaggle Worker (Auto, Offline & Safe)`): `completed` / `success` (`2026-12-30T13:52:12Z`)
  - Run `52763614536` (`Homologate Kaggle Worker Runtime (H2 Lock, H3 GUI, H4 Controlled S3)`): `completed` / `success` (`2026-12-30T13:53:55Z`)
- **Notebook oficial Kaggle (intocado):** `claudiorobertomelo/notebook47bff6217d` (`enable_internet: false`, `enable_gpu: false`, `--no-run`)
- **Escopo isolado em duas frentes distintas:**
  - **Frente A:** Auditoria, correção e testes do aviso de saúde operacional do **GX IA Health Monitor** até o **Painel Soberano**.
  - **Frente B:** Auditoria real, matriz de permissões efetivas do OpenCode, plano **H1–H6** e ensaios **100% offline** do cérebro (`OpenCode + Ollama/Qwen + memória + Kaggle Worker`).

---

## 2. Frente A — GX IA Health Monitor e Entrega Verificada ao Painel Soberano

### 2.1 Relatório de auditoria (estado anterior)

Antes da REV18, a busca integral no repositório (`gx ia`, `circuit breaker`, `audit ledger`, `health monitor`, `painel`, `soberano`, `notifica`, `alert`, `quota`, `cota`) confirmou a **ausência total** de implementação de:

- GX IA Health Monitor;
- Circuit Breaker de provedores;
- Audit Ledger dedicado de eventos de saúde;
- pipeline de notificação verificada ao Painel Soberano.

### 2.2 Solução implementada (sob demanda e em memória)

Sem criar monitoramento contínuo em background, sem persistência não aprovada em banco, sem troca real de provedor e sem custos externos:

1. **`health_monitor/models.py` e `health_monitor/__init__.py`:** modelos tipados cobrindo as **6 dimensões** exigidas (`availability`, `quota`, `latency`, `error_rate`, `cost`, `quality`), severidades, estados de `CircuitState`, recibos de entrega (`DeliveryReceipt`), `HealthAlert`, `CircuitBreakerSnapshot` e `AuditEntry`.
2. **`health_monitor/monitor.py`:**
   - `GXHealthMonitor` sob demanda em memória;
   - `ProviderCircuitBreaker` com abertura em indisponibilidade/erros recorrentes e registro explícito da decisão de fallback (sem trocar provedor real);
   - `SanitizedAuditLedger` reutilizando `kaggle_worker.safety.redact_text` / `redact_mapping`;
   - `SovereignPanelInbox` com **verificação de entrega por read-back (`confirm_visible`)**: o alerta só é marcado como `delivered_to_panel` após confirmação de visibilidade no inbox; falhas de sink nunca reportam sucesso;
   - deduplicação por fingerprint e ciclo de recuperação (`recovery`) com visibilidade preservada para incidentes distintos.
3. **`health_monitor/cli.py`:** CLI JSON `status` e `evaluate` (stateless). Em `evaluate`, retorna honestamente `delivery_mode: "pending_server_panel_handoff"` porque a confirmação final de exibição no Painel ocorre no servidor (`server.ts`). *(Limitação explícita: como a CLI é stateless por requisição, a deduplicação e recuperação completas com estado vivem na API Python `GXHealthMonitor` e nos testes unitários; o servidor `server.ts` armazena alertas em memória indexados por `alert_id` e realiza read-back antes de marcar `delivered_to_panel`.)*
4. **`server.ts`:** rotas protegidas por `requireAdmin`:
   - `GET /api/health-monitor/overview`
   - `POST /api/health-monitor/evaluate` (read-back no inbox em memória antes de confirmar entrega)
   - `POST /api/health-monitor/acknowledge`
   - `health_monitor.cli` adicionado a `ALLOWED_MODULE_COMMANDS`.
5. **`src/components/HealthMonitorSection.tsx` e `src/App.tsx`:** aba **Saúde** com contador de alertas não reconhecidos `(N)`, simulações reproduzíveis sob demanda (incluindo falha de entrega), lista de alertas verificados com severidade/componente/estado do Circuit Breaker/fallback/recibo, botão de reconhecimento, tabela de Circuit Breakers e Audit Ledger sanitizado em memória.
6. **`.github/workflows/homologate_kaggle_worker.yml`:** gatilhos para `health_monitor/**`, `src/App.tsx` e `src/components/HealthMonitorSection.tsx`, etapa `reg_health` e linha correspondente no resumo.

### 2.3 Testes da Frente A (`health_monitor/tests/test_health_monitor.py`)

**10/10 aprovados** cobrindo todos os cenários obrigatórios: provedor saudável sem alerta, indisponibilidade com abertura de Circuit Breaker e registro de fallback, latência excessiva, limite de cota, erros recorrentes, custo crítico e baixa qualidade, encaminhamento ao Painel Soberano, exibição confirmada por read-back, 5 modos de falha de entrega (nunca reportando sucesso), deduplicação/incidentes distintos/recuperação/recorrência, redação de segredos no ledger e saída honesta da CLI.

---

## 3. Frente B — Auditoria do Cérebro, Permissões Efetivas OpenCode e Plano H1–H6

### 3.1 Classificação honesta do estado atual

| Componente | Classificação real | Evidência objetiva |
|---|---|---|
| Gateway HTTPS mínimo (`gateway_bridge/`) | `implementado_e_testado` | 6 rotas worker + rotas OpenCode, separação de tokens, validação estrita e auditoria sanitizada |
| Memória episódica provisória (`EpisodicMarkdownStore`) | `implementado_e_testado` | Escrita/reabertura em Markdown com redação de segredos e deduplicação SHA-256 (sem índice vetorial) |
| Ciclo de sessão Kaggle 9h/7h + backup SHA-256 + fail-closed REV17 | `implementado_e_testado` | `start-session`, `maybe-backup`, `verify`, `restore`, `previous_session_clock.json` e rejeição `session_clock_identity_mismatch` |
| GX IA Health Monitor (Frente A REV18) | `implementado_e_testado` | Sob demanda em memória, CircuitBreaker, AuditLedger sanitizado e confirmação read-back |
| Bridge OpenCode HTTP + Ollama/Qwen3-1.7B (`brain/opencode_bridge.py`) | `implementado_sem_runtime_real` | Testado com dublês locais; binários ausentes neste sandbox e `--live-chat` não executado na REV18 |
| Notebook e manifesto Kaggle (`claudiorobertomelo/notebook47bff6217d`) | `apenas_preparado` | Modo privado, `--no-run`, `enable_internet: false`, `enable_gpu: false`; zero execução remota |
| MemSearch (`zilliztech/memsearch` + Milvus Lite) | `inexistente_ou_bloqueado` | Apenas contrato e armazenamento Markdown provisório; índice vetorial não operacional |
| Graphiti (`getzep/graphiti` — FalkorDB vs Neo4j) | `inexistente_ou_bloqueado` | Apenas contrato; escolha FalkorDB vs Neo4j e container aguardam decisão do fundador |
| DBOS Transact + PostgreSQL | `inexistente_ou_bloqueado` | `SQLiteTaskStore` é provisório; DBOS/PostgreSQL indisponível neste sandbox |
| Binários locais `opencode` e `ollama` | `inexistente_ou_bloqueado` | Não instalados no PATH deste ambiente |

### 3.2 Matriz de permissões efetivas do OpenCode (auditoria real)

`opencode.json` **não foi alterado** nesta revisão (somente auditado).

| Categoria | `opencode.json` | Enviado no payload HTTP da bridge? | Enforcement runtime verificado? | Avaliação efetiva |
|---|---|---|---|---|
| `bash` | `deny` | Não | Não (`opencode` ausente) | Declarado como `deny`, não comprovado em runtime |
| `edit` | `ask` | Não | Não (`opencode` ausente) | **Risco:** `ask` ≠ `deny` em modo headless (`opencode serve`) |
| `webfetch` | `ask` | Não | Não (`opencode` ausente) | **Risco:** `ask` ≠ `deny` em modo headless (`opencode serve`) |
| `read`, `write`, `glob`, `grep`, `mcp`, `external_directory`, `task`, `todowrite` | omitido (default) | Não | Não (`opencode` ausente) | Depende do padrão interno do OpenCode |

**5 lacunas concretas registradas por `prepare_homologation_h1_h6.py`:**

1. Ferramenta `edit` usa `ask` em `opencode.json` (não `deny`), podendo travar ou exigir decisão em modo headless `opencode serve`.
2. Ferramenta `webfetch` usa `ask` em `opencode.json` (não `deny`), podendo travar ou exigir decisão em modo headless `opencode serve`.
3. Categorias omitidas em `opencode.json` (`read`, `write`, `glob`, `grep`, `mcp`, `external_directory`, `task`, `todowrite`) dependem do default do OpenCode.
4. `brain/opencode_bridge.py` aplica `_MODE_PREFIXES` apenas no prompt e não envia política de permissões/ferramentas no corpo de `POST /session/{id}/message`.
5. Binário `opencode` ausente neste sandbox: o enforcement real em runtime não pode ser comprovado aqui.

**Proteções já existentes em `brain/opencode_bridge.py`:** `validate_service_url()` (loopback HTTP ou HTTPS remoto apenas, bloqueia credenciais embutidas, metadata endpoints e URLs de banco), `_NoRedirectHandler` e `redact_text()`.

### 3.3 Plano H1–H6 e resultados dos ensaios offline (`brain/scripts/prepare_homologation_h1_h6.py`)

| Etapa | Escopo | Status nesta revisão | Evidência / restrição |
|---|---|---|---|
| **H1** | Diagnóstico read-only + permissões efetivas OpenCode | `prepared_offline_ok` | `inspect_system_prerequisites()` + auditoria de `opencode.json`/bridge; zero `--live-chat`, zero rede |
| **H2** | Gateway HTTPS mínimo (contrato offline) | `passed_offline_contract` | 6 rotas worker + rotas OpenCode, `demo_noop` aceito, chave proibida/`evil.example.org`/`shell_exec`/tokens iguais/ausência de TLS rejeitados, redação em auditoria OK; zero túneis |
| **H3** | Conversa real assistida OpenCode → Ollama/Qwen | `prepared_not_executed` | Prompt seguro e checklist de metadados prontos; **`--live-chat` NÃO executado** na REV18 |
| **H4** | Memória episódica provisória (`write → close → reopen → retrieve`) | `passed_offline_rehearsal` | Persistência em temp-dir após reabertura, deduplicação SHA-256 e redação em disco (`api_key=...`); `memsearch_operational=false`, `graphiti_operational=false`, `durable_production_backend_ready=false` |
| **H5** | Integração Kaggle Worker (`demo_noop` e travas) | `prepared_not_executed` | `claudiorobertomelo/notebook47bff6217d`, hashes e travas (`enable_internet=false`, `enable_gpu=false`, `push_mode=no_run`, `auto_run_enabled=false`, `allow_create_new_notebook=false`) conferidos; **zero execução remota** |
| **H6** | Continuidade, backup 7h, restore e identidade fail-closed | `passed_offline_rehearsal` | `start-session` → `maybe-backup` 7h → `verify` → `restore` (`previous_session_clock.json` preservado sem herdar `session_clock.json`) → `check-resume` bloqueando tarefa concluída → `session_clock_identity_mismatch` fail-closed |

**Nota adicional de segurança descoberta no ensaio H2/H4 (sem alterar `kaggle_worker/src/kaggle_worker/safety.py`):** a regex `_KV_SECRET_RE` em `safety.py` usa `\b` imediatamente antes de `api[_-]?key`, portanto casa `api_key=...` e `Bearer ...`, mas **não** casa variantes prefixadas por underscore como `OPENAI_API_KEY=...`. Recomenda-se endurecer essa regex em revisão futura autorizada.

---

## 4. Verificação local consolidada

- `health_monitor/tests`: **10 OK**
- `brain/tests`: **17 OK** (9 anteriores + 8 novos de H1–H6)
- `commerce/tests`: **5 OK**
- `gateway_bridge/tests`: **27 OK**
- `kaggle_worker/tests`: **78 OK (`skipped=7`)**
- `scripts/ci`: **54 OK**
- **Total Python:** **191 testes aprovados, 0 falhas (`7 skipped` esperados)**
- `python3 -m kaggle_worker.homologation`: **`4 passed / 4 passed_with_pending / 0 failed`**
- `python3 brain/scripts/prepare_homologation_h1_h6.py`: **`ok=True`**, `live_chat_executed=False`, `remote_kaggle_executed=False`, `network_calls_made=False`, `enable_local_env=False`, **`GAPS=5`**
- `compile_applet` (Vite build): **Build succeeded**
- `lint_applet` (`tsc --noEmit`): **Linting completed successfully**
- `py_compile`: **`PY_COMPILE_OK`**
- `bash -n`: **`BASH_OK`**
- Varredura de segredos: **`NO_SECRETS`**

---

## 5. Arquivos criados/modificados e SHA-256

| Arquivo | Status | SHA-256 |
|---|---|---|
| `health_monitor/__init__.py` | criado (Frente A) | `b24763953fd7be3d938a8c8ce16e7a984ea011e55ef9b34fb17a3657aa426ed0` |
| `health_monitor/models.py` | criado (Frente A) | `c58328f316ecacd94cf3dcaa57c553d9751bb9f48d26811b16ba0190a40698d3` |
| `health_monitor/monitor.py` | criado (Frente A) | `2750305eeae7b47ad99be2aea6b003dd8fe5eb9a6a3332e84e224d5faf734bfe` |
| `health_monitor/cli.py` | criado (Frente A) | `e954d15b05e58075899faf80a0922bd3b761293d9de3ed1512a02d4c1f156be3` |
| `health_monitor/tests/test_health_monitor.py` | criado (Frente A) | `92f64a31c73429e82885b18995c5ebfd81c6db6eaa9e2efa20be4aca5d163ca5` |
| `server.ts` | modificado (Frente A) | `2b51bdb3b27c48f7057ae71b7818ea2f5308f0f1e0515357e6d31446385a9869` |
| `src/App.tsx` | modificado (Frente A) | `a7d43a837ecf43b8059c68ecbe990c72340ad4e91fde5c2fdfaec590922c07f6` |
| `src/components/HealthMonitorSection.tsx` | criado (Frente A) | `2f96ea33162bd9a37807b6f08fad0e3a5078ac03bd375c7273d9b40bf52abdb1` |
| `.github/workflows/homologate_kaggle_worker.yml` | modificado (Frente A) | `f32e42d8633c1d2f8de1b2ba316b1b018d22f499a5c72a3bd7a21435ab009682` |
| `brain/scripts/prepare_homologation_h1_h6.py` | criado (Frente B) | `bf53f6a4516d9b53f4922435e612e76975dc38b504eac94078108e2c623a43fe` |
| `brain/tests/test_homologation_h1_h6.py` | criado (Frente B) | `e03cbd14abdacdf74a1e5ad299058a43759bf5ff4196784576f6a139a52136d3` |
| `kaggle_worker/config/kaggle_sync_manifest.json` | **intocado** | `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043` |
| `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` | **intocado** | `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1` |

---

## 6. Limitações, travas preservadas e próximos passos objetivos

- **Travas mantidas:** sem commit/push/merge/aprovação de PR; sem `--live-chat`; sem execução remota no Kaggle; `enable_internet: false`, `enable_gpu: false`, `--no-run`; sem `--enable_local_env`, túneis, troca real de provedor ou custos externos; nenhum segredo em código ou logs.
- **Pendências externas/autorizações:**
  1. Sincronização manual da REV18 pelo fundador para `main` e execução do CI no GitHub Actions.
  2. Autorização explícita para endurecer `opencode.json` (substituir `ask` por `deny` e cobrir categorias omitidas) e ajustar `_KV_SECRET_RE` em `kaggle_worker/src/kaggle_worker/safety.py` para prefixos com underscore (`OPENAI_API_KEY=`).
  3. Execução assistida de **H3** (`bash brain/scripts/check_brain_runtime.sh --live-chat`) apenas na máquina do fundador com OpenCode + Ollama ativos.
  4. Decisão do fundador entre **FalkorDB** e **Neo4j** (Graphiti), instalação futura de `memsearch`/Milvus Lite e provisionamento futuro de DBOS Transact + PostgreSQL.
