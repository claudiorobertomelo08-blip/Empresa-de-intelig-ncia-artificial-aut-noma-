# REV22.1 — Correção Final do Assistente de Preparação do Cérebro

## 1. Identificação

- **Data:** 2026-12-31
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch:** `main`
- **Baseline obrigatória (REV22):** `2a679b39232ffda1928805b076d2cba63262f3de`
- **CI oficial de referência:** Run `52954224153` (`SUCCESS`, 203 testes aprovados, 0 falhas, 7 skips esperados)
- **Estado do cérebro / H3:** **NÃO declarado operacional e H3 NÃO aprovada / NÃO executada**

## 2. Problemas encontrados na auditoria da REV22

1. **Divergência entre perfil de RAM (3,5–8 GB) e modelo global em `opencode.json`:**
   - O assistente orientava máquinas abaixo de 8 GB de RAM a baixar apenas `qwen3:1.7b`.
   - Porém `opencode.json` continua selecionando globalmente `"model": "ollama/qwen3-1.7b-32k"`.
   - Listar `qwen3:1.7b` no provider não garante que o OpenCode selecione o modelo base, e o `limit.context` declarado no provider (`32768`) não comprova o `num_ctx` real usado pelo Ollama.
   - Em `brain/opencode_bridge.py`, `qwen_model` podia ser marcado como `PRONTO` mesmo com apenas `qwen3:1.7b` instalado.
   - O aviso de `inspect_system_prerequisites()` também dizia que o contexto 8K poderia operar com ~3,4 GB sem alertar que o perfil experimental estava `NÃO PRONTO`.
2. **Incompatibilidade com Windows PowerShell 5.1:**
   - Em `brain/scripts/prepare_local_brain.py`, o comando de preparação para 32K usava o operador `&&` (`ollama pull qwen3:1.7b && ollama create qwen3-1.7b-32k ...`), que causa erro de sintaxe no Windows PowerShell 5.1.
3. **Orientação imprecisa de inicialização do Ollama no Windows:**
   - A orientação anterior não verificava primeiro se o Ollama já estava respondendo em `http://127.0.0.1:11434` e tratava Windows e Linux como idênticos, recomendando `ollama serve` diretamente.

## 3. Correções realizadas

### Frente 1 — Modelos, perfis de RAM e contexto real
- `opencode.json` e suas permissões **não foram alterados**.
- `classify_hardware_profile()` passou a expor explicitamente `profile_status`, `official_opencode_model_match`, `experimental_profile_ready` e `declared_context_proves_ollama_runtime: False` em todos os perfis.
- O perfil **`experimental_8k_only` (3500–8191 MB RAM)** agora é declarado honestamente como **`NÃO PRONTO`**, orienta o fundador a **não prosseguir** nesse perfil usando o `opencode.json` oficial e explica que instalar apenas `qwen3:1.7b` não altera a seleção global nem comprova o `num_ctx` real.
- O perfil **`recommended_32k_ready` (>= 8192 MB RAM)** passou a ser **`RECOMENDADO PARA PREPARAÇÃO (NÃO COMPROVADO)`**, deixando explícito que `limit.context=32768` declarado no provider não comprova `num_ctx=32768` real no Ollama nem conexão validada.
- `OllamaClient.check_availability()` e `build_component_readiness()` agora detectam explicitamente quando apenas `qwen3:1.7b` está instalado enquanto `opencode.json` seleciona `ollama/qwen3-1.7b-32k`, classificando `qwen_model` como **`CONFIGURAÇÃO INVÁLIDA`** (nunca `PRONTO`).
- `run_brain_diagnostics()` e `inspect_system_prerequisites()` foram alinhados para nunca recomendar criar `qwen3-1.7b-32k` abaixo de 8192 MB de RAM nem sugerir que 8K está pronto com o `opencode.json` oficial.
- Em `prepare_local_brain.py`, foi adicionada a seção `proposed_experimental_8k_profile` **apenas como metadado em memória** (`status: "NÃO PRONTO"`, `applied: False`, `written_to_disk: False`, `validated_with_opencode_binary: False`, `founder_authorization_required: True`), sem criar arquivo alternativo não validado.
- `ready_for_future_h3_authorization` agora exige `safe_for_32k == True`, modelo oficial alinhado e ausência de `base_only_mismatch`.

### Frente 2 — Compatibilidade Windows PowerShell 5.1 e PowerShell 7
- Removido **todo** uso do operador `&&` nas orientações geradas por `prepare_local_brain.py` e na seção Windows de `brain/README.md`.
- Substituído por comandos separados com verificação explícita de código de saída (`if ($LASTEXITCODE -ne 0) { throw ... }`) no Windows e checagem de `$?` no Linux/macOS.
- Adicionado o bloco `shell_compatibility` no plano JSON (`powershell_5_1_compatible: true`, `powershell_7_compatible: true`, `uses_chain_operator_and_and: false`).
- `brain/scripts/check_brain_runtime.ps1` confirmado sem `&&`, `||`, `??` ou operador ternário.

### Frente 3 — Inicialização do Ollama no Windows
- O assistente verifica primeiro se o Ollama já responde em `http://127.0.0.1:11434`.
- Se já estiver ativo (`ollama_runtime_status: "already_active"`), **não** emite passo de inicialização e informa explicitamente para **não iniciar outro servidor `ollama serve`**.
- Se estiver instalado e parado no Windows, orienta primeiro conferir o aplicativo `Ollama` na bandeja do sistema ou abri-lo pelo Menu Iniciar; `ollama serve` em PowerShell separado só é recomendado se a porta `11434` continuar sem responder.
- Nenhum serviço é iniciado automaticamente, nenhum processo é criado e a inicialização do Windows não é modificada (`processes_started: false`, `windows_startup_modified: false`).

## 4. Arquivos alterados e arquivos protegidos (SHA-256)

### Modificados na REV22.1
| Arquivo | SHA-256 |
|---|---|
| `brain/opencode_bridge.py` | `f5ee8f65b7266ba80751a085dec26909b369d31695bc2ba7858f84fc2f899646` |
| `brain/scripts/prepare_local_brain.py` | `4856aade4b2274896f053c0ae6d362b3f01b394c6d5716914b7cd9d3644482c1` |
| `brain/README.md` | `a6930b4ebe9890f15df3b7e3732dfc8ed05fac7fc2305ff267cde2c981443b68` |
| `brain/tests/test_brain_and_memory.py` | `16e4f0b42e4b4ec75a7c56c0970639f923449c5103f869318544ae481d25f067` |

### Documentação criada/atualizada
- `docs/entregas/2026-12-31-rev22-1-correcao-assistente-preparacao.md` (criado)
- `docs/entregas/README.md` (linha 45 adicionada; linhas 1–44 preservadas)

### Arquivos protegidos preservados intactos (SHA-256 verificado)
| Arquivo | SHA-256 | Status |
|---|---|---|
| `opencode.json` | `ae8ed5ca471d20849d019e69e70ad3fa2908304e18ce0943b0e4ff7bd3d085b9` | Intacto |
| `kaggle_worker/config/kaggle_sync_manifest.json` | `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043` | Intacto |
| `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` | `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1` | Intacto |

## 5. Testes executados e resultados

### Suíte Python (regressão completa)
- `brain/tests`: **29 OK** (inclui 4 novos testes em `TestRev221AssistantFixes`: faixas de RAM e `num_ctx` não comprovado; `qwen3:1.7b` instalado com `opencode.json` em 32K; PowerShell 5.1/7 sem `&&` e estados Ollama ativo/parado; flags de segurança e integridade de `opencode.json`)
- `health_monitor/tests`: **13 OK**
- `commerce/tests`: **5 OK**
- `gateway_bridge/tests`: **27 OK**
- `kaggle_worker/tests`: **79 OK** (`skipped=7` esperados)
- `scripts/ci`: **54 OK**
- **Total Python:** **207 aprovados, 0 falhas (`7 skipped` esperados)**

### Verificações adicionais
- `kaggle_worker.homologation`: `overall_status=passed_with_pending` (`total=8`, `passed=4`, `passed_with_pending=4`, `failed=0`).
- `python3 brain/scripts/prepare_homologation_h1_h6.py`: `ok=True`, `plan=rev22-h1-h6-assisted-homologation`, `live_chat=False`, `kaggle_remote=False`, `net=False`, `gaps=5`.
- `python3 brain/scripts/prepare_local_brain.py`: exit `10`, classificou sandbox (`4096 MB` RAM) como `experimental_8k_only` / **`NÃO PRONTO`**, sem sugerir `-LiveChat` nem `&&`, `opencode_json_modified=False`, `processes_started=False`, `windows_startup_modified=False`.
- `bash brain/scripts/check_brain_runtime.sh`: exit `10`, avisos e estados consistentes com `NÃO PRONTO` para o perfil 8K experimental.
- `python3 -m py_compile` (`PY_COMPILE_OK`), `bash -n` (`BASH_OK`).
- Varredura de segredos em `brain/`: apenas fixtures sintéticas de teste (`sk-demoFake...`, `sk-123456...`, `sk-secret...`, `sk-memSecret...`, `sk-evidSecret...`); zero segredos reais.

### Restrições confirmadas
- Nenhum `--live-chat` / `-LiveChat` executado.
- Nenhuma sessão real OpenCode criada e nenhuma mensagem enviada ao Qwen.
- Nenhuma execução remota no Kaggle (`enable_internet: false`, `enable_gpu: false`, `--no-run`).
- Nenhum commit, push, PR ou merge executado.
- Nenhuma integração de MemSearch, Graphiti ou DBOS realizada.

## 6. Compatibilidade Windows

| Item | Windows PowerShell 5.1 | PowerShell 7 | Linux/macOS |
|---|---|---|---|
| Comandos sem `&&` | Sim | Sim | Sim |
| Checagem de erro (`$LASTEXITCODE` / `$?`) | Sim | Sim | Sim |
| Verificação prévia de Ollama ativo | Sim | Sim | Sim |
| Diferencia app bandeja/Menu Iniciar vs `ollama serve` | Sim | Sim | N/A |
| `check_brain_runtime.ps1` / `.sh` | Sim (estático; execução real pendente no Windows do fundador) | Sim (estático) | Validado (`exit 10`) |

## 7. Estado final de cada perfil de hardware

| Perfil | Faixa de RAM | Status oficial | Seguro prosseguir com `opencode.json`? |
|---|---|---|---|
| `insufficient_for_local_llm` | `< 3500 MB` | **`NÃO PRONTO`** | Não |
| `experimental_8k_only` | `3500 MB a 8191 MB` | **`NÃO PRONTO`** | Não |
| `recommended_32k_ready` | `>= 8192 MB` (e `>= 4096 MB` disco livre) | **`RECOMENDADO PARA PREPARAÇÃO (NÃO COMPROVADO)`** | Sim (somente preparação; H3 e `num_ctx` real exigem validação autorizada) |
| `insufficient_disk` | Disco `< 4096 MB` | **`NÃO PRONTO`** | Não |
| `unknown` | RAM não detectada | **`NÃO PRONTO`** | Não |

## 8. Limitações não resolvidas

- Este sandbox é Linux (`4.19.0-gvisor`) com `4096 MB` de RAM, sem `ollama`, sem `opencode` e sem PowerShell (`pwsh`/`powershell`); a execução real dos comandos PowerShell 5.1/7 e do app Ollama no Windows só pode ser comprovada na máquina real do fundador.
- Não existe perfil experimental 8K separado validado com o binário real do OpenCode; ele permanece **`NÃO PRONTO`** e não gravado em disco até autorização e validação.
- O `num_ctx` real carregado pelo Ollama e a resposta ponta a ponta `OpenCode -> Ollama -> Qwen` permanecem não comprovados até a futura H3 autorizada.
- As 5 lacunas de permissão efetiva do `opencode.json` (incluindo `edit: ask`, `webfetch: ask` e 8 categorias omitidas) continuam aguardando decisão do fundador sobre a proposta separada de menor privilégio (11× `"deny"`).

## 9. Próximo passo recomendado

1. Sincronizar manualmente a REV22.1 na branch `main` do GitHub (com revisão do ChatGPT e CI oficial).
2. No computador real do fundador, executar apenas o assistente de leitura:
   - Windows: `python brain\scripts\prepare_local_brain.py --interactive`
   - Linux: `python3 brain/scripts/prepare_local_brain.py --interactive`
3. Confirmar se a máquina tem **>= 8192 MB de RAM**. Se tiver menos, **não prosseguir** com o `opencode.json` oficial.
4. Decidir sobre a proposta separada de menor privilégio (11× `"deny"`) antes de autorizar o próximo marco: **REV23 — Execução Autorizada e Auditoria da Primeira Conversa Real (H3)**.
