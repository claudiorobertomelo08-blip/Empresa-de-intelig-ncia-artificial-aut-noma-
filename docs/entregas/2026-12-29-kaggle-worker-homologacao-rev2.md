# Entrega — Revisão 2: Correção do Workflow de Homologação do Kaggle Worker (`tsx` / Node.js)

## 1. Identificação

- **Data:** `2026-12-29`
- **Repositório oficial:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch:** `main`
- **Commit de referência (auditado na falha):** `5cc52a910072c16d26f50cf85d6cefcad2e4147a`
- **Run oficial auditado (falha):** [`52534189472`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52534189472) (`Homologate Kaggle Worker (Auto, Offline & Safe)` — `completed/failure`)
- **Documento anterior preservado sem alteração:** [`kaggle-worker-homologacao.md`](./kaggle-worker-homologacao.md) (`SHA-256: 69d45c64beb67fa9fed9240fe639ceb0d6a9b594ce7e3c5ab022aa1683cd4aaf`, `15723` bytes)

## 2. Diagnóstico objetivo da falha (Run `52534189472`)

Na execução oficial `52534189472` (commit `5cc52a910072c16d26f50cf85d6cefcad2e4147a`):

- As etapas de checkout, `setup-python` (`3.11`), `bash -n` nos scripts do worker e as **8 verificações independentes de homologação** concluíram sem falha.
- A etapa `Run full regression suites` falhou em **5 testes** de `gateway_bridge/tests` com:
  ```text
  FileNotFoundError: [Errno 2] No such file or directory: 'tsx'
  ```
- **Causa raiz:** `gateway_bridge/tests/test_console_security.py` inicia o servidor Express via `["tsx", "server.ts"]` e reaproveita o `node_modules` da raiz (`package.json`), mas o runner `ubuntu-22.04` não tinha Node.js configurado nem as dependências de `package.json` instaladas (incluindo `tsx` nas `devDependencies`, `express`, `dotenv` e `vite`). Não existe `package-lock.json` no repositório local nem na branch `main`.

## 3. Correção aplicada

Sem criar lockfile fictício e sem alterar `package.json` ou versões de pacotes:

1. **`.github/workflows/homologate_kaggle_worker.yml`**
   - Adicionado `"package.json"` em `on.push.paths` e ajustado `timeout-minutes: 15`.
   - Adicionado `actions/setup-node@49933ea5288caeca8642d1e84afbd3f7d6820020 # v4` com `node-version: "22"` e `check-latest: false`.
   - Adicionada instalação a partir do `package.json` existente com `npm install --no-audit --no-fund --no-package-lock` (sem gerar `package-lock.json`, preservando `devDependencies` para `tsx`).
   - Exposto `${GITHUB_WORKSPACE}/node_modules/.bin` no `${GITHUB_PATH}` para que subprocessos Python encontrem `tsx`.
   - Adicionada etapa de verificação explícita das ferramentas (`node`, `npm`, `python3`, `openssl`, `command -v tsx`, `tsx --version`, registradas em `evidence_homologation/runtime_tools.txt`) e validação de imports ESM de `express`, `dotenv` e `vite`.
   - Separada a regressão em três etapas independentes (`reg_ci`, `reg_gateway`, `reg_worker`) com tabela de resumo em `${GITHUB_STEP_SUMMARY}` (`if: always()`).
   - Preservados `permissions: contents: read`, `persist-credentials: false`, zero Secrets, zero push/execução no Kaggle, Internet do Kaggle desabilitada, zero commits e zero loops entre workflows.
2. **`kaggle_worker/tests/test_homologation_suite.py`**
   - Atualizado `test_homologation_workflow_invariants_are_safe_and_loop_free` para validar também o trigger em `"package.json"`, o pin SHA de `actions/setup-node`, `node-version: "22"`, `npm install --no-audit --no-fund --no-package-lock`, `${GITHUB_WORKSPACE}/node_modules/.bin`, `GITHUB_PATH` e `command -v tsx`.

## 4. Arquivos modificados e evidência de integridade (SHA-256)

| Arquivo | Status | Bytes | SHA-256 |
|---|---|---:|---|
| `.github/workflows/homologate_kaggle_worker.yml` | Modificado | `5422` | `5c860108872c6ed7b2dd17f6a3cf5397d2b8dc278f523d34d5d95676f5c39c3b` |
| `kaggle_worker/tests/test_homologation_suite.py` | Modificado | `7150` | `93a77be9bc0b131e7e3de484c7fc8020274c7bf666fc5929b7f6710608a7d2b8` |
| `package.json` | Preservado (inalterado) | `872` | `d7cb905a926431f7f6160b552c75ecf228decd372cb04142be71bd7d968ab565` |
| `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` | Preservado (inalterado) | — | `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1` |
| `kaggle_worker/config/kaggle_sync_manifest.json` | Preservado (inalterado) | — | `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043` |
| `docs/entregas/kaggle-worker-homologacao.md` | Preservado (inalterado) | `15723` | `69d45c64beb67fa9fed9240fe639ceb0d6a9b594ce7e3c5ab022aa1683cd4aaf` |

## 5. Resultados reais de testes locais (pós-correção)

| Verificação | Ambiente | Resultado real |
|---|---|---|
| `bash -n kaggle_worker/scripts/*.sh` | Local Linux (`x86_64`) | `OK` |
| Ferramentas Node/runtime (`node`, `npm`, `python3`, `openssl`, `tsx`, `express`/`dotenv`/`vite`) | Local Linux | `node v22.24.0`, `npm 10.9.9`, `Python 3.11.2`, `OpenSSL 3.0.22`, `tsx v4.23.15` (`/usr/local/bin/tsx`), `node_deps_ok=true` |
| `python3 -m kaggle_worker.homologation --worker-root kaggle_worker` | Local (offline, zero Secrets) | `passed_with_pending` — **8 testes:** `4 passed` (`H5`–`H8`), `4 passed_with_pending` (`H1`–`H4`), `0 failed` |
| `python3 -m unittest discover -s scripts/ci -p 'test_*.py'` | Local | `Ran 39 tests in 0.428s — OK` |
| `python3 -m unittest discover -s gateway_bridge/tests` | Local | `Ran 27 tests in 30.744s — OK` |
| `python3 -m unittest discover -s kaggle_worker/tests` | Local | `Ran 56 tests in 0.636s — OK (skipped=6)` |
| `GET http://127.0.0.1:3000/healthz` | Local | `{"status":"ok","service":"eda-gateway-minimal","storage_backend":"SQLiteTaskStore"}` |

### Detalhamento das 8 verificações independentes

- **`H1_environment_init`** (`passed_with_pending`, `local_real`): Linux/Python 3.11.2/config/allowlist válidas e zero violações estáticas; pendentes runtime Kaggle real e GPU NVIDIA.
- **`H2_dependencies`** (`passed_with_pending`, `local_real`): pins diretos confirmados e template presente; pendente geração de `requirements.lock` com hashes SHA-256 reais via PyPI.
- **`H3_graphical_browser`** (`passed_with_pending`, `simulated_local`): `XAUTH 0600`, modo headed e limpeza validados em simulação; pendentes binários reais Xvfb/xauth/Chromium.
- **`H4_agent_s3_safe_mode`** (`passed_with_pending`, `local_real`): `env=None`, zero `exec`/`eval`, `7/7` payloads bloqueados; pendente execução real com SDK `gui-agents==0.3.2` e modelos HTTPS.
- **`H5_gateway_connectivity`** (`passed`, `local_real`): 6 rotas POST oficiais, HTTPS/`CERT_REQUIRED`, 4/4 URLs inseguras bloqueadas, placeholders preservados.
- **`H6_auth_and_authorization`** (`passed`, `local_real`): redação de segredos e bloqueios de login/CAPTCHA/prompt injection/stale lease aprovados.
- **`H7_persistence_and_recovery`** (`passed`, `local_real`): guard monotônico, detecção de adulteração SHA-256, `needs_reconciliation` e bloqueio de release em `StaleLeaseError`.
- **`H8_clean_shutdown_and_report`** (`passed`, `local_real`): cancelamento fecha adaptador, erro original preservado, `close()` resiliente e relatório sem segredos.

## 6. Estado real no GitHub Actions (separado dos testes locais)

- **Run `52534189472`** (`5cc52a910072c16d26f50cf85d6cefcad2e4147a`): **`failure`** — reprovado em `gateway_bridge/tests` por ausência de `tsx` no runner.
- **Novo Run oficial pós-correção:** **PENDENTE** — não executado ainda. A validação remota do workflow no GitHub Actions **não** é declarada aprovada até que exista um Run oficial concluído com status `success`.
- **Histórico Kaggle preservado:** último push real `--no-run` confirmado em [`52530659386`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52530659386) (commit `47e97086043098a070dc6c27fdbfb17e8e40f826`), notebook `claudiorobertomelo/notebook47bff6217d`, sem execução remota e com Internet desabilitada.

## 7. Segurança e preservação confirmadas

- Nenhum push ao Kaggle, nenhuma execução remota do notebook, Internet do Kaggle desabilitada.
- Nenhuma missão externa iniciada, nenhum conteúdo publicado, nenhuma mensagem enviada, nenhum gasto gerado.
- Nenhum Secret exposto, alterado ou referenciado no workflow de homologação.
- `package.json`, `kaggle_worker_live_demo.ipynb`, `kaggle_sync_manifest.json`, `auto_sync_kaggle_notebook.yml`, `sync_kaggle_notebook.yml` e relatórios anteriores preservados intactos.
- Nenhum `package-lock.json` ou hash SHA-256 inventado.

## 8. Limitações concretas e próximo passo

- Este sandbox não possui `GITHUB_TOKEN`, `GH_TOKEN`, credenciais `KAGGLE_*` nem repositório `.git` local; por isso não foi possível enviar o commit para `main` nem disparar o novo Run oficial no GitHub Actions a partir daqui.
- `PyYAML` não está instalado neste ambiente local; a validação sintática YAML oficial ocorrerá no parser do GitHub Actions no próximo push na `main` (invariantes estruturais já cobertas por `test_homologation_workflow_invariants_are_safe_and_loop_free`).
- **Próximo passo objetivo:** sincronizar os arquivos desta revisão na branch `main` (via canal autorizado do repositório) para que o GitHub Actions execute o workflow corrigido e confirme remotamente as três suítes (`scripts/ci`, `gateway_bridge/tests`, `kaggle_worker/tests`) e as 8 verificações independentes.
