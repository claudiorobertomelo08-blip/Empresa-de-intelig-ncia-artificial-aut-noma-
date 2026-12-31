# REV22.2 — Correção de Invariante de Segurança do Perfil Experimental

## 1. Identificação

- **Data:** 2026-12-31
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch:** `main`
- **Baseline:** `6400431c489ac94d0ec37483073c1c4f659cdd19`
- **Estado do cérebro / H3:** **NÃO declarado operacional e H3 NÃO aprovada / NÃO executada**

## 2. Problema identificado na auditoria

Em `brain/opencode_bridge.py`, a função `classify_hardware_profile()` retornava uma contradição semântica para computadores entre `3500 MB` e `8191 MB` de RAM (`experimental_8k_only`):

- `profile_status = "NÃO PRONTO"`
- `experimental_profile_ready = False`
- `safe_for_8k_experimental = True` *(contradição: podia induzir consumidores futuros a tratar o perfil não comprovado como seguro/autorizado)*

Além disso:
- No ramo `recommended_32k_ready` (`>= 8192 MB`), `safe_for_8k_experimental` também estava `True`, mesmo com o perfil experimental 8K não comprovado.
- Em `run_brain_diagnostics()`, `next_steps` ainda emitia orientações para iniciar Ollama/OpenCode (e em certos cenários `--live-chat`) mesmo quando `safe_for_32k` era `False`.

## 3. Auditoria de consumidores no repositório

Varredura completa em todo o repositório (excluindo `node_modules/`, `dist/`, `.git/` e `__pycache__/`):

- `brain/opencode_bridge.py`: único produtor (`classify_hardware_profile()`); `inspect_system_prerequisites()` apenas propaga o dicionário; `run_brain_diagnostics()` passou a bloquear recomendações de instalação/criação/inicialização/live-chat sempre que `safe_for_32k` for `False`.
- `brain/scripts/prepare_local_brain.py`: não consome `safe_for_8k_experimental`; já verifica `profile_id == "experimental_8k_only"` e `bool(hw.get("safe_for_32k"))`, emitindo zero etapas de instalação, criação de modelo ou execução abaixo de `8192 MB`.
- `brain/tests/test_brain_and_memory.py`: atualizado o assert antigo em `test_hardware_profiles_do_not_assume_8gb_ram` e adicionada suíte explícita de fronteiras (`3500`, `4096`, `8191` e `8192 MB`).

## 4. Correções realizadas

1. **`classify_hardware_profile()` (`brain/opencode_bridge.py`):**
   - Para `3500 MB` a `8191 MB` (`experimental_8k_only`):
     - `safe_for_8k_experimental = False`
     - `experimental_profile_ready = False`
     - `safe_for_32k = False`
     - `official_opencode_model_match = False`
     - `profile_status = "NÃO PRONTO"`
   - Para `>= 8192 MB` (`recommended_32k_ready`):
     - `safe_for_8k_experimental = False` *(perfil experimental 8K não comprovado nunca é marcado seguro/autorizado)*
     - `experimental_profile_ready = False`
     - `safe_for_32k = True`
     - `official_opencode_model_match = True`
     - `profile_status = "RECOMENDADO PARA PREPARAÇÃO (NÃO COMPROVADO)"`
     - `declared_context_proves_ollama_runtime = False`
2. **`run_brain_diagnostics()` (`brain/opencode_bridge.py`):**
   - Quando `not hw_profile.get("safe_for_32k")`, `next_steps` emite apenas a orientação de bloqueio (`NAO prossiga...`) sem recomendar `ollama pull`, `ollama create`, `ollama serve`, `opencode serve` ou `--live-chat`.
   - A sugestão futura de `--live-chat` agora exige `safe_for_32k == True`, serviços saudáveis e modelo compatível com `opencode.json`.

## 5. Arquivos alterados e arquivos protegidos (SHA-256)

### Modificados na REV22.2
| Arquivo | SHA-256 |
|---|---|
| `brain/opencode_bridge.py` | `abe7409efeaff5d5a412cb96ba90e1901f3f690ef2af9c8e9c568d3eba0b3a48` |
| `brain/tests/test_brain_and_memory.py` | `cada1ae006e78a7b2b2c0f38fba4aef658b06ea947aea67bea25fae2e1787f1e` |

### Documentação criada/atualizada
- `docs/entregas/2026-12-31-rev22-2-invariante-seguranca-perfil-experimental.md` (criado)
- `docs/entregas/README.md` (linha 46 adicionada; linhas 1–45 preservadas)

### Arquivos protegidos preservados intactos (SHA-256 verificado)
| Arquivo | SHA-256 | Status |
|---|---|---|
| `opencode.json` | `ae8ed5ca471d20849d019e69e70ad3fa2908304e18ce0943b0e4ff7bd3d085b9` | Intacto |
| `kaggle_worker/config/kaggle_sync_manifest.json` | `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043` | Intacto |
| `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` | `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1` | Intacto |

## 6. Testes e evidências

### Suíte Python (regressão completa)
- `brain/tests`: **30 OK** (inclui `test_rev222_experimental_safety_invariant_boundaries` testando **`3500 MB`**, **`4096 MB`**, **`8191 MB`** e **`8192 MB`** em `classify_hardware_profile()`, `prepare_local_brain._official_remediation_steps()` e `run_brain_diagnostics()`)
- `health_monitor/tests`: **13 OK**
- `commerce/tests`: **5 OK**
- `gateway_bridge/tests`: **27 OK**
- `kaggle_worker/tests`: **79 OK** (`skipped=7` esperados)
- `scripts/ci`: **54 OK**
- **Total Python:** **208 aprovados, 0 falhas (`7 skipped` esperados)**

### Evidências de execução
- `prepare_local_brain.py --json`: `ram=4096`, `profile=experimental_8k_only`, `status=NÃO PRONTO`, `safe32k=False`, `safe8k=False`, `exp_ready=False`, `h3_ready=False`, `steps=1` (`Perfil experimental 8K (NAO PRONTO)`).
- `check_brain_runtime.sh`: `Proximos passos` exibe apenas o aviso de bloqueio (zero instruções de instalação, criação de modelo, inicialização de serviço ou `--live-chat`).
- `prepare_homologation_h1_h6.py`: `ok=True`, `live_chat=False`, `kaggle_remote=False`, `net=False`, `gaps=5`.
- `kaggle_worker.homologation`: `overall_status=passed_with_pending` (`total=8`, `passed=4`, `passed_with_pending=4`, `failed=0`).
- `python3 -m py_compile` (`PY_COMPILE_OK`), `bash -n` (`BASH_OK`), `compile_applet` e `lint_applet` aprovados.
- Varredura de segredos em `brain/`: apenas fixtures sintéticas de teste; zero segredos reais.

## 7. Limitações e restrições confirmadas

- Sandbox Linux (`4.19.0-gvisor`) com `4096 MB` de RAM, sem `ollama`, sem `opencode` e sem PowerShell.
- Nenhum `opencode.json`, permissão, manifesto ou notebook Kaggle foi alterado.
- Nenhum `--live-chat`, sessão real OpenCode, mensagem ao Qwen, execução remota Kaggle, instalação de programa, inicialização de serviço, publicação, custo, commit ou push foi realizado.

## 8. Próximo passo recomendado

1. Sincronizar manualmente a REV22.2 na `main` do GitHub (revisão do ChatGPT + CI oficial).
2. Executar o assistente somente leitura no computador real do fundador (`python brain\scripts\prepare_local_brain.py --interactive` no Windows / `python3 brain/scripts/prepare_local_brain.py --interactive` no Linux) e prosseguir para a **REV23 (H3 autorizada)** somente em máquina com `>= 8192 MB` de RAM e após decisão sobre a proposta separada de menor privilégio (11× `"deny"`).
