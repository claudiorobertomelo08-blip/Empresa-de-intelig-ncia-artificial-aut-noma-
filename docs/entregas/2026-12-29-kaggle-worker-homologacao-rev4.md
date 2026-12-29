# Entrega — Revisão 4: Fechamento do CI Oficial (`52536058476`) e Preparação Automática de H2 / H3 / H4 + Plano H1

## 1. Identificação

- **Data:** `2026-12-29`
- **Repositório oficial:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch:** `main`
- **Commit de referência (CI verde):** `fed7c8f6ab910ada1ca90f8ea7fc596c9c8a1867`
- **Run oficial aprovado:** [`52536058476`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52536058476) (`Homologate Kaggle Worker (Auto, Offline & Safe)` — `completed/success`, `2026-12-29T13:58:50Z`–`13:59:33Z`, evento `push`)
- **Artefato oficial de evidências:** `kaggle-worker-homologation-52536058476` (ID `18150756667`, `10216` bytes, expira em `2027-01-12T13:59:28Z`, download: `https://api.github.com/repos/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/artifacts/18150756667/zip`)
- **Relatórios anteriores preservados sem alteração:**
  - [`kaggle-worker-homologacao.md`](./kaggle-worker-homologacao.md) (`SHA-256: 69d45c64beb67fa9fed9240fe639ceb0d6a9b594ce7e3c5ab022aa1683cd4aaf`)
  - [`2026-12-29-kaggle-worker-homologacao-rev2.md`](./2026-12-29-kaggle-worker-homologacao-rev2.md) (`SHA-256: 5bc94aa7f806b6517c1d3b041ca4c1890eecd46cbf2a5c55e8b0c4fc614ab8ef`)
  - [`2026-12-29-kaggle-worker-homologacao-rev3.md`](./2026-12-29-kaggle-worker-homologacao-rev3.md) (`SHA-256: 47f2032bd5a8e54117b9f985835f0d5cb44af59c0c0558eb8d462bda33d5ffab`)

## 2. Registro oficial do Run `52536058476` (`SUCCESS`)

Todas as etapas do job `Local homologation & regression (no Kaggle run)` (ID `162541548023`) concluíram com `success`:

- Checkout somente leitura (`persist-credentials: false`), `Setup Python 3.11`, `Setup Node.js 22`, instalação `--legacy-peer-deps` sem lockfile, verificação de ferramentas (`node`, `npm`, `python`, `openssl`, `tsx`, `express`, `dotenv`, `vite`), `bash -n`, 8 verificações independentes, três suítes de regressão, resumo em `$GITHUB_STEP_SUMMARY` e upload do artefato.
- **Três suítes de regressão aprovadas:**
  - `scripts/ci`: **`success`** (`39` testes)
  - `gateway_bridge/tests`: **`success`** (`27` testes)
  - `kaggle_worker/tests`: **`success`** (`56` testes, **`6 skipped` identificados**)
- **Identificação exata dos 6 skips de `kaggle_worker/tests` no Run `52536058476`:**
  1. `test_agent_s3_imports_and_version` — aguarda instalação de `requirements.lock`.
  2. `test_chromium_headed_shares_same_display` — exige `KW_RUN_INTEGRATION_TESTS=1` (Xvfb/Chromium reais).
  3. `test_real_agent_s3_sdk_end_to_end_pipeline` — exige `KW_RUN_REAL_SDK_TEST=1` (SDK + Xvfb/Chromium + endpoints HTTPS + credenciais + GPU).
  4. `test_real_browser_orchestration_without_mutating_actions` — exige `KW_RUN_INTEGRATION_TESTS=1` (Xvfb + Chromium + `PlaywrightActionBackend`).
  5. `test_xvfb_resolution_and_pyautogui_capture` — exige `KW_RUN_INTEGRATION_TESTS=1` (Xvfb/PyAutoGUI reais).
  6. `test_navigate_public_example_page` — smoke test público desabilitado por padrão (`KW_RUN_PUBLIC_SMOKE=1`).
- **8 verificações independentes (`passed_with_pending`):**
  - `4 passed`: `H5_gateway_connectivity`, `H6_auth_and_authorization`, `H7_persistence_and_recovery`, `H8_clean_shutdown_and_report`.
  - `4 passed_with_pending`: `H1_environment_init` (runtime Kaggle/GPU), `H2_dependencies` (`requirements.lock` real), `H3_graphical_browser` (binários reais Xvfb/xauth/Chromium), `H4_agent_s3_safe_mode` (SDK real `gui-agents==0.3.2` + HTTPS).
  - `0 failed`.
- **Histórico Kaggle preservado:** último push real `--no-run` confirmado em [`52530659386`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52530659386) (`47e97086043098a070dc6c27fdbfb17e8e40f826`), notebook `claudiorobertomelo/notebook47bff6217d`, Internet desabilitada.

## 3. Implementação técnica para H2, H3 e H4 (automática em runner descartável)

Como este sandbox não possui `pip3`, `ensurepip`, `Xvfb`, `xauth`, `chromium` nem `gui-agents==0.3.2` (e nenhum hash SHA-256 ou execução gráfica foi falsificado), foi criado um workflow dedicado e um módulo de teste controlado sobre HTTPS local:

### H2 — `requirements.lock` real com hashes SHA-256

- Pins diretos confirmados diretamente na API JSON oficial do PyPI:
  - `gui-agents==0.3.2` (`requires_python: <=3.12,>=3.9`, `22` entradas em `requires_dist`)
  - `playwright==1.66.1` (`requires_python: >=3.10`)
  - `PyVirtualDisplay==3.0` (`requires_python: ""`)
- Nenhum hash foi inventado e nenhuma versão flutuante foi introduzida.
- No workflow `.github/workflows/homologate_kaggle_worker_runtime.yml` (disparo automático em `push` para `main` + `workflow_dispatch`):
  - Gera `kaggle_worker/requirements.lock` via `bash kaggle_worker/scripts/generate_lock.sh` (`pip-compile --generate-hashes --strip-extras --no-emit-index-url`) em Python 3.11 (`ubuntu-22.04`).
  - Valida com `RUN_PIP_DRY_RUN=1 bash kaggle_worker/scripts/verify_lock.sh` (todos os pacotes `==`, SHA-256 sintaticamente válidos, pins obrigatórios presentes).
  - Instala em `.venv-runtime` estritamente com `pip install --require-hashes --no-deps -r kaggle_worker/requirements.lock`.
  - Registra `lock_sha256`, `lock_bytes`, `pinned_packages`, `sha256_hash_entries` e versões instaladas, publicando `evidence_runtime/requirements.lock` como artefato (`kaggle-worker-runtime-h2-h3-h4-<run_id>`).

### H3 — Ambiente gráfico real (Xvfb, xauth, Chromium)

- No mesmo runner descartável `ubuntu-22.04` (nunca confundido com teste simulado):
  - Instala pacotes APT reais via `DRY_RUN=0 bash kaggle_worker/scripts/install_system_deps.sh` e Chromium via `playwright install chromium`.
  - Executa `test_environment_integration.py` com `KW_RUN_INTEGRATION_TESTS=1` e `KW_RUN_REAL_SDK_TEST=0`.
  - Captura screenshot PNG real em modo `headless=False` dentro de `VirtualDisplaySession` com `Xauthority` `0600`, valida assinatura PNG (`\x89PNG\r\n\x1a\n` e `IEND`), salva `evidence_runtime/h3_real_xvfb_chromium.png`, registra versões reais (`Xvfb`, `xauth`, `scrot`, SHA-256 do PNG) e **falha o job** se restar processo `Xvfb` ativo ou arquivo `PyVirtualDisplay.*.Xauthority` após o encerramento.

### H4 — Agent S3 controlado sobre HTTPS local válido (sem provedores externos)

- Criado `kaggle_worker/tests/test_agent_s3_controlled_https.py`:
  - **Modo sempre ativo (offline, já aprovado localmente):** sobe servidor `ThreadingHTTPServer` em `127.0.0.1:0` com certificado X.509 efêmero (`openssl`, `subjectAltName=IP:127.0.0.1,DNS:localhost`, chave `0600` em diretório temporário). Comprova que `probe_model_endpoint` (via `HEAD`) aceita certificado confiável (`200`), rejeita certificado não confiável sem CA, bloqueia `302`, reporta `401` (`reachable=True`) e `500` (`reachable=False`), e que `AgentS3SessionAdapter` + `AllowlistExecutor` bloqueiam payloads maliciosos sem criar arquivo-sentinela, mapeiam erros e preservam ações seguras e `DONE`.
  - **Modo runner real (`KW_RUN_CONTROLLED_SDK_TEST=1`):** após instalar `requirements.lock` real, valida imports e assinatura de `gui-agents==0.3.2` (`AgentS3`, `OSWorldACI`), instancia `OSWorldACI(env=None, ...)` e `AgentS3(...)` apontando exclusivamente para `https://127.0.0.1:<porta>/v1` (CA efêmera via `SSL_CERT_FILE`/`REQUESTS_CA_BUNDLE`), testa `DONE`, ação segura validada pela allowlist, payload malicioso bloqueado (sentinela intacto) e erro HTTP `500`, sem provedores externos, sem credenciais externas e sem missões.
  - Também conectado ao `validate_kaggle_worker.yml` quando `run_linux_gui_tests=true`.
- **Observação de segurança registrada (sem alterar `safety.py`):** `_KV_SECRET_RE` em `kaggle_worker/src/kaggle_worker/safety.py` mascara `api_key=`, `access_token=`, `refresh_token=`, `password=`, `secret=`, `cookie=`, mas não inclui a palavra isolada `token=` (já listada em `_SENSITIVE_KEY_NAMES`). O teste usa `api_key=` (coberto); recomenda-se incluir `token` no regex em futura manutenção dedicada.

## 4. H1 — Plano de homologação futura no Kaggle com GPU (NÃO executado)

- **Já comprovado:** contratos de comunicação exclusivamente via Gateway HTTPS (6 rotas POST), isolamento de DB, redação de segredos, bloqueios login/MFA/CAPTCHA/anti-injection, persistência atômica/SHA-256/`needs_reconciliation`, encerramento limpo (`H5`–`H8`), regressão completa verde no CI (`52536058476`) e envio `--no-run` validado (`52530659386`).
- **Depende de sessão real no Kaggle:** versão exata de Python na imagem Kaggle vigente, detecção CUDA/`nvidia-smi`, RAM/CPU/disco reais, compatibilidade da instalação de `requirements.lock` na imagem OS do Kaggle e saída HTTPS real ao Gateway/endpoints de modelo quando expressamente habilitada.
- **Requisitos estimados de GPU e memória:**
  - Grounding `UI-TARS-1.5-7B`: GPU classe NVIDIA **T4 (16 GB VRAM)** ou **P100 (16 GB VRAM)** para inferência em fp16/bf16 (~14–16 GB) ou 4-bit (~6–8 GB VRAM); sem GPU o grounding visual local não é viável em tempo operacional.
  - Sistema: mínimo recomendado **16 GB RAM** (Xvfb + Chromium + SDK Agent S3/OCR) e **>= 20 GB de disco livre** (dependências transitivas + Chromium + cache do modelo).
- **Procedimento mínimo de homologação futura (mediante nova autorização explícita):**
  1. Manter `SAFE_PREP_MODE=True` inicialmente; confirmar identidade `claudiorobertomelo/notebook47bff6217d`, Python 3.11/3.12 e saída de `nvidia-smi`.
  2. Promover o `requirements.lock` real auditado (gerado pelo workflow H2) para o repositório e instalar com `pip install --require-hashes --no-deps`.
  3. Instalar dependências gráficas (`DRY_RUN=0`) e validar `Xvfb` + `xauth 0600` + Chromium headed.
  4. Configurar Kaggle Secrets com escopo mínimo (`KW_GATEWAY_BASE_URL`, `KW_GATEWAY_WORKER_TOKEN`, endpoints/chaves de modelo) e executar **1 tarefa `demo_noop`** (`max_steps=2`, zero ações externas mutáveis).
  5. Conferir encerramento limpo, ausência de processos/Xauthority residuais e registro no audit do Gateway; só então avaliar próximas etapas.
- **Riscos e controles:** habilitação de Internet no Kaggle restrita à janela autorizada; zero segredos no código/notebook/logs; `enable_local_env=False` e `execute_model_code=False`; allowlist rígida + parada em login/MFA/CAPTCHA (`blocked_authorization`); limites de passos/tempo/retries; efeito incerto sempre classificado como `needs_reconciliation`.

## 5. Arquivos criados/modificados e integridade (SHA-256)

| Arquivo | Status | Bytes | SHA-256 |
|---|---|---:|---|
| `.github/workflows/homologate_kaggle_worker_runtime.yml` | Criado | `10533` | `1a1372c9802105ded3cb5a76f813f4ca1dbbe1b17862220b3440f44df2f21bd4` |
| `.github/workflows/validate_kaggle_worker.yml` | Modificado | `12255` | `49d172d2400fec9e81145e959ea013b4068b16ee905a18436aba765f6b71a434` |
| `kaggle_worker/tests/test_agent_s3_controlled_https.py` | Criado | `22334` | `34c2593d46100c919498240e0b87938e16f01c46a9e5822129b50951a7301e45` |
| `kaggle_worker/tests/test_homologation_suite.py` | Modificado | `8579` | `1071d77c48bf7206b43441d2af3382128adefca4bbab91217f5522571e90edc5` |
| `.github/workflows/homologate_kaggle_worker.yml` | Preservado | `6524` | `0afd6a9cf925430750fe7bd03752addcd35dc9de87fc1930e4f58527fdb706d0` |
| `package.json` | Preservado | `872` | `d7cb905a926431f7f6160b552c75ecf228decd372cb04142be71bd7d968ab565` |
| `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` | Preservado | — | `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1` |
| `kaggle_worker/config/kaggle_sync_manifest.json` | Preservado | — | `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043` |

## 6. Resultados reais de regressão e segurança (pós-alterações)

| Verificação | Resultado real |
|---|---|
| `bash -n kaggle_worker/scripts/*.sh` | `OK` |
| Varredura de segredos nos novos/alterados workflows e teste | `SECRET_SCAN=CLEAN` |
| 8 verificações independentes (`kaggle_worker.homologation`) | `passed_with_pending` (`4 passed`, `4 passed_with_pending`, `0 failed`) |
| `scripts/ci` | `Ran 39 tests in 0.567s — OK` |
| `gateway_bridge/tests` | `Ran 27 tests in 32.430s — OK` |
| `kaggle_worker/tests` | `Ran 61 tests in 3.490s — OK (skipped=7)` (os 6 skips originais + `test_real_gui_agents_032_init_controlled_https_and_no_code_exec`, ativado no workflow H2/H3/H4) |

## 7. Estado real remoto e limitações concretas

- **Aprovado oficialmente no GitHub Actions:** Run `52536058476` (`fed7c8f6ab910ada1ca90f8ea7fc596c9c8a1867`) — `SUCCESS` (CI offline + 3 suítes + 8 verificações).
- **Pendente de execução oficial no GitHub Actions após sincronização na `main`:** o novo workflow `.github/workflows/homologate_kaggle_worker_runtime.yml` (que gerará o `requirements.lock` real de H2, executará Xvfb/xauth/Chromium reais de H3 e validará `gui-agents==0.3.2` controlado sobre HTTPS local em H4). Não são declarados concluídos antes da execução oficial verde no runner `ubuntu-22.04`.
- **Limitação do sandbox:** ausência de `GITHUB_TOKEN`, `GH_TOKEN`, credenciais `KAGGLE_*`, `.git` local, `pip3`/`ensurepip`, `Xvfb`, `xauth`, `chromium` e `gui-agents==0.3.2`.
- **Limites preservados:** zero execução remota no Kaggle, Internet no Kaggle desabilitada, zero missões externas, zero publicações/mensagens/gastos, zero Secrets expostos ou alterados, zero loops (`permissions: contents: read`, `persist-credentials: false`).
