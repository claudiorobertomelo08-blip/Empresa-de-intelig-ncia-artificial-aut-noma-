# Entrega — Revisão 3: Resolução do Conflito `ERESOLVE` no Workflow de Homologação

## 1. Identificação

- **Data:** `2026-12-29`
- **Repositório oficial:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch:** `main`
- **Commit de referência (Run `52535274747`):** `0fe872177e6ac02b77faf550514e9ef08c5c5374`
- **Run oficial anterior (falha 1 — `tsx`):** [`52534189472`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52534189472) (commit `5cc52a910072c16d26f50cf85d6cefcad2e4147a`) — `completed/failure`
- **Run oficial atual auditado (falha 2 — `ERESOLVE`):** [`52535274747`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52535274747) (commit `0fe872177e6ac02b77faf550514e9ef08c5c5374`) — `completed/failure`
- **Relatórios anteriores preservados sem alteração:**
  - [`kaggle-worker-homologacao.md`](./kaggle-worker-homologacao.md) (`SHA-256: 69d45c64beb67fa9fed9240fe639ceb0d6a9b594ce7e3c5ab022aa1683cd4aaf`)
  - [`2026-12-29-kaggle-worker-homologacao-rev2.md`](./2026-12-29-kaggle-worker-homologacao-rev2.md) (`SHA-256: 5bc94aa7f806b6517c1d3b041ca4c1890eecd46cbf2a5c55e8b0c4fc614ab8ef`)

## 2. Histórico objetivo das duas falhas no CI

1. **Falha 1 — Run `52534189472` (`5cc52a910072c16d26f50cf85d6cefcad2e4147a`):**
   - As 8 verificações independentes passaram, mas 5 testes em `gateway_bridge/tests` falharam com `FileNotFoundError: [Errno 2] No such file or directory: 'tsx'`, pois o runner não tinha Node.js nem as dependências de `package.json`.
2. **Falha 2 — Run `52535274747` (`0fe872177e6ac02b77faf550514e9ef08c5c5374`):**
   - Steps 1–4 (`Checkout`, `Setup Python 3.11`, `Setup Node.js 22`) passaram.
   - Step 5 (`npm install --no-audit --no-fund --no-package-lock`) falhou com `ERESOLVE` no npm 10:
     - `vite@8.4.6` (resolvido de `"vite": "^8.3.0"`) declara `peerOptional esbuild@"^0.27.0 || ^0.28.0"`.
     - O `package.json` declara `dev esbuild@"^0.25.0"` (resolvido como `esbuild@0.25.12`), conflitando com `esbuild@0.28.2`.
   - Os steps 6–11 ficaram `skipped`.

## 3. Análise técnica e solução aplicada

### Por que instalar apenas `tsx`, `express` e `dotenv` não é suficiente

- `dist/` consta no `.gitignore` e não existe em um checkout limpo do GitHub Actions.
- Em `server.ts:1652`, `const isProd = process.env.NODE_ENV === 'production' && fs.existsSync(path.join(__dirname, 'dist'));` avalia `false`.
- Assim, todos os testes de `gateway_bridge/tests/test_console_security.py` que sobem `server.ts` executam `await import('vite')` e carregam `vite.config.ts` (que importa `@vitejs/plugin-react` e `@tailwindcss/vite`, e pré-empacota `react`, `react-dom`, `react-dom/client` e `lucide-react`). Além disso, `test_dev_setup_isolated_works_once_and_locks` cria symlink direto para `REPO_ROOT/node_modules`.

### Solução isolada aplicada

Sem alterar `package.json`, sem atualizar `vite` ou `esbuild`, sem gerar `package-lock.json` e sem usar `--force`:

1. **`.github/workflows/homologate_kaggle_worker.yml`**
   - Step 5 alterado para `npm install --no-audit --no-fund --no-package-lock --legacy-peer-deps` **exclusivamente no runner descartável do GitHub Actions**, com comentário explícito justificando o conflito `peerOptional` `esbuild` do `vite@8.4.6`.
   - Step 6 ampliado para verificar `command -v tsx`, `tsx --version`, versões resolvidas (`express`, `dotenv`, `tsx`, `vite`, `esbuild` em `evidence_homologation/runtime_tools.txt`) e imports ESM reais: `express`, `dotenv`, `vite`, `@vitejs/plugin-react` e `@tailwindcss/vite`.
   - Mantidas intactas todas as garantias de segurança (`permissions: contents: read`, `persist-credentials: false`, zero Secrets, zero push/execução no Kaggle, Internet do Kaggle desabilitada, zero commits/loops).
2. **`kaggle_worker/tests/test_homologation_suite.py`**
   - Atualizado `test_homologation_workflow_invariants_are_safe_and_loop_free` para exigir `--legacy-peer-deps`, checagem de imports `express` e `dotenv`, e proibir `--force`.

## 4. Arquivos modificados e evidência de integridade (SHA-256)

| Arquivo | Status | Bytes | SHA-256 |
|---|---|---:|---|
| `.github/workflows/homologate_kaggle_worker.yml` | Modificado | `6524` | `0afd6a9cf925430750fe7bd03752addcd35dc9de87fc1930e4f58527fdb706d0` |
| `kaggle_worker/tests/test_homologation_suite.py` | Modificado | `7300` | `95d48c38bff8135623a68736b37452010d8c9ff86eeb630924d910277571e956` |
| `package.json` | Preservado (inalterado) | `872` | `d7cb905a926431f7f6160b552c75ecf228decd372cb04142be71bd7d968ab565` |
| `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` | Preservado (inalterado) | — | `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1` |
| `kaggle_worker/config/kaggle_sync_manifest.json` | Preservado (inalterado) | — | `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043` |
| `docs/entregas/kaggle-worker-homologacao.md` | Preservado (inalterado) | `15723` | `69d45c64beb67fa9fed9240fe639ceb0d6a9b594ce7e3c5ab022aa1683cd4aaf` |
| `docs/entregas/2026-12-29-kaggle-worker-homologacao-rev2.md` | Preservado (inalterado) | `9279` | `5bc94aa7f806b6517c1d3b041ca4c1890eecd46cbf2a5c55e8b0c4fc614ab8ef` |

## 5. Resultados reais de testes locais (pós-correção)

| Verificação | Resultado real |
|---|---|
| Reprodução isolada em diretório temporário (`package.json` copiado) **sem** `--legacy-peer-deps` | Reproduziu exatamente `ERESOLVE`: `vite@8.4.6` (`peerOptional esbuild@"^0.27.0 || ^0.28.0"`) vs `dev esbuild@"^0.25.0"` (`0.25.12`) |
| Reprodução isolada em diretório temporário (`package.json` copiado) **com** `--legacy-peer-deps` | `exit 0` (`added 286 packages in 7s`, `LOCKFILE_CREATED=false`) |
| Ferramentas e imports ESM locais | `node v22.24.0`, `npm 10.9.9`, `Python 3.11.2`, `OpenSSL 3.0.22`, `tsx v4.23.15` (`/usr/local/bin/tsx`), `resolved_versions={"express":"4.22.3","dotenv":"17.4.2","tsx":"4.23.16","vite":"8.4.6","esbuild":"0.25.12"}`, `node_deps_ok=true` (incluindo `@vitejs/plugin-react` e `@tailwindcss/vite`) |
| `bash -n kaggle_worker/scripts/*.sh` | `OK` |
| `python3 -m kaggle_worker.homologation --worker-root kaggle_worker` | `passed_with_pending` — `4 passed` (`H5`–`H8`), `4 passed_with_pending` (`H1`–`H4`), `0 failed` |
| `python3 -m unittest discover -s scripts/ci -p 'test_*.py'` | `Ran 39 tests in 0.419s — OK` |
| `python3 -m unittest discover -s gateway_bridge/tests` | `Ran 27 tests in 31.984s — OK` |
| `python3 -m unittest discover -s kaggle_worker/tests` | `Ran 56 tests in 0.657s — OK (skipped=6)` |
| Lockfile na raiz | `LOCKFILE_EXISTS=false` |

## 6. Estado real no GitHub Actions (separado dos testes locais)

- **Run `52534189472`** (`5cc52a910072c16d26f50cf85d6cefcad2e4147a`): **`failure`** (`tsx` ausente no runner).
- **Run `52535274747`** (`0fe872177e6ac02b77faf550514e9ef08c5c5374`): **`failure`** (`ERESOLVE` entre `vite@8.4.6` e `esbuild@^0.25.0`).
- **Novo Run oficial pós-rev3:** **PENDENTE** — não executado a partir deste sandbox. A aprovação integral do CI remoto **não** é declarada enquanto não existir um Run oficial concluído com `status: completed` e `conclusion: success` em todas as etapas obrigatórias.

## 7. Pendências, limitações e preservação

- **Limitação concreta deste ambiente:** não há `GITHUB_TOKEN`, `GH_TOKEN`, credenciais `KAGGLE_*` nem repositório `.git` local; portanto, o envio desta revisão para a branch `main` e a execução/acompanhamento do novo Run oficial no GitHub Actions não podem ocorrer diretamente deste sandbox.
- **Pendências técnicas externas já mapeadas nas 8 verificações (`H1`–`H4`):** runtime Kaggle real com GPU NVIDIA (`H1`), geração de `requirements.lock` com hashes SHA-256 reais via PyPI (`H2`), binários reais Xvfb/xauth/Chromium (`H3`) e execução real do SDK `gui-agents==0.3.2` com modelos HTTPS (`H4`).
- **Pendência estrutural futura (fora do escopo desta correção):** alinhar em tarefa própria o intervalo de `esbuild` com `vite` 8 no `package.json`, quando houver revisão controlada das dependências da aplicação.
- **Limites preservados:** nenhuma execução remota no Kaggle, Internet do Kaggle desabilitada, nenhuma missão externa, nenhuma publicação/mensagem/gasto, nenhum Secret exposto ou alterado, notebook e manifesto de sincronização intactos, último push real `--no-run` preservado no Run `52530659386`.
