# Entrega — Revisão 6: Correção do Isolamento TLS em H4 e Promoção Segura de `requirements.lock` via PR

## 1. Identificação

- **Data:** 2026-12-29
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch oficial:** `main`
- **Commit de referência (estado remoto auditado):** `9941f1731770329f048881739194ded2f3127e53`
- **Execuções oficiais no GitHub Actions (referência `9941f173`):**
  - Offline: Run [`52540736459`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52540736459) — **`success`**
  - Runtime H2/H3/H4: Run [`52540736493`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52540736493) — **`failure`** (Steps 1–7 `success` com H2 e H3 aprovados; Step 8 H4 `failure` exclusivamente na verificação de certificado não confiável; Steps 10–11 `success`, artefato `kaggle-worker-runtime-h2-h3-h4-52540736493`, ID `18152738076`, `245812` bytes, expira em `2027-01-12T14:26:52Z`)
- **Último envio `--no-run` ao Kaggle (preservado):** Run `52530659386` (`47e97086043098a070dc6c27fdbfb17e8e40f826`) — notebook `claudiorobertomelo/notebook47bff6217d` (`enable_internet: false`, `enable_gpu: false`, sem execução remota).
- **Relatórios anteriores preservados intactos:**
  - `docs/entregas/kaggle-sync-automation.md`
  - `docs/entregas/kaggle-worker-homologacao.md`
  - `docs/entregas/2026-12-29-kaggle-worker-homologacao-rev2.md`
  - `docs/entregas/2026-12-29-kaggle-worker-homologacao-rev3.md`
  - `docs/entregas/2026-12-29-kaggle-worker-homologacao-rev4.md`
  - `docs/entregas/2026-12-29-kaggle-worker-homologacao-rev5.md`

## 2. Diagnóstico objetivo

1. **H2 e H3 preservados:** No Run `52540736493`, a geração/validação do `requirements.lock` (H2, com `--require-hashes --no-deps`) e a execução real de `Xvfb`/`xauth`/Chromium (H3) passaram novamente. Nenhuma alteração foi feita em H2 ou H3.
2. **Protocolo Agent S3 real confirmado:** A correção da revisão 5 funcionou no SDK real `gui-agents==0.3.2` — `agent.click(...)`, `agent.done()`, grounding e bloqueio do payload malicioso (sentinela ausente) foram exercitados sem falhas.
3. **Causa raiz da única falha restante em H4 (`res_untrusted.reachable == True`):** Em `kaggle_worker/tests/test_agent_s3_controlled_https.py`, o bloco que testava `probe_model_endpoint(...)` contra o certificado autoassinado temporário estava **dentro** de `with mock.patch.dict(os.environ, {"SSL_CERT_FILE": str(cert_path), "REQUESTS_CA_BUNDLE": str(cert_path), ...})`. Como resultado, a cadeia padrão usada por `ssl.create_default_context()` confiava na CA temporária durante o teste de certificado não confiável.
4. **Inclusão permanente de `requirements.lock` sem transferência manual:** O download direto de artefatos do GitHub Actions sem token retorna `HTTP 401`, e este ambiente local não possui `GITHUB_TOKEN`, `GH_TOKEN` nem `.git`. Para incluir o arquivo **exato** gerado por H2 sem inventar hashes e sem pedir ao fundador que baixe e transfira arquivos manualmente, era necessário um mecanismo automatizado dentro do próprio GitHub Actions.

## 3. Solução implementada e arquivos alterados/criados

| Arquivo | Ação | Tamanho (bytes) | SHA-256 | Resumo |
|---|---|---:|---|---|
| `kaggle_worker/tests/test_agent_s3_controlled_https.py` | Atualizado | `28824` | `369a521937c7734c5e786ecf4c54b9938736f1ab7cc09e36894cbf6c23691445` | Encerramento `adapter.close()` e checagem pós-close movidos para o passo 7 (dentro do escopo do SDK). Bloco 8 (probes HTTPS) movido **para fora** do `patch.dict(SSL_CERT_FILE/REQUESTS_CA_BUNDLE)`: valida certificado confiável (`200`), redirecionamento (`302`), HTTP `500`, HTTP `401` e isola explicitamente `res_untrusted` removendo `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE` e `SSL_CERT_DIR` via `clean_tls_env` (com `assertNotIn` para `SSL_CERT_FILE` e `REQUESTS_CA_BUNDLE`). Mesmo isolamento aplicado ao teste offline `test_probe_model_endpoint_verifies_tls_redirects_and_http_errors`. Validação TLS mantida estritamente rígida (`CERT_REQUIRED`, `check_hostname=True`). |
| `.github/workflows/promote_requirements_lock.yml` | Criado | `5072` | `a53cc0ca18e91c097878f39b35de5f518616e592a8863be19755749b672c5287` | Workflow **exclusivamente manual** (`workflow_dispatch`, entrada opcional `source_run_id` validada por `^[0-9]+$`) usando apenas o `GITHUB_TOKEN` temporário da própria execução (`contents: write`, `pull-requests: write`). Baixa o artefato `kaggle-worker-runtime-h2-h3-h4-<run_id>`, copia `requirements.lock` byte-a-byte para `kaggle_worker/requirements.lock`, valida com `bash kaggle_worker/scripts/verify_lock.sh` e abre uma Pull Request revisável (`chore/promote-requirements-lock-<run_id>`) contra `main`, sem push direto em `main`, sem loops automáticos, sem Secrets externos e sem executar Kaggle. |
| `kaggle_worker/tests/test_homologation_suite.py` | Atualizado | `9236` | `9fdef624dbc4a69fad22d86cc4b0f787d4f1ac2dddc25781f425d7ca2c98d007` | Adicionado `test_promote_lock_workflow_invariants_are_manual_and_pr_only` garantindo disparo manual, ausência de push trigger, presença de `verify_lock.sh` e `gh pr create`, alvo `kaggle_worker/requirements.lock` e ausência de `kaggle kernels push`, `enable_internet: true`, `KAGGLE_API_TOKEN` e `KAGGLE_KEY`. |

### Arquivos críticos preservados sem alteração

- `.github/workflows/homologate_kaggle_worker.yml`
- `.github/workflows/homologate_kaggle_worker_runtime.yml`
- `.github/workflows/validate_kaggle_worker.yml`
- `kaggle_worker/config/kaggle_sync_manifest.json`
- `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb`
- `package.json`

## 4. Resultados reais de testes

### 4.1. Execuções locais/offline (após as alterações desta revisão)

| Verificação | Resultado real | Detalhes |
|---|---|---|
| `bash -n kaggle_worker/scripts/*.sh` | **Aprovado** (`BASH_N_OK`) | Sintaxe shell válida em todos os scripts. |
| `python3 -m kaggle_worker.homologation --worker-root kaggle_worker` | **`passed_with_pending`** | 8 verificações: `4 passed`, `4 passed_with_pending`, `0 failed` (`H1`–`H4` com pendências externas de runtime Kaggle/lockfile/binários reais/GPU). |
| `scripts/ci` (`test_*.py`) | **Aprovado** | `39 tests in 0.817s — OK`. |
| `gateway_bridge/tests` | **Aprovado** | `27 tests in 32.273s — OK`. |
| `kaggle_worker/tests` | **Aprovado** | `62 tests in 4.345s — OK (skipped=7)` (inclui `test_promote_lock_workflow_invariants_are_manual_and_pr_only`). |
| `test_agent_s3_controlled_https.py` (isolado) | **Aprovado** | `4 tests in 2.458s — OK (skipped=1)`; os 3 testes offline passaram e o teste do SDK real foi ignorado localmente por exigir `KW_RUN_CONTROLLED_SDK_TEST=1` em runner com `gui-agents==0.3.2`. |
| Varredura de segredos nos 3 arquivos tocados | **Aprovado** | Nenhuma credencial encontrada (única ocorrência da regex foi a asserção `self.assertNotIn("KGAT_", serialized)` em `test_homologation_suite.py:50`). |

### 4.2. Execução remota oficial (status honesto)

- **H4 com isolamento TLS corrigido:** **PENDENTE** — o teste real com `gui-agents==0.3.2` e TLS padrão do `ubuntu-22.04` só poderá ser considerado aprovado após sincronização deste commit na `main` e conclusão `success` do workflow `Homologate Kaggle Worker Runtime (H2 Lock, H3 GUI, H4 Controlled S3)`.
- **Inclusão permanente de `kaggle_worker/requirements.lock`:** **PENDENTE** — pronta para ocorrer via Pull Request ao disparar `.github/workflows/promote_requirements_lock.yml` sobre o Run aprovado (sem alterar nenhum hash e sem download manual pelo fundador).

## 5. Limitações concretas preservadas e próximo passo objetivo

1. **Bloqueio de rede no Kaggle mantido:** O Kaggle oferece apenas controle binário global de Internet (`On`/`Off`), sem firewall ou allowlist de domínios de saída. Portanto, `claudiorobertomelo/notebook47bff6217d` permanece com `enable_internet: false`, `enable_gpu: false` e modo `--no-run`, **sem execução remota**.
2. **Limitações do ambiente local:** Sem `.git`, `GITHUB_TOKEN`, `GH_TOKEN`, `KAGGLE_*`, `pip3`/`ensurepip`, `Xvfb`, `xauth`, Chromium ou `gui-agents==0.3.2` instalados localmente.
3. **Próximo passo objetivo:** Sincronizar estas alterações na `main` para disparar automaticamente o workflow de runtime H2/H3/H4 (e o workflow offline) e confirmar H4 verde; em seguida, disparar `.github/workflows/promote_requirements_lock.yml` (manualmente) para abrir a Pull Request com o `kaggle_worker/requirements.lock` exato do Run aprovado.
