# Entrega — Revisão 15: Preparação e Validação do Runtime Real do Cérebro

## 1. Identificação

- **Data:** 2026-12-30
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch de referência:** `main` (base pós-rev13/rev14; commit base conhecido `9cac585d8d8bdd3ea89efa450bfed135512e27a8`)
- **Escopo:** Preparar e validar o runtime real do cérebro central único (**OpenCode + Qwen3-1.7B via Ollama**), mantendo memória episódica em Markdown, sem criar segundo agente/orquestrador, sem instalar DBOS/PostgreSQL e sem declarar execução real inexistente.
- **Restrições preservadas:** Sem commit/push/GitHub auth, sem merge/aprovação/fechamento de PRs, sem execução remota ou habilitação de Internet/GPU no Kaggle, sem conexões de afiliados, sem publicação/gastos, sem instalação automática ou download de modelos na máquina do fundador.

## 2. Arquitetura final de comunicação

Fluxo real adotado (cérebro central único, zero respostas simuladas no runtime):

```text
Interface Web (`src/components/BrainSection.tsx`)
  └─ POST /api/brain/diagnose  (protegido por `requireAdmin`, payload por stdin)
     └─ Servidor Node/Express (`server.ts`, `ALLOWED_MODULE_COMMANDS['brain.cli']`, `shell: false`, `buildBrainChildEnv()`)
        └─ CLI Python (`brain/cli.py diagnose`)
           └─ `brain/opencode_bridge.py` (`run_brain_diagnostics` + `inspect_system_prerequisites` + `build_brain_status`)
              ├─ Ollama HTTP API (`GET /api/tags` — verifica acessibilidade e presença de `qwen3-1.7b-32k` / `qwen3:1.7b`)
              └─ OpenCode HTTP REST API (`GET /global/health`, `POST /session`, `POST /session/{id}/message` — somente com `--live-chat` / botão "Testar conversa real")
```

### Semântica honesta dos 7 estados exibidos na interface

1. **Serviços indisponíveis** (`configured_offline`): OpenCode e Ollama offline ou ausentes.
2. **OpenCode disponível** (`opencode_only_model_missing`): OpenCode saudável, mas o modelo Qwen esperado não existe no Ollama.
3. **Ollama disponível** (`ollama_only_opencode_offline`): Ollama acessível, mas OpenCode não respondeu ao healthcheck.
4. **Qwen confirmado (sem conversa ponta a ponta)** (`services_available_unverified`): ambos acessíveis separadamente e Qwen encontrado no Ollama, mas ainda sem teste de conversa real.
5. **Modelo não verificado** (`opencode_responded_model_unverified`): OpenCode respondeu, mas os metadados são insuficientes (`insufficient_metadata`) ou reportam provedor/modelo divergente (`different_model`).
6. **Conversa real concluída** (`conversation_verified_qwen`): único estado verde — OpenCode respondeu com metadados confirmando provedor `ollama` e modelo Qwen esperado.
7. **Falha de comunicação** (`communication_failed`): erro HTTP, sessão inválida, resposta vazia/whitespace ou OpenCode indisponível durante tentativa ponta a ponta.

## 3. Correção real encontrada na rev15

- **Defeito corrigido em `brain/opencode_bridge.py` (`_extract_opencode_reply`):** quando o OpenCode retornava `{"parts": [{"type": "text", "text": "   "}]}` (texto composto apenas de espaços em branco), a função retornava string vazia `""` em vez de lançar `OpenCodeBrainError("invalid_response")`, fazendo o diagnóstico classificar erroneamente uma resposta vazia como `opencode_responded_model_unverified`. Corrigido filtrando `p["text"].strip()` antes de aceitar a parte textual.
- **Compatibilidade Windows PowerShell 5.1 em `brain/scripts/check_brain_runtime.ps1`:** saída multi-linha do Python agora é unida com `-join "`n"` antes de `ConvertFrom-Json`, com checagem explícita de `$LASTEXITCODE`.
- **Correção prévia de stdin no script Linux (`brain/scripts/check_brain_runtime.sh`):** relatório JSON passado via variável `REPORT_JSON` ao invés de pipe + heredoc simultâneos.

## 4. Arquivos criados / modificados (SHA-256)

| Arquivo | Ação | SHA-256 |
|---|---|---|
| `brain/opencode_bridge.py` | Modificado | `f8536d265bd3fabcde6e6b56f21242745421e9de7aaf35751c9c74a324d3d3de` |
| `brain/cli.py` | Modificado | `9aa3e062dcb487c17c63f67834c0e22447db4bad7600b5f75f7be7110c2fad33` |
| `server.ts` | Modificado | `a7061087b8040bb4b0935b302b1a8bd0ea2d71d7e96f32a820de870f7f63324c` |
| `src/components/BrainSection.tsx` | Modificado | `ffa6d07893f9e7d95b458d7b6dd14b6e6e8badd7f2fdb82ea19ea11ae011f357` |
| `brain/tests/test_brain_and_memory.py` | Modificado | `845a6bb2c17922c44beadc3f9ed969b3ff9f4f7ea900cffe29fc6599f37a5443` |
| `brain/scripts/check_brain_runtime.sh` | Criado | `d404fbcb9028b0fd9de977caf944cee3ffc17e74d5899ad6deb13237f8363bc4` |
| `brain/scripts/check_brain_runtime.ps1` | Criado | `a839d13b1c9afedcffa90507de4c318872866cb882a9e8215d098b50f1a7dd7d` |
| `brain/README.md` | Criado | `bd459c2445c84ea7e35d2a9f604c6c13229cacc368af32d9b13c2e8b0284e0c1` |

Preservados intactos: `brain/memory.py`, `brain/scripts/setup_local_brain.sh`, `brain/ollama/Modelfile.qwen3-1.7b-32k`, `opencode.json`, `commerce/*`, `gateway_bridge/*`, `kaggle_worker/*`, `.github/workflows/homologate_kaggle_worker.yml` e todos os 14 relatórios anteriores em `docs/entregas/`.

## 5. Resultados reais de testes e verificações

### Suítes automatizadas (total: **163 testes, 0 falhas, 7 skipped**)

| Suíte / Verificação | Resultado real |
|---|---|
| `brain/tests` | `Ran 9 tests in 3.120s — OK` (inclui `test_rev15_diagnostics_matrix_all_scenarios` e `cli.main(["diagnose"])`) |
| `commerce/tests` | `Ran 5 tests in 0.019s — OK` |
| `scripts/ci` | `Ran 54 tests in 7.677s — OK` |
| `gateway_bridge/tests` | `Ran 27 tests in 24.557s — OK` |
| `kaggle_worker/tests` | `Ran 68 tests in 3.388s — OK (skipped=7)` |
| `kaggle_worker.homologation` | `total: 8`, `passed: 4` (`H5–H8`), `passed_with_pending: 4` (`H1–H4`), `failed: 0` |
| `bash -n kaggle_worker/scripts/*.sh brain/scripts/*.sh scripts/ci/promote_requirements_lock.sh` | `BASH_OK` |
| Varredura de segredos | Nenhum segredo real encontrado (apenas 5 strings fictícias de teste de redação `assertNotIn` em `brain/tests/test_brain_and_memory.py`) |
| `tsc --noEmit` / `vite build` | Aprovados após edições de `server.ts` e `BrainSection.tsx` |

### Verificações reais de runtime neste ambiente (sandbox isolado)

- `bash brain/scripts/check_brain_runtime.sh`: executou em modo somente leitura e retornou `CHECK_RC=10` com estado honesto `configured_offline`.
- `bash brain/scripts/check_brain_runtime.sh --live-chat`: executou em modo somente leitura e retornou `LIVE_RC=10` com resumo `OpenCode indisponivel; nao foi possivel enviar o teste ponta a ponta.`.
- Diagnóstico real do ambiente: `Linux 4.19.0-gvisor (x86_64)`, Python `3.11.2`, RAM `4096 MB` (abaixo dos `8192 MB` recomendados para `num_ctx=32768`), disco livre `515683 MB`, binários `ollama` e `opencode` ausentes, `opencode.json` e `Modelfile.qwen3-1.7b-32k` presentes.
- `pwsh` não está instalado neste sandbox Linux; `brain/scripts/check_brain_runtime.ps1` foi revisado estaticamente (sem execução real no Windows).

### Cobertura de CI (`.github/workflows/homologate_kaggle_worker.yml`)

O workflow existente já cobre integralmente os arquivos da rev15 (`brain/**`, `opencode.json`, `server.ts`, `src/components/BrainSection.tsx`), executa `bash -n kaggle_worker/scripts/*.sh brain/scripts/*.sh` e roda as suítes `reg_ci`, `reg_gateway`, `reg_worker`, `reg_brain` e `reg_commerce` sem Secrets e sem execução remota no Kaggle. Nenhuma alteração no workflow foi necessária.

## 6. O que foi validado localmente vs. o que depende da máquina do fundador

- **Validado neste sandbox (com stubs HTTP loopback):** matriz completa de diagnóstico (`configured_offline`, modelo ausente, OpenCode offline com Ollama ativo, ambos disponíveis sem conversa real, metadados insuficientes, modelo divergente, sessão inválida, resposta vazia/whitespace, HTTP 500 e conversa confirmada `ollama` + `qwen3-1.7b-32k`), bloqueio de HTTP remoto (`insecure_remote_scheme`), redação de segredos, CLI `diagnose`, segurança de rotas e UI.
- **Pendente na máquina do fundador (não executado aqui):** instalação/execução real de `ollama` e `opencode`, download de `qwen3:1.7b`, criação da variante `qwen3-1.7b-32k`, validação de latência/uso real de RAM e primeira conversa real ponta a ponta com confirmação de metadados do OpenCode real, além de execução de `brain/scripts/check_brain_runtime.ps1` no Windows.

## 7. Requisitos mínimos e comandos seguros (somente leitura)

- **Hardware:** `~4 GB` RAM (mínimo experimental com contexto 8K, `qwen3:1.7b` `Q4_K_M` ~1,4 GB em disco); **`>= 8 GB` RAM recomendado** para `num_ctx=32768`; `>= 4–6 GB` livres em disco; GPU opcional.
- **Linux / macOS (somente leitura, não instala nem baixa nada):**
  - `bash brain/scripts/check_brain_runtime.sh`
  - `bash brain/scripts/check_brain_runtime.sh --live-chat`
- **Windows PowerShell (somente leitura, não instala nem baixa nada):**
  - `powershell -ExecutionPolicy Bypass -File brain\scripts\check_brain_runtime.ps1`
  - `powershell -ExecutionPolicy Bypass -File brain\scripts\check_brain_runtime.ps1 -LiveChat`
- Guia manual completo em `brain/README.md`.

## 8. Riscos, pendências e próximo passo objetivo

- **Memória avançada e durabilidade:** memória episódica atual em Markdown (`brain/memory.py`) foi mantida. **MemSearch**, **Graphiti** (FalkorDB vs Neo4j ainda aguardando aprovação do fundador) e **DBOS/PostgreSQL** **não** foram instalados ou integrados.
- **Comercial / externo:** conectores de afiliados continuam sem credenciais e sem chamadas reais; gates `W05`/`W06`/`W07` permanecem fechados por padrão (`HTTP 403`).
- **Metadados reais do OpenCode:** dependendo da versão instalada de `opencode serve`, a resposta de `POST /session/{id}/message` pode não trazer `providerID`/`modelID`; nesse caso o sistema reportará honestamente `Modelo não verificado`.
- **Próximo passo objetivo:** sincronizar os 8 arquivos da rev15 + este relatório + índices na `main`, confirmar o CI verde e executar `check_brain_runtime.sh` (Linux) ou `check_brain_runtime.ps1` (Windows) na máquina do fundador com Ollama + OpenCode iniciados manualmente para validar a primeira conversa real ponta a ponta.
