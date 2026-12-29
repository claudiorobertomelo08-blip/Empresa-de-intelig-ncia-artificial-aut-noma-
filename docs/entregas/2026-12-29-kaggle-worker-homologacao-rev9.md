# Entrega — Revisão 9: Correção do `stale info` e Promoção Idempotente Sem Force Push

## 1. Identificação

- **Data:** 2026-12-29
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch oficial:** `main` (commit auditado: `038d5eda759a6b186650606052ed3dbee14f88a8`)
- **Run falho investigado:** [`52546020062`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52546020062) (Job `162577544175` — `Promote Verified requirements.lock (Manual PR Only)`, **`failure`**)
- **Origem do artefato validado:** Run [`52542285653`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52542285653) (artefato `18153926102`, `requirements.lock` com `259524` bytes, `128` pacotes, `2957` hashes SHA-256, SHA-256 `55a17a97bd09b5c1eff04d1894d32ba0ad585681d3c821edd12e17a4ad01c280`).
- **Notebook Kaggle (preservado sem execução):** `claudiorobertomelo/notebook47bff6217d` (`enable_internet: false`, `enable_gpu: false`, `push_mode: "no_run"`).
- **Todos os 9 documentos anteriores em `docs/entregas/` preservados intactos.**

## 2. Diagnóstico raiz (verificado diretamente na API do GitHub)

1. **Causa exata do erro `[rejected] ... (stale info)` no Run `52546020062`:**
   - O workflow fazia checkout com `ref: main` e `fetch-depth: 1`, portanto o repositório local **não possuía tracking ref** para `origin/chore/promote-requirements-lock-52542285653`.
   - A branch remota `chore/promote-requirements-lock-52542285653` **já existia** no GitHub (`0630def2544cf146c7a10d3020c3a0e7a40bc35b`, `2026-12-29T14:54:07Z`, 2 minutos antes do Run `52546020062`).
   - Ao executar `git push --force-with-lease origin "${BRANCH}"` sem ref remota buscada localmente, o Git recusou o push com **`[rejected] ... (stale info)`**.
2. **Auditoria real da branch remota `chore/promote-requirements-lock-52542285653`:**
   - `compare/main...chore/promote-requirements-lock-52542285653`: `status=ahead`, `ahead_by=1`, `behind_by=0`, `base_commit=038d5eda759a6b186650606052ed3dbee14f88a8`.
   - Único arquivo alterado: `added kaggle_worker/requirements.lock` (`+3367/-0`, blob `e412d7dc304e59fcd98d3eb6f5a3182f54453101`).
   - Conteúdo bruto verificado via HTTPS: **`259524` bytes**, **`128` pacotes**, **`2957` entradas `--hash=sha256:`**, SHA-256 **`55a17a97bd09b5c1eff04d1894d32ba0ad585681d3c821edd12e17a4ad01c280`** (idêntico byte-a-byte ao artefato validado).
   - Pull Requests existentes: **`0`** (abertas ou fechadas).
   - `kaggle_worker/requirements.lock` na `main`: **`HTTP 404`**.

## 3. Correções implementadas (ciclo completo: falha detectada -> corrigida -> testada)

### 3.1. Novo script idempotente `scripts/ci/promote_requirements_lock.sh`

- **Sem sobrescrita forçada:** zero flags de force push; proíbe expressamente push para `main`/`master` e nunca executa merge automático.
- **Verificação prévia da `main`:** se `HEAD:kaggle_worker/requirements.lock` já existir com o mesmo SHA-256, encerra com `0` (`already_on_main`).
- **Inspeção real da branch remota (`git ls-remote --exit-code --heads`):**
  - Se não existe (`rc=2`): cria commit com apenas `kaggle_worker/requirements.lock` e publica com `git push -u origin "HEAD:refs/heads/${BRANCH}"` (push normal).
  - Se já existe (`rc=0`): faz `git fetch --no-tags --depth=1` da ref remota, compara o SHA-256 byte-a-byte e valida via `gh api repos/{REPO}/compare/main...{BRANCH}` que `ahead_by >= 1` e que o único arquivo alterado desde o merge-base é `kaggle_worker/requirements.lock` (funciona corretamente mesmo depois que `main` avança com novos commits).
    - **Idêntico e escopo limpo:** reutiliza a branch existente sem sobrescrever.
    - **Ausente, SHA-256 divergente ou arquivos extras:** falha fechada (`exit 1`) com diagnóstico explícito, preservando a branch remota intacta.
- **Idempotência de Pull Request:** verifica PR aberta antes de criar; se já existir, reutiliza sem duplicar. Registra PRs fechadas anteriormente apenas como contexto diagnóstico. Se `gh pr create` falhar por política do repositório, exibe dica acionável para *Allow GitHub Actions to create and approve pull requests* sem mascarar o erro.
- **Falhas intermediárias encontradas e corrigidas durante os próprios testes desta revisão:**
  1. Três chamadas `python3 - <<'PY' <<< "${VAR}"` tinham colisão de redirecionamento em `stdin` (`<<<` sobrescrevia o heredoc `<<'PY'`). Corrigidas passando os JSONs por variáveis de ambiente (`COMPARE_JSON`, `OPEN_PRS_JSON`, `CLOSED_PRS_JSON`).
  2. Um comentário em prosa citava literalmente o nome da flag proibida e disparou nosso próprio teste de invariantes. Reescrito o comentário sem relaxar a asserção de segurança.

### 3.2. Arquivos criados/modificados e hashes

| Arquivo | Ação | Tamanho (bytes) | SHA-256 |
|---|---|---:|---|
| `.github/workflows/promote_requirements_lock.yml` | Atualizado (delega etapa 5 a `scripts/ci/promote_requirements_lock.sh`) | `5981` | `47686835091e2652f842e08c51fc4c769a68213de81179bc926eac1c3ec67d40` |
| `scripts/ci/promote_requirements_lock.sh` | Criado | `10098` | `a57267b9400ddb7989fd81b413d0b95842e6c5db2cb599b20c73a2d33b2d3f24` |
| `scripts/ci/test_promote_requirements_lock.py` | Criado (9 testes reais com repositório bare Git + stub `gh`) | `16116` | `98c087f6138ea34bc7ab0e675b73ffd5c13546b0a0986ecb6ac981a083e95bee` |
| `kaggle_worker/tests/test_homologation_suite.py` | Atualizado (trava delegação ao script, `ls-remote`, ausência de force push e de `gh pr merge`) | `10024` | `8e7d82f9eaa6a0d9388da1289b8a122b6634a27e461334c8fb359d0f87e4373f` |
| `docs/entregas/2026-12-29-kaggle-worker-homologacao-rev9.md` | Criado | *(este arquivo)* | — |
| `docs/entregas/README.md` | Atualizado | `6669` | `85b2a157628dd6f3ce6cdc44d9472caa2bdd780b92c445c135725590e182b369` |

### Workflows e artefatos aprovados preservados sem alteração

- `.github/workflows/homologate_kaggle_worker.yml`
- `.github/workflows/homologate_kaggle_worker_runtime.yml` (H2/H3/H4 aprovados no Run `52542285653`)
- `.github/workflows/validate_kaggle_worker.yml`
- `kaggle_worker/config/kaggle_sync_manifest.json`
- `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb`

## 4. Resultados reais da regressão completa (pós-correção)

| Verificação | Resultado | Detalhes |
|---|---|---|
| `bash -n` (`promote_requirements_lock.sh`, `kaggle_worker/scripts/*.sh` e 2 blocos do workflow) | **Aprovado** | `ALL_BASH_OK` (`rc=0`). |
| `scripts/ci` (`test_*.py`, inclui 9 novos testes de `promote_requirements_lock.sh`) | **Aprovado** | `48 tests in 4.894s — OK` (cobre: criação com push normal, reuso em checkout shallow mesmo após avanço da `main`, PR duplicada evitada, SHA-256 divergente bloqueado sem sobrescrita, arquivos extras bloqueados, arquivo ausente bloqueado, `main` já idêntica, erro de permissão em `gh pr create`, entradas inválidas e invariantes sem force push/merge). |
| `kaggle_worker/tests` | **Aprovado** | `62 tests in 3.274s — OK (skipped=7)`. |
| `gateway_bridge/tests` | **Aprovado** | `27 tests in 34.164s — OK`. |
| `python3 -m kaggle_worker.homologation --worker-root kaggle_worker` | **`passed_with_pending`** | 8 verificações: `4 passed`, `4 passed_with_pending`, `0 failed` (pendências externas de runtime Kaggle/lockfile na `main`/binários reais/GPU). |
| Varredura de segredos nos 4 arquivos tocados | **Aprovado** | Zero credenciais reais (única ocorrência da regex: asserção `self.assertNotIn("KGAT_", serialized)` em `test_homologation_suite.py:50`). |

## 5. Situação real da Pull Request e bloqueio externo

- **Pull Request:** **ainda NÃO criada** (etapa pendente de execução manual do workflow após sincronização desta correção na `main`, pois este ambiente não possui autenticação GitHub para `workflow_dispatch`, conforme já comprovado pelo `HTTP 401` registrado na rev8 — chamada não repetida nesta revisão).
- **Merge na `main`:** **não realizado** (proibido pela ordem e pelo próprio workflow).
- **Próximo passo objetivo após sincronizar na `main`:** disparar manualmente **`Promote Verified requirements.lock (Manual PR Only)`** com `source_run_id = 52542285653`. O workflow validará e reutilizará a branch existente `chore/promote-requirements-lock-52542285653` (`0630def2`, SHA-256 `55a17a97bd09b5c1eff04d1894d32ba0ad585681d3c821edd12e17a4ad01c280`) sem force push e abrirá a Pull Request revisável para `main`.
- **Segurança Kaggle mantida:** `claudiorobertomelo/notebook47bff6217d` permanece com `enable_internet: false`, `enable_gpu: false`, modo `--no-run` e sem execução remota.
