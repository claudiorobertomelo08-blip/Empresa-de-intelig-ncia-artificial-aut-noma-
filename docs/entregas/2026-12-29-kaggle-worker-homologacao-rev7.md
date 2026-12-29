# Entrega — Revisão 7: Auditoria Final Pós-Aprovação H2/H3/H4 (`b874f6e9`) e Correção de Permissão em `promote_requirements_lock.yml`

## 1. Identificação

- **Data:** 2026-12-29
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch oficial:** `main`
- **Commit oficial auditado na `main`:** `b874f6e9bc79c6127426a1e9cb4d8746b4ddf2ed` (`2026-12-29T14:32:55Z` — `test(kaggle_worker): add promote lock workflow and fix TLS isolation test`)
- **Notebook Kaggle (preservado sem execução):** `claudiorobertomelo/notebook47bff6217d` (último push `--no-run` confirmado no Run `52530659386`, commit `47e97086043098a070dc6c27fdbfb17e8e40f826`, `enable_internet: false`, `enable_gpu: false`, `is_private: true`).
- **Pull Requests na `main`:** `0` abertas / `0` fechadas (verificado via API pública em `2026-12-29`).
- **Estado de `kaggle_worker/requirements.lock` na `main`:** **Ausente (`HTTP 404`)** — ainda não promovido (bloqueio externo de autenticação GitHub detalhado na seção 6).

## 2. Histórico completo preservado (falhas anteriores e resoluções)

| Commit | Run ID | Workflow | Resultado | Diagnóstico / Resolução |
|---|---|---|---|---|
| `dbd862f7` | [`52519926862`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52519926862) | Sync Kaggle (Manual, No-Run) | `success` | Dry-run inicial validado. |
| `629c0b97` | [`52524230466`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52524230466) | Sync Kaggle (Manual, No-Run) | `success` | Verificação read-only confirmou identidade única `claudiorobertomelo/notebook47bff6217d`. |
| `629c0b97` | [`52525390450`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52525390450) | Sync Kaggle (Manual, No-Run) | `failure` | Espaço em branco no final de `INPUT_OWNER`. Corrigido com `strip()`. |
| `47e97086` | [`52530659386`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52530659386) | Auto Sync Kaggle (`--no-run`) | `success` | Último push real protegido (`--no-run`, sem execução remota). |
| `5cc52a91` | [`52534189472`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52534189472) | Homologate Offline | `failure` | Ausência de `tsx` no runner (rev2). |
| `0fe87217` | [`52535274747`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52535274747) | Homologate Offline | `failure` | Conflito `ERESOLVE` `vite@8.4.6` vs `esbuild@^0.25.0` (rev3: `--legacy-peer-deps` apenas no runner). |
| `fed7c8f6` | [`52536058476`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52536058476) | Homologate Offline | `success` | Regressão offline verde (`scripts/ci`: 39, `gateway_bridge`: 27, `kaggle_worker`: 56 / 6 skipped). |
| `04271040` | [`52537729160`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52537729160) | Homologate Offline | `success` | Regressão offline verde. |
| `04271040` | [`52537729173`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52537729173) | Runtime H2/H3/H4 | `failure` | H2 `success`, H3 `success`, H4 `failure`: literal `"DONE"` rejeitado por `gui-agents==0.3.2` (corrigido na rev5). |
| `9941f173` | [`52540736459`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52540736459) | Homologate Offline | `success` | Regressão offline verde. |
| `9941f173` | [`52540736493`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52540736493) | Runtime H2/H3/H4 | `failure` | H2 `success`, H3 `success`, H4 `failure`: `res_untrusted.reachable == True` devido a `SSL_CERT_FILE`/`REQUESTS_CA_BUNDLE` temporários (corrigido na rev6). |
| **`b874f6e9`** | **[`52542285632`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52542285632)** | **Homologate Offline** | **`success`** | **`bash -n`, 8 verificações, `scripts/ci`, `gateway_bridge`, `kaggle_worker` — todos `success`.** |
| **`b874f6e9`** | **[`52542285653`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52542285653)** | **Runtime H2/H3/H4** | **`success`** | **H2 (`requirements.lock` + `--require-hashes --no-deps`), H3 (Xvfb/xauth/Chromium real e limpeza), H4 (`gui-agents==0.3.2` HTTPS controlado + TLS isolado), 8 verificações e `kaggle_worker/tests` — todos `success`.** |

## 3. Evidências oficiais verificadas de `b874f6e9` (via API pública do GitHub)

### 3.1. Run `52542285653` — `Homologate Kaggle Worker Runtime (H2 Lock, H3 GUI, H4 Controlled S3)`

- **Resultado:** `completed / success` (`2026-12-29T14:33:04Z`–`14:36:29Z`)
- **Etapas confirmadas:**
  - `1–4`: Checkout read-only, Python 3.11, `bash -n` -> `success`
  - `5`: **H2** — Generate and verify `requirements.lock` with real SHA-256 hashes (PyPI) -> `success` (`14:33:07Z`–`14:34:06Z`)
  - `6`: **H2** — Install runtime venv strictly from verified `requirements.lock` (`--require-hashes --no-deps`) -> `success` (`14:34:06Z`–`14:35:12Z`)
  - `7`: **H3** — Install real Xvfb, xauth and Chromium and validate display, screenshot & cleanup -> `success` (`14:35:12Z`–`14:36:07Z`)
  - `8`: **H4** — Validate real `gui-agents==0.3.2` over controlled local HTTPS (zero external providers) -> `success` (`14:36:07Z`–`14:36:16Z`)
  - `9`: Run 8 independent homologation checks and worker unit suite -> `success` (`14:36:16Z`–`14:36:26Z`)
  - `10–11`: Publish summary table & upload evidence artifact -> `success`
- **Artefato oficial:** `kaggle-worker-runtime-h2-h3-h4-52542285653`
  - **ID:** `18153926102`
  - **Tamanho:** `253131` bytes
  - **Digest do ZIP:** `sha256:81f9e9e8ad7d47986dac0e0aee6ef2e8446df2df0fc59ec8d45b8be719347bae`
  - **Expira em:** `2027-01-12T14:36:26Z`

### 3.2. Run `52542285632` — `Homologate Kaggle Worker (Auto, Offline & Safe)`

- **Resultado:** `completed / success` (`2026-12-29T14:33:05Z`–`14:33:49Z`)
- **Etapas confirmadas:** `1–13` todas `success` (`setup-python 3.11`, `setup-node 22`, `npm install --no-package-lock --legacy-peer-deps`, disponibilidade de `tsx`/`node`/`express`/`dotenv`/`vite`, `bash -n`, 8 verificações, `scripts/ci`, `gateway_bridge`, `kaggle_worker`).
- **Artefato oficial:** `kaggle-worker-homologation-52542285632`
  - **ID:** `18154075736`
  - **Tamanho:** `10461` bytes
  - **Digest do ZIP:** `sha256:abc60b33a8a8d65a42a6b0de1839f777a883255842fd0b336ed0a96fbc288ccc`
  - **Expira em:** `2027-01-12T14:33:45Z`

## 4. Bug real encontrado na auditoria e corrigido nesta revisão

- **Falha latente em `.github/workflows/promote_requirements_lock.yml` (workflow ID `473084019`, nunca executado):**
  - O bloco `permissions:` declarava apenas `contents: write` e `pull-requests: write`. No GitHub Actions, permissões não listadas em um bloco explícito assumem `none` — portanto **`actions: read` estava ausente**, o que faria tanto `gh api repos/.../runs` quanto `gh run download` falharem com `HTTP 403 Resource not accessible by integration`.
- **Correções aplicadas (sem alterar os workflows já aprovados `homologate_kaggle_worker.yml` e `homologate_kaggle_worker_runtime.yml`):**
  1. Adicionado `actions: read` em `permissions:` de `.github/workflows/promote_requirements_lock.yml`.
  2. Adicionado `actions/setup-python` 3.11 (mesmo SHA fixado) e verificação completa com `RUN_PIP_DRY_RUN=1 bash kaggle_worker/scripts/verify_lock.sh` (valida sintaxe, SHA-256 e `pip install --dry-run --require-hashes --no-deps`).
  3. Adicionada validação explícita de que o `source_run_id` selecionado é `completed`, `success`, branch `main` e pertence a `.github/workflows/homologate_kaggle_worker_runtime.yml`.
  4. Adicionadas estatísticas reais (`lock_sha256`, `lock_bytes`, `lock_packages`, `lock_hash_entries`) ao `GITHUB_STEP_SUMMARY` e ao corpo da Pull Request.
  5. Fortalecido `test_promote_lock_workflow_invariants_are_manual_and_pr_only` em `kaggle_worker/tests/test_homologation_suite.py` para exigir `actions: read`, `setup-python` 3.11, `RUN_PIP_DRY_RUN=1` e referência a `homologate_kaggle_worker_runtime.yml`.

### Arquivos modificados/criados nesta revisão

| Arquivo | Ação | Tamanho (bytes) | SHA-256 |
|---|---|---:|---|
| `.github/workflows/promote_requirements_lock.yml` | Corrigido | `7578` | `5b497275697464ad12bda56ffacf77635d8d7b8239a073db0d0b3fa0a3792f39` |
| `kaggle_worker/tests/test_homologation_suite.py` | Atualizado | `9540` | `9e3227ece2ea906dcb42a5fd88685d17ba266f2954f6e2390bafd923d20fd912` |
| `docs/entregas/2026-12-29-kaggle-worker-homologacao-rev6.md` | Atualizado (seções 4.2 e 5, preservando histórico) | `9679` | `f22c3997ace90c2d55a60584b85879a31794f2d179c659e3a186316279de34eb` |
| `docs/entregas/2026-12-29-kaggle-worker-homologacao-rev7.md` | Criado | *(este arquivo)* | — |
| `docs/entregas/README.md` | Atualizado | `5555` | `7523b38091dc7d4c4d15622689b4e2ad0bacc7478d54f003621ad733c489301c` |

### Arquivos aprovados preservados sem alteração

- `kaggle_worker/tests/test_agent_s3_controlled_https.py` (`28824` bytes, `369a521937c7734c5e786ecf4c54b9938736f1ab7cc09e36894cbf6c23691445`)
- `.github/workflows/homologate_kaggle_worker.yml`
- `.github/workflows/homologate_kaggle_worker_runtime.yml`
- `.github/workflows/validate_kaggle_worker.yml`
- `kaggle_worker/config/kaggle_sync_manifest.json` (`enable_internet: false`, `enable_gpu: false`, `push_mode: "no_run"`)
- `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb`
- Todos os relatórios anteriores (`kaggle-sync-automation.md`, `kaggle-worker-homologacao.md`, `rev2`–`rev5`).

## 5. Resultados reais de testes locais (pós-correção)

| Verificação | Resultado | Detalhes |
|---|---|---|
| `bash -n kaggle_worker/scripts/*.sh` | **Aprovado** | `rc=0` em todos os scripts. |
| `bash -n` nos 2 blocos shell extraídos de `promote_requirements_lock.yml` | **Aprovado** | `block 1: rc=0`, `block 2: rc=0`. |
| `python3 -m kaggle_worker.homologation --worker-root kaggle_worker` | **`passed_with_pending`** | 8 verificações: `4 passed`, `4 passed_with_pending`, `0 failed` (pendências externas de runtime Kaggle/lockfile local/binários reais/GPU). |
| `scripts/ci` (`test_*.py`) | **Aprovado** | `39 tests in 0.553s — OK`. |
| `gateway_bridge/tests` | **Aprovado** | `27 tests in 31.981s — OK`. |
| `kaggle_worker/tests` | **Aprovado** | `62 tests in 4.553s — OK (skipped=7)` (inclui `test_promote_lock_workflow_invariants_are_manual_and_pr_only`). |
| Varredura de segredos nos arquivos tocados | **Aprovado** | Zero credenciais reais (única ocorrência da regex: asserção `self.assertNotIn("KGAT_", serialized)` em `test_homologation_suite.py:50`). |

*Observação transparente sobre logs brutos:* a API pública do GitHub retornou `HTTP 401 Requires authentication` ao tentar baixar os ZIPs dos artefatos (`18153926102` e `18154075736`) e `HTTP 403 Must have admin rights to Repository.` ao tentar ler `/logs` brutos dos Runs `52542285653` e `52542285632`. Portanto, as contagens numéricas exatas de testes dentro dos runners remotos e o conteúdo interno do `requirements.lock` não foram reproduzidos nem estimados aqui — apenas os status/durações/digests reais retornados pela API oficial.

## 6. Bloqueios externos reais e estado de segurança/conectividade

1. **Promoção de `kaggle_worker/requirements.lock` e PR/merge bloqueados neste ambiente por ausência de autenticação GitHub:**
   - Ferramentas/variáveis ausentes: `gh=None`, `GITHUB_TOKEN=NONE`, `GH_TOKEN=NONE`, `.git=False`, `KAGGLE_*=NONE`.
   - Por isso, este ambiente não consegue disparar `workflow_dispatch` em `promote_requirements_lock.yml`, baixar o artefato `18153926102` (`HTTP 401`), abrir PR nem realizar merge na `main`.
   - Nenhum hash foi inventado ou regenerado localmente.
   - **Ação objetiva pós-sincronização:** após sincronizar a correção de `promote_requirements_lock.yml` (que agora tem `actions: read` e `RUN_PIP_DRY_RUN=1`) na `main`, basta executar manualmente o workflow `Promote Verified requirements.lock (Manual PR Only)` (com `source_run_id` vazio ou `52542285653`) para baixar o artefato oficial byte-a-byte, validar com `pip --dry-run --require-hashes --no-deps`, abrir a PR `chore/promote-requirements-lock-52542285653` e revisá-la/mesclá-la na `main`.
2. **Pós-promoção (melhoria futura não bloqueante):** hoje `homologate_kaggle_worker_runtime.yml` dispara por `kaggle_worker/requirements.in` (não por `kaggle_worker/requirements.lock`) e regenera o lockfile a partir do PyPI em vez de testar diretamente o arquivo commitado. Após o merge do lockfile na `main`, recomenda-se ajustar esse workflow para também validar o `kaggle_worker/requirements.lock` commitado diretamente.
3. **Bloqueio de rede no Kaggle mantido (segurança inegociável):** o Kaggle oferece apenas chave binária global de Internet (`On`/`Off`), sem firewall ou allowlist de domínios de saída. Portanto:
   - `claudiorobertomelo/notebook47bff6217d` permanece com `enable_internet: false`, `enable_gpu: false`, `is_private: true` e modo `--no-run`.
   - Nenhuma execução remota do notebook foi iniciada, nenhum provedor externo foi acionado e nenhum segredo foi exposto.
   - **Alternativa técnica segura necessária antes de executar missões reais:** utilizar um runtime/worker com firewall de saída por domínio (egress allowlist restrita apenas ao domínio HTTPS do Gateway) ou aguardar controle de egresso granular no provedor de execução — nunca habilitar Internet global no Kaggle para a missão `demo_noop` ou futuras missões.
