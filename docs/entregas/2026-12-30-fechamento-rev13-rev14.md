# Revisão 14 — Fechamento da Revisão 13 (Verificação Ponta a Ponta, HTTPS Remoto, CI e Auditoria do Servidor)

## 1. Identificação

- **Data:** 2026-12-30
- **Repositório oficial:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Baseline oficial da Revisão 13 na `main`:** `9cac585d8d8bdd3ea89efa450bfed135512e27a8`
- **Escopo:** correções pontuais autorizadas sobre os módulos existentes (sem reconstruir módulos aprovados, sem commit/push, sem merge/aprovação/fechamento de PRs, sem execução remota no Kaggle, sem Internet/GPU, sem ações comerciais externas e sem segredos).

## 2. Correções Implementadas

### 2.1 Semântica honesta de conexão e modelo (`brain/opencode_bridge.py` + `src/components/BrainSection.tsx`)

- `build_brain_status()` não declara mais `real_connection: true` nem `connection_state: "connected"` apenas por OpenCode e Ollama responderem separadamente.
  - Quando ambos estão acessíveis e o modelo existe no Ollama, retorna `connection_state: "services_available_unverified"`, `real_connection: false`, `end_to_end_verified: false` e `model_verified: false`, com `verification_detail` explicativo.
- `OpenCodeBrainClient.send_message()` extrai provedor/modelo apenas quando explicitamente reportados pela resposta HTTP do OpenCode (`_extract_opencode_model_metadata`) e valida correspondência com `ollama` + modelo Qwen esperado (`qwen3-1.7b-32k` / `qwen3:1.7b`).
  - Quando a resposta confirma `ollama` + Qwen esperado: `verification_status: "verified_end_to_end_qwen"`, `model_verified: true`.
  - Quando o OpenCode responde sem confirmar metadados ou reportando outro provedor/modelo: `verification_status: "opencode_responded_model_unverified"`, `model_verified: false`.
- `src/components/BrainSection.tsx` remove o rótulo `"Conectado em tempo real"` e exibe fielmente:
  - `"Serviços disponíveis · ponta a ponta não verificado"` (quando acessíveis separadamente);
  - `"OpenCode respondeu · modelo não verificado"` (quando houve resposta real sem confirmação de provedor/modelo);
  - `"OpenCode + Qwen verificado ponta a ponta"` (somente quando a resposta real confirmar provedor `ollama` e modelo Qwen esperado).
- Nenhuma resposta simulada foi criada.

### 2.2 Exigência estrita de HTTPS para conexões remotas (`brain/opencode_bridge.py`)

- `validate_service_url()` mantém `http://` permitido apenas em loopback (`127.0.0.1`, `localhost`, `::1`).
- Qualquer host remoto (não-loopback) passa a exigir **`https://`**, rejeitando `http://` remoto com `error_code: "insecure_remote_scheme"` (`HTTP 400`) **mesmo quando `OPENCODE_ALLOW_REMOTE=1` ou `OLLAMA_ALLOW_REMOTE=1`**.
- Permanecem ativos os bloqueios de redirecionamentos HTTP (`3xx`), credenciais embutidas em URL, endpoints de metadata (`169.254.169.254`, `metadata.google.internal`), IPs link-local e URLs de banco de dados.
- Novos testes adicionados em `brain/tests/test_brain_and_memory.py` comprovando bloqueio de HTTP remoto autorizado, aceitação de HTTPS remoto autorizado e verificação de metadados Ollama/Qwen (match e mismatch).

### 2.3 Inclusão de cérebro e comercial no CI (`.github/workflows/homologate_kaggle_worker.yml`)

- Filtros `push.paths` e `pull_request.paths` expandidos com:
  - `"brain/**"`, `"commerce/**"`, `"opencode.json"`, `"src/components/BrainSection.tsx"`, `"src/components/CommerceSection.tsx"`, `"server.ts"`, `".github/workflows/homologate_kaggle_worker_runtime.yml"` e `".github/workflows/promote_requirements_lock.yml"`.
- Verificação de sintaxe bash expandida para `kaggle_worker/scripts/*.sh brain/scripts/*.sh`.
- Adicionadas duas novas etapas preservando todas as anteriores (`reg_ci`, `reg_gateway`, `reg_worker`):
  - `id: reg_brain` — `python3 -m unittest discover -s brain/tests -p 'test_*.py' -v`
  - `id: reg_commerce` — `python3 -m unittest discover -s commerce/tests -p 'test_*.py' -v`
- Tabela de evidências do workflow atualizada para exibir `scripts/ci`, `gateway_bridge/tests`, `kaggle_worker/tests`, `brain/tests` e `commerce/tests`.
- Preservadas as garantias: `permissions: contents: read`, `persist-credentials: false`, zero Secrets, zero execução remota no Kaggle.

### 2.4 Auditoria e endurecimento da integração do servidor (`server.ts`)

Itens auditados: `runModuleCliJson()`, `buildSanitizedChildEnv()`, `buildBrainChildEnv()`, `buildCommercePresenceEnv()` e todas as rotas `/api/brain/*` e `/api/commerce/*`.

- **Confirmado:** módulos (`brain.cli`, `commerce.cli`) e comandos são literais fixos (não controlados pelo usuário); payloads e mensagens trafegam apenas por `stdin`; `buildSanitizedChildEnv()` isola processos filhos de `CONSOLE_ADMIN_PASSWORD`, `GEMINI_API_KEY` e tokens não pertinentes; `buildCommercePresenceEnv()` repassa apenas marcador `'configured_redacted'` (sem valores reais); todas as rotas `/api/brain/*` e `/api/commerce/*` passam por `requireAdmin`; nenhuma ação externa é executada.
- **Melhorias comprovadas aplicadas:**
  - Allowlist explícita `ALLOWED_MODULE_COMMANDS` em `runModuleCliJson()` + `shell: false` explícito + listener `child.stdin.on('error', ...)` evitando `EPIPE` não tratado.
  - `asPlainObject()` rejeitando arrays em `POST /api/brain/chat`, `/api/brain/memory/episodes`, `/api/commerce/offers`, `/api/commerce/drafts`, `/api/commerce/campaigns`, `/api/commerce/events` e `/api/commerce/gates/:gateId/attempt`.
  - `safeHttpErrorStatus()` limitando códigos de erro retornados ao intervalo `400..599`.
  - Rota `/api/commerce/gates/:gateId/attempt` reforçada para retornar `HTTP 403` (*fail-closed*) mesmo em caso inesperado de `exitCode === 0`.

## 3. Arquivos Alterados e SHA-256

| Arquivo | SHA-256 |
|---|---|
| `brain/opencode_bridge.py` | `641ecab822456d5a6baf87e5477a4c93022b7ad8ee6ac81ab11368061d82c167` |
| `brain/tests/test_brain_and_memory.py` | `814b41ca69541ca09d3882073f2b0b69243fc63971323e398b82c5f537e1e70a` |
| `src/components/BrainSection.tsx` | `625e825ca40062d9e9ce06b04dcedebdb1e5f658caf86e0cf04d7e90e99e0ac6` |
| `.github/workflows/homologate_kaggle_worker.yml` | `eafcbeda106de8d493ea44d0b21b431f7c75e4101af9c26a96959de3aa9e9443` |
| `server.ts` | `b8b06f3d956ce43bf495d8c4bf99b5eb4f63b97bfa1aa10b6a861be8299e718e` |

## 4. Resultados dos Testes e Evidências

| Verificação | Resultado real | Classificação |
|---|---|---|
| `brain/tests` | `Ran 8 tests in 2.088s · OK` (inclui bloqueio HTTP remoto autorizado, HTTPS remoto autorizado, `services_available_unverified` e match/mismatch de metadados Ollama/Qwen) | **Aprovado** |
| `commerce/tests` | `Ran 5 tests in 0.033s · OK` | **Aprovado** |
| `scripts/ci` | `Ran 54 tests in 7.942s · OK` | **Aprovado** |
| `gateway_bridge/tests` | `Ran 27 tests in 23.906s · OK` | **Aprovado** |
| `kaggle_worker/tests` | `Ran 68 tests in 3.462s · OK (skipped=7)` | **Aprovado com pendência externa** (`skipped=7` por ausência de Xvfb/Chromium/GPU/lockfile local) |
| `kaggle_worker.homologation` | `overall_status: passed_with_pending` (`total: 8`, `passed: 4`, `passed_with_pending: 4`, `failed: 0`) | **Aprovado com pendência externa** |
| `bash -n`, checagem do workflow, `tsc --noEmit`, `vite build` e varredura de segredos | `BASH_OK`, `WORKFLOW_OK`, `Linting completed successfully`, `Build succeeded`, `NO_SECRETS` | **Aprovado** |
| Falhas | `0` | **Falhou** (0 itens) |

## 5. Estado Honesto e Pendências Externas (Não Comprovado em Runtime Real)

- **OpenCode + Qwen3-1.7B + Ollama:** **não comprovado em runtime real**. Binários `ollama`/`opencode` estão ausentes e as portas `11434`/`4096` estão offline neste sandbox. Nenhum teste local comprova inferência real do Qwen pelo OpenCode.
- **Conectores de afiliados (Awin, Hotmart, Admitad, Lomadee):** **nenhuma API conectada**, nenhuma conta criada e nenhuma venda/clique real recebido por integração automática. Todos permanecem em `not_configured` (apenas adaptadores, normalizadores e checagem de presença de variáveis de ambiente).
- **MemSearch (memória episódica vetorial):** pacote `memsearch` e índice Milvus Lite ausentes; apenas armazenamento provisório em Markdown com deduplicação SHA-256 está funcional localmente.
- **Graphiti (memória factual/relacional/temporal):** pacote `graphiti-core` e banco de grafo ausentes; decisão entre **FalkorDB** (recomendado para início local leve) e **Neo4j Community** aguarda aprovação do fundador.
- **DBOS Transact + PostgreSQL:** ausentes neste sandbox; `SQLiteTaskStore` e `SQLiteCommerceStore` continuam explicitamente provisórios.
- **Gates comerciais:** `W05` (publicação), `W06` (mensagens) e `W07` (anúncios/gastos) permanecem bloqueados (*fail-closed*, `HTTP 403`).
- **PRs e sincronização:** nenhuma PR foi alterada, aprovada, fechada ou mergeada. A sincronização destes 5 arquivos alterados (+ este relatório e atualização do índice) fica a cargo do fundador.
