# Entrega — Revisão 5: Correção do Protocolo Real H4 (`gui-agents==0.3.2`), Bloqueio de Saída Global no Kaggle e Status Oficial H2/H3

## 1. Identificação

- **Data:** `2026-12-29`
- **Repositório oficial:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch:** `main`
- **Commit de referência:** `04271040451ed89c21bb2b19707855f160922692`
- **Runs oficiais auditados neste commit:**
  - [`52537729160`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52537729160) (`Homologate Kaggle Worker (Auto, Offline & Safe)`) — **`completed/success`**, artefato `kaggle-worker-homologation-52537729160` (ID `18151971589`, `10433` bytes)
  - [`52537729173`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52537729173) (`Homologate Kaggle Worker Runtime (H2 Lock, H3 GUI, H4 Controlled S3)`) — **`completed/failure`** apenas no step 8 (H4), artefato `kaggle-worker-runtime-h2-h3-h4-52537729173` (ID `18152745032`, `245693` bytes, expira em `2027-01-12T14:11:00Z`)
    - **H2 (geração/verificação de `requirements.lock` real com SHA-256):** **`success`** (steps 5 e 6 preservados intactos)
    - **H3 (Xvfb, `xauth 0600`, Chromium real, screenshot PNG e limpeza):** **`success`** (step 7 preservado intacto)
    - **H4 (`gui-agents==0.3.2` HTTPS local controlado):** **`failure`** (step 8 — corrigido nesta revisão)
- **Relatórios anteriores preservados sem alteração:**
  - [`kaggle-worker-homologacao.md`](./kaggle-worker-homologacao.md)
  - [`2026-12-29-kaggle-worker-homologacao-rev2.md`](./2026-12-29-kaggle-worker-homologacao-rev2.md)
  - [`2026-12-29-kaggle-worker-homologacao-rev3.md`](./2026-12-29-kaggle-worker-homologacao-rev3.md)
  - [`2026-12-29-kaggle-worker-homologacao-rev4.md`](./2026-12-29-kaggle-worker-homologacao-rev4.md)

## 2. Causa raiz exata de H4 (auditada no código real `simular-ai/Agent-S` `v0.3.2`)

Verificado diretamente em `gui_agents/s3/agents/worker.py`, `utils/formatters.py`, `utils/common_utils.py`, `agents/grounding.py` e `core/engine.py` (tag `v0.3.2`):

1. `SINGLE_ACTION_FORMATTER` exige um bloco markdown triple-backtick ```` ```python ... ``` ```` contendo **exatamente uma** chamada correspondente a `r"(agent\.\w+\(\s*.*\))"`. A resposta literal `"DONE"` retornada antes pelo servidor loopback falhava nesse validador.
2. `CODE_VALID_FORMATTER` e `worker.py` chamam `create_pyautogui_code(grounding_agent, code, obs)` para avaliar:
   - `agent.click("...", 1, "left")` → consulta `grounding_model` (esperando texto com coordenadas `"x, y"`), aplica `resize_coordinates` e retorna `"import pyautogui; import pyautogui; pyautogui.click(120, 240, clicks=1, button='left'); "`.
   - `agent.done()` → retorna literal `"DONE"`.
3. **Achado crítico de segurança upstream:** `common_utils.create_pyautogui_code()` em `gui-agents==0.3.2` invoca `eval(code)` diretamente sobre o texto emitido pelo LLM. Por isso, **é obrigatório** manter `enable_local_env=False`, `execute_model_code=False`, tradução estritamente via `ast.parse` no nosso adaptador e apenas endpoints de modelo confiáveis/controlados.
4. **Observação sobre `backoff`:** `LMMEngineOpenAI.generate` decora erros `APIError` com `backoff.expo(..., max_time=60)` e `call_llm_safe` executa 3 tentativas — portanto, erros HTTP `500`/`401` são validados rapidamente via `probe_model_endpoint` contra o servidor HTTPS loopback (sem hang de 180s).

## 3. Correção aplicada em H4

Somente **`kaggle_worker/tests/test_agent_s3_controlled_https.py`** foi atualizado (`SHA-256: b4b6dbb3eb0dc5dadc8f798f8d9184b379dac09f8433bc497e4de7298a772301`, `27194` bytes). Os workflows `homologate_kaggle_worker.yml`, `homologate_kaggle_worker_runtime.yml` e `validate_kaggle_worker.yml` foram preservados intactos (incluindo H2 e H3 já aprovados).

- `_ControlledModelState` e `do_POST` passaram a diferenciar `model="local-controlled-model"` (blocos ```` ```python ```` com `agent.click(...)` ou `agent.done()`) e `model="local-controlled-grounding"` (coordenadas `"120, 240"`), mantendo `log_message` silenciado.
- **`TestControlledHttpsAndCodeSafety` (offline, preservado):** mantém intacto o teste da sentinela literal `"DONE"` no adaptador isolado, valida `probe_model_endpoint` (`200`, cert não confiável, `302`, `401`, `500`), bloqueio de 7 payloads maliciosos sem criar arquivo-sentinela, `doubleClick` fora da allowlist e redação de `api_key=`.
- **`TestRealAgentS3ControlledHttps` (`KW_RUN_CONTROLLED_SDK_TEST=1`, SDK real `gui-agents==0.3.2`, zero mocks):**
  1. Valida imports reais e assinatura (`AgentS3`, `OSWorldACI`) e `grounding.env is None`.
  2. Executa ação segura **`agent.click("the primary safe button on screen", 1, "left")`** + grounding `"120, 240"` sobre HTTPS loopback verificado (CA efêmera), confirma que **ambos** os modelos atingiram `127.0.0.1` via POST, confirma tradução via `ast.parse` (`{"action": "click", "params": {"x": 120, "y": 240}}`) sem execução de código e aprovação em `AllowlistExecutor`.
  3. Executa conclusão real **`agent.done()`** → `kind="done"`, `source_format="sentinel"`.
  4. Executa clique proibido **`agent.click("context menu target", 1, "right")`** → rejeitado pelo adaptador com `AgentS3InvalidResponseError`.
  5. Executa payload malicioso ```` ```python\nimport os\nos.system('touch <sentinel>')\n``` ```` → arquivo-sentinela estritamente ausente (zero execução arbitrária; fallback seguro `wait(1.333)`).
  6. Valida HTTP `500` (`reachable=False`), `401` (`reachable=True`) e certificado não confiável (`reachable=False`).
  7. Valida encerramento limpo (`adapter.close()`), bloqueio de reuso após fechamento e ausência da chave dummy em exceções e requisições registradas.

## 4. Recuperação de `kaggle_worker/requirements.lock` (item 6)

- Artefato oficial gerado no H2 do Run `52537729173`: `kaggle-worker-runtime-h2-h3-h4-52537729173` (ID `18152745032`, `245693` bytes, `https://api.github.com/repos/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/artifacts/18152745032/zip`, expira em `2027-01-12T14:11:00Z`).
- **Impedimento factual verificado:** o download de ZIP de artefatos no GitHub Actions exige token autenticado mesmo em repositório público (`HTTP 401` neste sandbox sem `GITHUB_TOKEN`/`GH_TOKEN`). `kaggle_worker/requirements.lock` ainda não existe na `main` (`HTTP 404`) nem localmente.
- **Cumprimento da regra:** nenhum hash foi inventado ou regenerado manualmente. O arquivo exato permanece preservado no artefato `18152745032` para inclusão permanente autenticada em `kaggle_worker/requirements.lock`.

## 5. Restrição de rede do Kaggle (item 8) e bloqueio da homologação real `demo_noop` (item 9)

- **Investigação oficial (documentação `kaggle.com/docs/notebooks`):** o acesso à Internet em notebooks Kaggle é exclusivamente uma **chave binária global (`On` / `Off`)**. O Kaggle **não** oferece firewall de saída, proxy configurável nem allowlist por domínio para restringir tráfego apenas ao nosso Gateway HTTPS.
- **Decisão obrigatória aplicada:** como há apenas Internet global, **a Internet no Kaggle NÃO foi habilitada e o notebook NÃO foi executado remotamente**.
- **Identidade real preservada:** `kaggle_worker/config/kaggle_sync_manifest.json` confirma **`claudiorobertomelo/notebook47bff6217d`** (mantido com `enable_internet: false`, `enable_gpu: false`, `push_mode: "no_run"`, `auto_run_enabled: false`). A grafia `claudioroberto/notebook47bff6217d` da ordem refere-se ao proprietário já confirmado `claudiorobertomelo`.
- **Status da homologação real `demo_noop` (máx. 2 passos, GPU):** **NÃO executada e NÃO liberada**, por dois bloqueios objetivos: (a) H4 ainda aguarda confirmação `success` no próximo Run oficial do GitHub Actions após sincronização na `main`; (b) o Kaggle não oferece restrição de saída exclusiva ao Gateway HTTPS.

## 6. Arquivos modificados/preservados e integridade (SHA-256)

| Arquivo | Status | Bytes | SHA-256 |
|---|---|---:|---|
| `kaggle_worker/tests/test_agent_s3_controlled_https.py` | Modificado (correção H4) | `27194` | `b4b6dbb3eb0dc5dadc8f798f8d9184b379dac09f8433bc497e4de7298a772301` |
| `.github/workflows/homologate_kaggle_worker_runtime.yml` | Preservado | `10533` | `1a1372c9802105ded3cb5a76f813f4ca1dbbe1b17862220b3440f44df2f21bd4` |
| `.github/workflows/homologate_kaggle_worker.yml` | Preservado | `6524` | `0afd6a9cf925430750fe7bd03752addcd35dc9de87fc1930e4f58527fdb706d0` |
| `.github/workflows/validate_kaggle_worker.yml` | Preservado | `12255` | `49d172d2400fec9e81145e959ea013b4068b16ee905a18436aba765f6b71a434` |
| `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` | Preservado | — | `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1` |
| `kaggle_worker/config/kaggle_sync_manifest.json` | Preservado | `611` | `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043` |
| `package.json` | Preservado | `872` | `d7cb905a926431f7f6160b552c75ecf228decd372cb04142be71bd7d968ab565` |

## 7. Resultados reais de testes locais (pós-correção H4)

| Verificação | Resultado real |
|---|---|
| `bash -n kaggle_worker/scripts/*.sh` | `OK` |
| Varredura de segredos em `test_agent_s3_controlled_https.py` | `SECRET_SCAN=CLEAN` |
| 8 verificações independentes (`kaggle_worker.homologation`) | `passed_with_pending` (`4 passed` [`H5`–`H8`], `4 passed_with_pending` [`H1`–`H4`], `0 failed`) |
| `scripts/ci` | `Ran 39 tests in 0.534s — OK` |
| `gateway_bridge/tests` | `Ran 27 tests in 31.590s — OK` |
| `kaggle_worker/tests` | `Ran 61 tests in 3.335s — OK (skipped=7)` (os 6 skips originais + `test_real_gui_agents_032_init_controlled_https_and_no_code_exec`, ativado no workflow oficial H2/H3/H4) |

## 8. Estado oficial remoto e pendências reais

- **Aprovados oficialmente no GitHub Actions (`04271040`):**
  - Workflow offline (`52537729160`): **`SUCCESS`**
  - Runtime H2 (`requirements.lock` SHA-256 reais) e H3 (Xvfb/xauth/Chromium reais) no Run `52537729173`: **`SUCCESS`**
- **Pendente de execução oficial após sincronização na `main`:**
  - Novo Run de `homologate_kaggle_worker_runtime.yml` (reexecutando H2, H3 e **H4 corrigido**, além das 8 verificações e `kaggle_worker/tests`) e novo Run de `homologate_kaggle_worker.yml`. H4 **não** é declarado aprovado remotamente até existir Run oficial verde.
  - Promoção autenticada de `requirements.lock` a partir do artefato `18152745032` (ou do novo Run verde) para `kaggle_worker/requirements.lock`.
  - Homologação real com GPU no Kaggle (`claudiorobertomelo/notebook47bff6217d`): bloqueada pela ausência de firewall/allowlist de saída por domínio no Kaggle (somente Internet global disponível).
- **Limitação do sandbox:** ausência de `GITHUB_TOKEN`, `GH_TOKEN`, credenciais `KAGGLE_*`, `.git` local e do SDK `gui-agents==0.3.2` instalado localmente.
- **Limites preservados:** zero execução remota no Kaggle, Internet no Kaggle desabilitada, zero pesquisa externa, publicação, mensagens, anúncios, gastos ou provedores externos de IA, zero Secrets expostos ou alterados.
