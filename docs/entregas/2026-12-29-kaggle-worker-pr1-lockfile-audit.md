# Entrega — Revisão 10: Auditoria Técnica Completa da PR nº 1 (`requirements.lock`) e Correção de `setuptools` / Cobertura de PR

## 1. Escopo e identificação

- **Data:** 2026-12-30
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **PR auditada:** [`#1`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/pull/1) (`open`, `draft: false`, `merged: false`, `mergeable: true`, `mergeable_state: clean`)
  - Branch: `chore/promote-requirements-lock-52542285653`
  - Commit da PR: `0630def2544cf146c7a10d3020c3a0e7a40bc35b`
  - Base `main`: `17020b4bba825d9c6cfe8a78a7de87bfc42e83c9` (Run offline `52548496675` = `success`; Run `52554184398` `Promote Verified requirements.lock` = `success`, criou a PR nº 1 sem force push reutilizando a branch existente)
  - Único arquivo alterado na PR: `added kaggle_worker/requirements.lock` (`+3367/-0`, blob `e412d7dc304e59fcd98d3eb6f5a3182f54453101`)
  - **Checks reais na PR nº 1:** apenas **1 check run** — `CodeRabbit: completed / skipped` (*"Bot user detected"*). **Nenhum check de GitHub Actions executou na PR nº 1** (CodeRabbit `skipped` **não** é aprovação).
- **Notebook Kaggle (preservado sem execução):** `claudiorobertomelo/notebook47bff6217d` (`enable_internet: false`, `enable_gpu: false`, `push_mode: "no_run"`).

## 2. Auditoria forense do `requirements.lock` da PR nº 1 (contra PyPI ao vivo)

| Critério verificado | Resultado real | Evidência |
|---|---|---|
| Integridade do arquivo | **Confirmado** | `259524` bytes, `3367` linhas, SHA-256 `55a17a97bd09b5c1eff04d1894d32ba0ad585681d3c821edd12e17a4ad01c280` (idêntico ao artefato do Run `52542285653`). |
| Estrutura e sintaxe | **Confirmado** | `128` pacotes fixados com `==`, `2957` entradas `--hash=sha256:` (todas únicas e válidas em 64 hex), `0` pacotes sem hash, `0` duplicados, `0` flags de índice/URLs suspeitas (`--index-url`, `--extra-index-url`, `http://`, `git+`, `file://`). |
| Conferência de hashes no PyPI (128/128) | **Confirmado** | `0` hashes divergentes contra os digests oficiais do PyPI (`fetch_errs: []`, `yanked: []`). |
| Pins diretos (`requirements.in`) | **Confirmado** | `gui-agents==0.3.2` (`<=3.12,>=3.9`, 2 hashes), `playwright==1.66.1` (`>=3.10`, 9 hashes), `pyvirtualdisplay==3.0` (2 hashes). |
| Compatibilidade Python 3.11 / Linux x86_64 | **Confirmado** | `0` conflitos de `requires_python` para Python `3.11.11`; `0` pacotes sem wheel ou sdist compatível. As 3 entradas reportadas de `pyscreeze==1.0.1` referem-se apenas a `python_version == "3.4"`, `"3.5"` e `"3.6"` (inativas no 3.11). |
| Pacotes apenas `sdist` no Linux x86_64 | **Nota técnica** | 7 pacotes (`mouseinfo==0.1.3`, `pyautogui==0.9.54`, `pygetwindow==0.0.9`, `pyrect==0.2.0`, `pyscreeze==1.0.1`, `python3-xlib==0.15`, `pytweening==1.2.0`) são instalados via sdist; não há erro de compatibilidade, mas exigem toolchain de build limpa em ambiente com hashes. |
| Dependências ausentes / conflitos | **1 DEFEITO REAL** | **`modelscope==1.40.3` declara dependência de runtime incondicional em `setuptools`** (sem extra e sem marker). Além disso, `paddlepaddle==3.3.1` declara `setuptools; python_version >= "3.12"`. |

## 3. Problemas encontrados e causa raiz

### Problema 1 — Aviso de `setuptools` não fixado (linhas 3364–3367) **NÃO é benigno**

- O arquivo da PR nº 1 termina com:
  > `# WARNING: The following packages were not pinned, but pip requires them to be pinned when the requirements file includes hashes and the requirement is not satisfied by a package already installed. Consider using the --allow-unsafe flag.`
  > `# setuptools`
- **Causa raiz:** `kaggle_worker/scripts/generate_lock.sh` executava `pip-compile` **sem `--allow-unsafe`**. Por padrão, o `pip-tools` omite `setuptools`, tratando-o como pacote "unsafe".
- **Origem exata (confirmada no PyPI):** `gui-agents==0.3.2` → `paddleocr==3.8.0` → `paddlex==3.8.0` → **`modelscope==1.40.3`**, cujo `requires_dist` contém **`setuptools` incondicional** (além de `paddlepaddle==3.3.1` exigir `setuptools; python_version >= "3.12"`).
- **Consequência técnica:** O `requirements.lock` atual da PR nº 1 **não é autossuficiente**. O teste anterior (`pip install --require-hashes --no-deps`) passou apenas porque `--no-deps` mascarou a dependência ausente e o `python3.11 -m venv` já trazia um `setuptools` não fixado por acidente. Em um venv limpo sem `setuptools` pré-instalado (ou Python 3.12 / container enxuto), `pip install --require-hashes -r kaggle_worker/requirements.lock` (sem `--no-deps`) falha e `pip check` acusa dependência ausente.

### Problema 2 — PR nº 1 sem nenhum check real de GitHub Actions

- **Causa raiz:** Nem `homologate_kaggle_worker.yml` nem `homologate_kaggle_worker_runtime.yml` tinham gatilho `pull_request:`, ambos faziam `actions/checkout` com `ref: main` fixo, e `homologate_kaggle_worker_runtime.yml` não monitorava `kaggle_worker/requirements.lock` e sempre sobrescrevia o arquivo rodando `generate_lock.sh`.

### Problema 3 — `verify_lock.sh` não rejeitava avisos de pacotes não fixados nem testava resolução sem `--no-deps`

- **Causa raiz:** `verify_lock.sh` checava sintaxe de hashes e pins diretos, mas deixava passar o aviso `# WARNING: The following packages were not pinned`, não checava `setuptools` quando `modelscope` estava presente e rodava `pip install --dry-run` somente com `--no-deps`.

## 4. Correções implementadas (sem alterar `main`, sem merge, sem force push, sem hashes inventados)

| Arquivo | Ação | Tamanho (bytes) | SHA-256 | Resumo |
|---|---|---:|---|---|
| `kaggle_worker/scripts/generate_lock.sh` | Atualizado | `2314` | `0ea05e927289ba7b89b4ebf643ee05137582467d96bfc52397a13c910228cd8f` | Adicionado `--allow-unsafe` ao `pip-compile` para fixar `setuptools` com versão e hashes SHA-256 reais. |
| `kaggle_worker/scripts/verify_lock.sh` | Atualizado | `4134` | `2c19b5eabda9b434344b3d379adcf4e433d27cdd7a04037e2b611a3961f1390b` | Rejeita aviso `# WARNING: The following packages were not pinned`, exige `setuptools` quando `modelscope` estiver presente e executa **ambos** os dry-runs (`--no-deps` e resolução completa sem `--no-deps`) quando `RUN_PIP_DRY_RUN=1`. |
| `.github/workflows/homologate_kaggle_worker.yml` | Atualizado | `6717` | `554b0f698dee326d797f2637e024e89ac26ffb460ca86d43b0a096d3122a188c` | Adicionado gatilho `pull_request:` (`main`) e removido `ref: main` fixo do checkout para testar o commit real da PR. |
| `.github/workflows/homologate_kaggle_worker_runtime.yml` | Atualizado | `12544` | `a56d982e04a95e0c416820dacd98baebe85e7db62b3cccebda939408f4578bbf` | Adicionado gatilho `pull_request:` incluindo `kaggle_worker/requirements.lock`, input manual `regenerate_lock` (`false` por padrão), validação do lockfile commitado sem sobrescrevê-lo, **desinstalação de `setuptools`/`wheel` do venv de teste antes de instalar com `--require-hashes` (sem `--no-deps`)**, execução de `pip check` e importação real de `gui_agents`, `playwright.sync_api`, `pyvirtualdisplay`, `modelscope` e `setuptools`. |
| `kaggle_worker/tests/test_requirements_lock_audit.py` | Criado | `4438` | `ffb4c36db441f891b342f8600415545d4fe873910cc5d6e49b54d61c338bc0b9` | 6 testes automatizados garantindo `--allow-unsafe`, rejeição do aviso de pacotes não fixados, rejeição de `modelscope` sem `setuptools`, aceitação de lockfile autossuficiente, dual dry-run e cobertura `pull_request:` + `pip check`. |
| `docs/entregas/2026-12-29-kaggle-worker-pr1-lockfile-audit.md` | Criado | *(este arquivo)* | — | Relatório permanente da auditoria técnica da PR nº 1. |
| `docs/entregas/README.md` | Atualizado | `7419` | `9aeb86dad803517ba48004b6b06b32e026e304d2c91d33d768bdfc35ecc283cf` | Índice atualizado com a Revisão 10. |

## 5. Resultados reais de testes e regressões locais

| Verificação | Resultado | Detalhes |
|---|---|---|
| `verify_lock.sh` endurecido contra o `requirements.lock` real da PR nº 1 | **Bloqueio confirmado (`rc=1`)** | Rejeitou com `[erro] requirements.lock contém pacotes não fixados (aviso do pip-compile); regenere com generate_lock.sh (--allow-unsafe).` |
| `bash -n` (scripts + 17 blocos em 3 workflows) | **Aprovado** | `homologate_kaggle_worker.yml` (8), `homologate_kaggle_worker_runtime.yml` (7), `promote_requirements_lock.yml` (2) — todos `rc=0`. |
| `scripts/ci` (`test_*.py`) | **Aprovado** | `48 tests in 3.679s — OK`. |
| `kaggle_worker/tests` | **Aprovado** | `68 tests in 3.523s — OK (skipped=7)` (inclui os 6 novos testes de `test_requirements_lock_audit.py`). |
| `gateway_bridge/tests` | **Aprovado** | `27 tests in 28.104s — OK`. |
| `python3 -m kaggle_worker.homologation --worker-root kaggle_worker` | **`passed_with_pending`** | 8 verificações: `4 passed`, `4 passed_with_pending`, `0 failed`. |
| Varredura de segredos nos 5 arquivos de código/workflow tocados | **Aprovado** | `NO_SECRETS`. |

## 6. Limitações reais do ambiente e conclusão técnica

- **Limitações locais:** este ambiente não possui `pip3`/`ensurepip`, `packaging`, `Xvfb`/`xauth`/`Chromium`, `gui-agents==0.3.2`, `.git`, `gh` nem `GITHUB_TOKEN`/`GH_TOKEN`. Portanto:
  - A **instalação real** sem `--no-deps`, `pip check` e importações reais de runtime **não puderam ser executadas localmente** e foram configuradas para execução real em `ubuntu-22.04` no workflow `homologate_kaggle_worker_runtime.yml`.
  - A **PR nº 1 não foi alterada nem mesclada diretamente** a partir deste ambiente, e nenhum hash foi fabricado ou regenerado localmente.
- **Conclusão técnica:** **NÃO fazer merge da PR nº 1 no estado atual (`0630def2`)**, pois ela omite `setuptools` (dependência de runtime real de `modelscope==1.40.3`) e possui apenas `CodeRabbit: skipped` (zero checks de CI).
- **Sequência exata para encerrar após sincronização destas alterações:**
  1. Disparar **`Homologate Kaggle Worker Runtime (H2 Lock, H3 GUI, H4 Controlled S3)`** com `regenerate_lock = true` — gera o novo `requirements.lock` autossuficiente (com `setuptools==...` e hashes SHA-256 reais), desinstala `setuptools`/`wheel` pré-instalados no venv de teste, instala com `--require-hashes` (sem `--no-deps`), executa `pip check`, valida imports essenciais, H3 e H4.
  2. Disparar **`Promote Verified requirements.lock (Manual PR Only)`** com o `source_run_id` desse Run aprovado — abre a nova PR já coberta pelos checks automáticos de `pull_request:`.
  3. Confirmar checks verdes na nova PR, fechar a PR nº 1 (substituída) e então revisar/mesclar a nova PR.
- **Segurança Kaggle mantida:** `claudiorobertomelo/notebook47bff6217d` permanece com `enable_internet: false`, `enable_gpu: false`, modo `--no-run`, sem execução remota, sem provedores externos e sem gastos.
