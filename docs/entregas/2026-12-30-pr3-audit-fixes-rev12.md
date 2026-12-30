# Revisão 12 — Correções da Auditoria Técnica da PR #3 (`feat/auto-homologacao-pr-head`)

## 1. Identificação

- **Data:** `2026-12-30`
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch alvo:** `feat/auto-homologacao-pr-head`
- **PR:** [`#3`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/pull/3) (mantida aberta, sem merge/aprovação/fechamento)
- **Commit base da PR #3 (remoto antes desta rodada):** `7a15322c85cd31fcd9711f8edc2e2f61b4bb643a`
- **Commit base de `main`:** `4e7241b86b9a241185703c0250ad53f8b1aa71f0`
- **SHA do commit final desta rodada:** **não gerado neste ambiente** (ausência de `.git` e de credenciais GitHub — `GITHUB_TOKEN`/`gh`/PAT — impede `git commit` e push remoto; sincronização para `feat/auto-homologacao-pr-head` pendente).
- **PRs preservadas sem alteração:** `#1` (`0630def2`), `#2` (`37efff20`) e `#3` (`7a15322c`).

## 2. Diagnóstico e causa raiz

A auditoria técnica independente sobre o commit `7a15322c` da PR #3 identificou quatro lacunas reais:

1. **Execução indevida em `already_on_base`:**
   - Em `scripts/ci/promote_requirements_lock.sh`, o caminho `already_on_base` emitia `head_sha="$(git rev-parse HEAD)"`.
   - Em `.github/workflows/promote_requirements_lock.yml`, os jobs `homologate_pr_offline` e `homologate_pr_runtime` usavam apenas `if: needs.promote.outputs.head_sha != ''`, disparando ambos mesmo quando nenhuma PR era criada ou reutilizada.
2. **Emissão prematura e não confirmada de `head_sha`:**
   - `branch` e `head_sha` eram emitidos antes de consultar a PR.
   - Na reutilização (`gh pr list`), o campo `headRefOid` não era solicitado nem comparado ao SHA real da branch remota.
   - Na criação (`gh pr create`), a PR criada não era consultada via `gh pr view` para confirmar `number`, `url` e `headRefOid`.
   - Não havia validação fail-closed contra PR inexistente, JSON vazio/inválido, múltiplas PRs abertas ou divergência de SHA pós-push.
3. **Permissões amplas no topo do workflow:**
   - `promote_requirements_lock.yml` declarava `actions: read`, `contents: write` e `pull-requests: write` em nível global do workflow em vez de isolá-las apenas no job `promote`.
4. **Cobertura insuficiente de testes:**
   - Faltavam testes automatizados para `pr_created` com SHA confirmado, `pr_reused` com `headRefOid` confirmado, `already_on_base` sem `head_sha` e sem disparo dos jobs, divergência de SHA, PR inexistente/inválida, múltiplas PRs abertas, menor privilégio e ausência de secrets/merge automático.

## 3. Soluções implementadas e arquivos modificados

| Arquivo | Tamanho (B) | SHA-256 | Alterações aplicadas |
|---|---:|---|---|
| `.github/workflows/promote_requirements_lock.yml` | 7448 | `384b7080784ed12c350ab5dc91d8870d33089349d65ad4de286d0b70f8e66a30` | `permissions: {}` no topo; `actions: read`, `contents: write`, `pull-requests: write` apenas no job `promote`; `contents: read` (sem `actions: read`) nos jobs `homologate_pr_offline` e `homologate_pr_runtime`; condição estrita `if: (needs.promote.outputs.status == 'pr_created' || needs.promote.outputs.status == 'pr_reused') && needs.promote.outputs.head_sha != ''`; zero `secrets:` e zero merge/aprovação automática. |
| `.github/workflows/homologate_kaggle_worker.yml` | 7077 | `5e2b1b7124a4d8980657303216bd95c285acddb46b07989f2c86e80607543f39` | Preservado suporte a `workflow_call` com `inputs.checkout_ref`, `permissions: contents: read`, `persist-credentials: false`, `ref: ${{ inputs.checkout_ref || github.sha }}` e grupo de concorrência por PR/SHA/branch. |
| `.github/workflows/homologate_kaggle_worker_runtime.yml` | 13014 | `4e823e40a6837d3d4a696d641bd6aab8bb3150772b3121ff33b791e1d29490b0` | Preservado suporte a `workflow_call` com `inputs.checkout_ref` e `inputs.regenerate_lock` (`default: false`), `permissions: contents: read`, `persist-credentials: false`, `ref: ${{ inputs.checkout_ref || github.sha }}` e grupo de concorrência por PR/SHA/branch. |
| `scripts/ci/promote_requirements_lock.sh` | 16156 | `ed97e6de1a8e604252073a9676e189da8620d62187ad471d223b63cbe7b6b46d` | Adicionados `emit_output`, `is_valid_git_sha` e `verify_pr_json_and_sha` (fail-closed); `already_on_base` emite `head_sha=` e `pr_number=` vazios; pós-push confirma SHA remoto via `git ls-remote`; `gh pr list` consulta `number,url,headRefOid`; `gh pr create` é seguido de `gh pr view --json number,url,headRefOid`; bloqueia múltiplas PRs abertas, ausência/erro de consulta ou divergência de SHA sem emitir outputs; mantém idempotência e zero force push. |
| `scripts/ci/test_promote_requirements_lock.py` | 29910 | `05d0584b4cd0649cb0803a09cc679f257bc3c66caa207256142c84227bdbbc63` | Stub de `gh` ampliado com `headRefOid` real da branch remota e `gh pr view`; novos testes cobrindo os 7 cenários da auditoria (criação confirmada, reutilização confirmada, `already_on_base` sem jobs, divergência em reutilização e criação, falha em `gh pr view`, JSON vazio/sem `headRefOid`, múltiplas PRs abertas, matriz da condição `if:`, menor privilégio e ausência de secrets/auto-merge). |
| `kaggle_worker/tests/test_homologation_suite.py` | 10938 | `4c6b9741bec735cf50872daed35c248afca3ff22907446a8e48c123c0c7eebfb` | Invariantes atualizadas para validar `permissions: {}` no topo, permissões escopadas por job, condição exata `(pr_created || pr_reused) && head_sha != ''` nos dois jobs, `headRefOid`, `gh pr view`, ausência de `secrets:`/`secrets.` e bloqueio de aprovação/merge automático. |

## 4. Testes executados e resultados (locais)

Nenhum workflow remoto foi disparado e nenhum notebook foi executado no Kaggle.

| Verificação | Comando / escopo | Resultado real |
|---|---|---|
| Sintaxe Shell | `bash -n scripts/ci/promote_requirements_lock.sh kaggle_worker/scripts/*.sh` | **OK** (`exit 0`) |
| Estrutura YAML e blocos `run: \|` | Validação de indentação/tabs, existência de `uses: ./...` e `bash -n` nos 17 blocos `run: \|` dos 3 workflows | **OK** (`17` blocos verificados, `exit 0`) |
| Suíte `scripts/ci` | `python3 -m unittest discover -s scripts/ci -p 'test_*.py' -v` | **OK** (`54` testes, `8.386s`) |
| Suíte `gateway_bridge` | `python3 -m unittest discover -s gateway_bridge/tests -v` | **OK** (`27` testes, `27.869s`) |
| Suíte `kaggle_worker` | `PYTHONPATH=kaggle_worker/src python3 -m unittest discover -s kaggle_worker/tests -v` | **OK** (`68` testes, `skipped=7`, `3.658s`) |
| 8 verificações independentes | `PYTHONPATH=kaggle_worker/src python3 -m kaggle_worker.homologation --worker-root kaggle_worker` | **`passed_with_pending`** (`total=8`, `passed=4`, `passed_with_pending=4`, `failed=0`, `remote_kaggle_execution=false`, `kaggle_internet_enabled=false`) |
| Varredura de segredos | Regex nos 6 arquivos alterados | **`NO_SECRETS`** |

### Ressalva sobre `PyYAML`

O módulo `yaml` (`PyYAML`) não está instalado neste ambiente; a validação estrutural dos workflows verificou ausência de tabs, indentação par, existência dos caminhos `uses: ./.github/workflows/...`, blocos por job, permissões, condições e sintaxe Bash de todos os 17 blocos `run: |`. A validação sintática completa pelo parser YAML oficial do GitHub Actions ocorrerá quando a branch sincronizada executar no GitHub.

## 5. Limitações restantes e pendências

1. **Sincronização com o GitHub (bloqueio de ambiente):** este ambiente não dispõe de `.git` nem de `GITHUB_TOKEN`/`gh`/PAT. As alterações estão prontas localmente sobre os arquivos exatos da PR #3 (`7a15322c`), mas **ainda não foram commitadas/enviadas** para `feat/auto-homologacao-pr-head`.
2. **Comprovação real de `workflow_call` sem aprovação repetida:** testes locais e execuções normais de `pull_request` **não comprovam** a eliminação da aprovação repetida em PRs criadas por `GITHUB_TOKEN`. Essa validação real depende de execução manual autorizada pelo fundador do workflow `Promote Verified requirements.lock (Manual PR Only)` após o merge da PR #3.
3. **Execução remota e travas de segurança preservadas:**
   - PRs `#1`, `#2` e `#3` permanecem abertas, sem aprovação e sem merge.
   - Kaggle permanece com `enable_internet: false`, `enable_gpu: false`, sem execução remota e sem uso de provedores externos ou segredos.
   - Validação real de GPU/runtime Kaggle (H1) e liberação controlada de egress continuam pendentes.
