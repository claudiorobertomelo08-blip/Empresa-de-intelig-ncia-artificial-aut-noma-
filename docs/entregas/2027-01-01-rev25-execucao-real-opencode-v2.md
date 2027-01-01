# Revisão 25 — Execução Real do OpenCode v2.7.0, Correção Autônoma de 4 Bugs Críticos e Evolução do Cérebro

## 1. Identificação

- **Data:** `2027-01-01`
- **Repositório oficial:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch:** `main`
- **Notebook Kaggle existente (único autorizado):** `claudiorobertomelo/notebook47bff6217d`
- **Base de continuidade:** REV24 (`2026-12-31-rev24-kaggle-cerebro-real.md`) e REV24.1 (`2027-01-01-rev24-1-execucao-real-kaggle.md`)
- **Commit / `.git` local:** ausente neste sandbox (sem push/commit/merge).

## 2. Diagnóstico real e execução efetiva neste ambiente

### O que foi **realmente instalado e executado**
1. **Binário oficial real do OpenCode instalado localmente (sem sudo):**
   - Origem: `https://opencode.ai/v2/install` (`200 text/plain`), com `--no-modify-path`.
   - Caminho: `/home/appuser/.opencode/bin/opencode`.
   - Versão confirmada: **`opencode v2.7.0`**.
2. **Alcançabilidade de rede verificada ao vivo:**
   - `https://opencode.ai/v2/install` (`HTTP 200`), `https://ollama.com/install.sh` (`HTTP 200`), `https://pypi.org/pypi/kaggle/json` (`HTTP 200`).
   - `https://www.kaggle.com/api/v1/kernels/status` e `https://api.kaggle.com/api/v1/kernels/status` retornam **`HTTP 401`** (API alcançável, autenticação exigida, zero credenciais Kaggle neste sandbox).
3. **Execução real ponta a ponta do servidor `opencode v2.7.0` (`test_rev25_real_opencode_v2_isolation_permissions_and_sse_roundtrip`):**
   - Sobe o processo real `opencode serve` em diretório isolado com `kaggle_brain/opencode.kaggle.json`.
   - Confirma `GET /api/info`, `GET /api/config` (`repo_opencode_json_override=False`, `ask_rules_count=0`), `GET /api/mcp`.
   - Executa `POST /api/session` + `POST /api/session/{id}/prompt` + polling de `GET /api/session/{id}/message` contra um stub SSE local compatível com OpenAI (`/v1/chat/completions`, `text/event-stream`).
   - Comprova em runtime que as ferramentas expostas ao modelo foram reduzidas estritamente para **`["read"]`**.

### O que **NÃO foi executado** (e por quê)
- **Ollama / Qwen3-1.7B reais (H2, H4, H5, H9):** não instalados/baixados neste sandbox (`4096 MB` RAM total, `3456 MB` disponíveis, 0 swap, sem GPU; o gate de segurança mantém `hardware_not_ready` e evita OOM).
- **Execução remota no notebook Kaggle `claudiorobertomelo/notebook47bff6217d` e sincronização de Dataset privado:** não executados porque este ambiente não possui `KAGGLE_USERNAME`/`KAGGLE_KEY`/`KAGGLE_API_TOKEN`, CLI `kaggle`, nem `.git`.

## 3. Quatro bugs reais do OpenCode v2.7.0 descobertos e corrigidos

Executar o binário real revelou 4 incompatibilidades que quebrariam a execução no Kaggle:

1. **Endpoint de health mudou:** `GET /global/health` devolve o **HTML da SPA**, não JSON. O endpoint real é **`GET /api/info`**.
2. **Rotas REST e payload mudaram:** `POST /session` (`405`) e `POST /session/{id}/message` (`404`) foram substituídos por **`POST /api/session`** (`data.id`), **`POST /api/session/{id}/prompt`** (`{"text": ...}`) e polling em **`GET /api/session/{id}/message`**, com autenticação **HTTP Basic** (`opencode:<senha>`).
3. **`opencode.json` da raiz sobrescreve `OPENCODE_CONFIG`:** ao subir o servidor a partir da raiz do repositório, regras `edit` e `webfetch` caem silenciosamente de `"deny"` para `"ask"`. **Correção:** `bootstrap_kaggle_brain.py` agora sobe `opencode serve` com `cwd` isolado (`<state_root>/opencode_workdir`) e audita `GET /api/config` logo após o boot.
4. **Três novas ferramentas v2 (`question`, `skill`, `execute`) escapavam da lista de 15 negações da v1:** sem `"*": "deny"`, ferramentas internas adicionais permaneciam visíveis. **Correção:** `kaggle_brain/opencode.kaggle.json` passou a iniciar com `"*": "deny"` e negar explicitamente `question`, `skill` e `execute`, reduzindo a exposição real para **`["read"]`** (restrito às pastas de fixtures, com segredos negados por último).

## 4. Solução implementada e arquivos alterados (com SHA-256)

| Arquivo | Função | SHA-256 |
|---|---|---|
| `kaggle_brain/opencode_v2_client.py` *(novo)* | Cliente REST real para `opencode v2.7.0` (`/api/info`, `/api/config`, `/api/mcp`, `/api/session`, `/prompt`, `/message`), auditoria de override/`"ask"` e rejeição de HTML. | `73bd4265f983dd33421c8fb271411ebcaa152144b84e8985181e621073aa1021` |
| `kaggle_brain/runtime_health.py` *(novo)* | Monitor de saúde read-only (`collect_runtime_health`), pacote de contexto delimitado/sanitizado com alerta de injeção de prompt (`build_context_packet`), validador fail-closed de manifestos MCP (`validate_mcp_server_manifest`) e blueprint futuro multi-modelo `local_only` (`build_model_router_plan`, externos desabilitados). | `58cbde061160f5d1fdb39d49c6fd195f89b4cd685a33954635439b1ab8fb1383` |
| `kaggle_brain/opencode.kaggle.json` | Endurecido com `"*": "deny"` primeiro + `question`, `skill` e `execute` em `"deny"`. | `256845e80feb0ccb03dc6c860d192e4860ec4aed721d7da7afc57405c2c458df` |
| `kaggle_brain/bootstrap_kaggle_brain.py` | Detecção honesta de `~/.opencode/bin`, `--no-modify-path`, boot em `opencode_workdir` isolado, healthcheck em `/api/info` via `OpenCodeV2Client` e auditoria `/api/config`. | `764eaec8b9311a5392480132daea06b42108417fd36f6d55a34c2707b9c5b55c` |
| `kaggle_brain/homologation_battery.py` | `schema_version: 3`, `mission: REV25-kaggle-brain-homologation-battery`, H6/H7 com `extra_denied_keys`, cliente padrão `OpenCodeV2Client` e bloco `rev25_evolution`. | `73e6eb780927fd8cbccf6ee68d939c5e1e58aa62b29959c24cec74d3b351e0c2` |
| `kaggle_brain/run_kaggle_brain_cell.py` | Snapshot `RUNTIME_HEALTH` ao iniciar serviços e backup pós-bateria `REV25`. | `cd7950046fef9b98e8e8db955e682e37492c0321daeb8d3862dbda176116736f` |
| `kaggle_brain/tests/test_kaggle_brain.py` | Inventário honesto e novo teste real `test_rev25_real_opencode_v2_isolation_permissions_and_sse_roundtrip`. | `747764c1785a6209771903c7779d3c82423869144b6e6aa91700ea6349fbbe42` |
| `kaggle_brain/README.md` | Documentação atualizada para REV25 (`opencode_v2_client.py`, `runtime_health.py` e isolamento v2.7.0). | *(atualizado junto com este relatório)* |
| `brain/lab/validate_lab_policy.py` | Parâmetro opcional `extra_denied_keys` (retrocompatível). | `a99148492eeb61a89ab2d85e21ccea96d0e2df3dade94cbc42025d5eb1df91af` |

### Arquivos protegidos — intactos (SHA-256 conferido)

- `opencode.json`: `ae8ed5ca471d20849d019e69e70ad3fa2908304e18ce0943b0e4ff7bd3d085b9`
- `brain/ollama/Modelfile.qwen3-1.7b-32k`: `5a3355bed7a92b54512c2a4ad4aa11543f6962f35090b1dfae3190650c3fcd81`
- `brain/opencode_bridge.py`: `10fb1fce1ca7ec24d56fd648a030e3849931c4989dcc6015e5b7d66376677d5c`
- `brain/tests/test_brain_and_memory.py`: `04b1fc369492ab9f94c4532183c581be284104393f0ebf4effc8f24ace3a4800`
- `kaggle_worker/config/kaggle_sync_manifest.json`: `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043`
- `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb`: `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1`

## 5. Resultados reais de testes e verificações

- **Suítes Python (8 suítes, `ALL_OK = true`):**
  - `kaggle_brain`: `11` (`0` skipped) — inclui execução real de `opencode v2.7.0`.
  - `brain/lab`: `6` (`0` skipped).
  - `brain`: `37` (`0` skipped).
  - `health_monitor`: `13` (`0` skipped).
  - `commerce`: `5` (`0` skipped).
  - `gateway_bridge`: `27` (`0` skipped).
  - `kaggle_worker`: `79` (`7` skipped esperados).
  - `scripts/ci`: `54` (`0` skipped).
  - **Total: `232` testes aprovados, `0` falhas, `7` skips esperados.**
- **`bootstrap_kaggle_brain.py --dry-run` (`rc=0`):**
  - `opencode`: `status = "instalado"`, `version = "opencode v2.7.0"`, `path = "/home/appuser/.opencode/bin/opencode"`.
  - `ollama` e `qwen3_1_7b`: `status = "pendente"`.
  - `hardware_profile`: `experimental_8k_only`, `NÃO PRONTO`, `safe_for_32k = false` (`4096 MB` RAM).
- **`homologation_battery.py --confirm-live-chat YES` (`rc=0`):**
  - `mission`: `"REV25-kaggle-brain-homologation-battery"`, `schema_version = 3`.
  - `live_blocked_reason`: `"hardware_not_ready"`.
  - `rev25_evolution`: `context_packet_ok = true`, `mcp_manifest_guard_ok = true`, `router_local_only = true`.
  - `rev24_1_matrix`: **H1, H6, H7 (contrato), H8 = `APROVADO`**; **H2, H3, H4, H5, H9 = `NÃO EXECUTADO`** (pendentes de execução no Kaggle com Ollama/Qwen).
- **Varredura de segredos em `kaggle_brain/`:** zero credenciais reais (apenas tokens fictícios de teste prefixados como `sk-fake*` e `sk-superSecret*` para validar redação e bloqueio).
- **Processos pendentes:** nenhum processo `opencode` órfão em execução.

## 6. Limitações concretas e próximo passo único (compatível com celular)

O único bloqueio restante para concluir H2, H3, H4, H5 e H9 em execução real com o **Qwen3-1.7B** é rodar a célula única dentro do notebook Kaggle **`claudiorobertomelo/notebook47bff6217d`**, pois este sandbox não tem credenciais Kaggle nem memória suficiente para os pesos do modelo.

### Passo único no celular / navegador
1. Abra `claudiorobertomelo/notebook47bff6217d` no Kaggle.
2. Em **Settings**, ative **Internet: ON** (opcional: GPU T4 gratuita se disponível na cota).
3. Clone/atualize o repositório em `/kaggle/working/eda_repo` com a pasta `kaggle_brain/` atualizada na REV25 e execute em uma única célula:
   ```python
   ENABLE_INTERNET_INSTALL = True
   ENABLE_START_SERVICES = True
   ENABLE_LIVE_CHAT = True
   ENABLE_PRIVATE_DATASET_SYNC = False  # True se Kaggle Secrets estiver configurado
   SESSION_ID = "kaggle-brain-rev25-001"
   exec(open("/kaggle/working/eda_repo/kaggle_brain/run_kaggle_brain_cell.py").read())
   ```
4. Ao final, salve o Output (**Save Version**) e compartilhe apenas o arquivo sanitizado `artifacts/kaggle-brain-rev25-001_h1_h9_evidence.json` (sem chaves ou tokens).
