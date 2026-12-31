# Revisão 22 — Preparação Assistida do Ambiente Real e Homologação H3

## 1. Resumo executivo

- **Data:** 2026-12-31
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch oficial:** `main`
- **Baseline de referência (REV21):** `5985c99ff850e2d2d87a76590915879ba6d05371`
- **Objetivo:** Avançar da base técnica preparada para uma experiência simples, segura e reproduzível de preparação local do ambiente do fundador (**Windows e Linux**), com assistente multiplataforma somente leitura, perfis honestos de capacidade de RAM (sem presumir 8 GB), medição de latência, gravação opcional de evidências sanitizadas para a futura **H3** e proposta separada de perfil OpenCode de menor privilégio.
- **Declaração honesta:** **O cérebro NÃO é declarado operacional ponta a ponta** e **H3 NÃO foi executada nem aprovada**. Nenhum `--live-chat`, `-LiveChat`, sessão persistente real ou envio de mensagem ao Qwen ocorreu nesta missão.
- **Resultado dos testes locais:** **203 testes Python aprovados, 0 falhas (`7 skipped` esperados)**, `kaggle_worker.homologation` `passed_with_pending` (`4` aprovados / `4` com pendência esperada / `0` falhas), H1–H6 offline `ok=True`, `prepare_local_brain.py` e `check_brain_runtime.sh` validados, `compile_applet`, `lint_applet`, `BASH_OK`, `PY_COMPILE_OK` e varredura de segredos aprovados.

---

## 2. Auditoria da REV21

### Arquivos auditados
- `docs/entregas/2026-12-31-rev21-preparacao-runtime-real-h3.md`
- `brain/__init__.py`, `brain/README.md`, `brain/opencode_bridge.py`, `brain/cli.py`, `brain/memory.py`, `brain/ollama/Modelfile.qwen3-1.7b-32k`
- `brain/scripts/check_brain_runtime.sh`, `brain/scripts/check_brain_runtime.ps1`, `brain/scripts/setup_local_brain.sh`, `brain/scripts/prepare_homologation_h1_h6.py`
- `opencode.json`, `brain/tests/test_brain_and_memory.py`, `brain/tests/test_homologation_h1_h6.py`

### Estado do repositório no sandbox
- Não existe diretório `.git` neste container; a verificação da linha de base foi feita por leitura direta dos arquivos e conferência de SHA-256 dos artefatos protegidos (todos idênticos à REV21).

### Lacunas reais identificadas na REV21 (e corrigidas na REV22)
1. **Detecção de RAM retornava `None` no Windows:** `_detect_total_ram_mb()` lia apenas `/proc/meminfo` e `os.sysconf("SC_PHYS_PAGES")`, ausentes no Windows. **Corrigido** com fallback stdlib via `ctypes.windll.kernel32.GlobalMemoryStatusEx` (zero subprocesso).
2. **Sem classificação honesta de capacidade para computadores com < 8 GB RAM:** faltava diferenciar claramente RAM insuficiente (`< 3500 MB`), disco insuficiente (`< 4096 MB`), perfil experimental `8K` (`3500–8191 MB`, evitando travar a máquina com `32K`) e perfil recomendado `32K` (`>= 8192 MB`). **Corrigido** com `classify_hardware_profile()`.
3. **Ausência de assistente guiado multiplataforma (especialmente Windows):** Linux tinha `setup_local_brain.sh`, mas Windows não possuía um assistente interativo somente leitura que explicasse exatamente o que instalar/iniciar com base nas pendências reais. **Corrigido** com `brain/scripts/prepare_local_brain.py`.
4. **Sem registro de latência nem pacote sanitizado de evidências para a futura H3:** `send_message()` e `run_brain_diagnostics()` não mediam `latency_ms` nem ofereciam gravação opcional de evidência JSON sanitizada (`0600`). **Corrigido** com `latency_ms`, `build_sanitized_h3_evidence()`, `save_sanitized_h3_evidence()` e flags opcionais `--save-evidence` / `-SaveEvidence`.
5. **Ausência de proposta estruturada separada de menor privilégio para as 11 categorias do OpenCode:** adicionada `PROPOSED_LEAST_PRIVILEGE_PERMISSIONS` em `prepare_homologation_h1_h6.py` (`applied_to_opencode_json: false`, `opencode.json` intocado).

---

## 3. Arquitetura preparada

- **OpenCode** (`opencode.json` preservado): interface e único orquestrador central do cérebro.
- **Ollama**: runtime local gratuito em `http://127.0.0.1:11434` (somente loopback).
- **Qwen3-1.7B**: modelo local inicial (`qwen3:1.7b` base ~8K experimental ou `qwen3-1.7b-32k` com `Modelfile.qwen3-1.7b-32k` quando RAM `>= 8 GB`).
- **Gateway (`gateway_bridge/`)**: contrato HTTPS separado e desacoplado do chat automático do cérebro.
- **Memória Markdown (`brain/memory.py`)**: mantida **desacoplada do chat** (manual, com opção `EDA_MEMORY_DISABLED=1`).
- **Assistente guiado (`brain/scripts/prepare_local_brain.py`)**: somente leitura, multiplataforma (Windows/Linux/macOS), nunca executa `--live-chat` e nunca altera `opencode.json`.
- **Provedores pagos / infraestrutura / túneis:** zero dependência obrigatória, zero VPS, zero custos, zero túneis públicos.

---

## 4. Requisitos honestos de hardware (sem presumir 8 GB RAM)

| Perfil (`profile_id`) | RAM / Disco livre | Orientação segura | Modelo indicado |
|---|---|---|---|
| `insufficient_for_local_llm` | RAM `< 3500 MB` | **NÃO executar localmente** (risco de travamento/swap). Usar outra máquina `>= 8 GB` ou avaliar alternativa externa futura autorizada. | Nenhum |
| `insufficient_disk` | Disco livre `< 4096 MB` | Liberar espaço em disco antes de baixar o modelo (~1,4 GB + cache). | Nenhum |
| `experimental_8k_only` | RAM `3500–8191 MB` e disco `>= 4096 MB` | **Evitar variante 32K** (`~5,3–5,5 GB`). Fechar programas pesados e testar apenas a base experimental `8K` (ciente de que schemas do OpenCode podem exigir `>= 8 GB`). | `qwen3:1.7b` (experimental) |
| `recommended_32k_ready` | RAM `>= 8192 MB` e disco `>= 4096 MB` | Atende os requisitos recomendados para a janela completa `num_ctx=32768`. | `qwen3-1.7b-32k` |
| `unknown` | Leitura indisponível | Conferir RAM nas configurações do sistema antes de baixar o modelo. | Conferir antes |

*(No sandbox Gemini, o assistente detectou corretamente `4096 MB` de RAM e classificou como `experimental_8k_only`, recomendando **não** criar a variante 32K neste ambiente.)*

---

## 5. Instalação oficial e gratuita (OpenCode, Ollama e Qwen)

- **Python 3.11+:** gratuito em `https://www.python.org/downloads/` (Windows: marcar *Add Python to PATH*; Linux: `sudo apt install python3`).
- **Ollama (local, gratuito):** `https://ollama.com/download` (`https://ollama.com/download/windows` no Windows).
- **OpenCode CLI (oficial, gratuito):** instruções oficiais em `https://opencode.ai/docs`.
- **Qwen3-1.7B (local, gratuito via Ollama):**
  - Baixar base: `ollama pull qwen3:1.7b`
  - Criar variante 32K **apenas se RAM `>= 8 GB`**:
    - Windows: `ollama create qwen3-1.7b-32k -f brain\ollama\Modelfile.qwen3-1.7b-32k`
    - Linux: `ollama create qwen3-1.7b-32k -f brain/ollama/Modelfile.qwen3-1.7b-32k`
- **Configuração do provedor:** já preparada em `opencode.json` (`ollama/qwen3-1.7b-32k`, `http://127.0.0.1:11434/v1`). O fundador **não** precisa editar arquivos manualmente.

---

## 6. Procedimento simples para Windows (PowerShell)

1. **Rodar o assistente guiado (somente leitura, não altera nada):**
   - Abra a pasta do projeto no Explorador, clique na barra de endereço, digite `powershell` e aperte **Enter**.
   - Execute:
     ```powershell
     python brain\scripts\prepare_local_brain.py --interactive
     ```
   - O assistente mostra o sistema, RAM, perfil seguro e o passo exato para cada pendência (`PRONTO`, `AUSENTE`, `INDISPONÍVEL`, `CONFIGURAÇÃO INVÁLIDA` ou `NÃO COMPROVADO`). Após instalar algo, aperte **Enter** para verificar de novo; para sair, digite `s`.
2. **Iniciar o Ollama (Janela 1 do PowerShell):**
   ```powershell
   ollama serve
   ```
3. **Preparar o Qwen (Janela 2 do PowerShell, conforme o perfil de RAM mostrado no Passo 1):**
   ```powershell
   ollama pull qwen3:1.7b
   ```
   *(Somente se o assistente confirmar `recommended_32k_ready` / `>= 8 GB RAM`:)*
   ```powershell
   ollama create qwen3-1.7b-32k -f brain\ollama\Modelfile.qwen3-1.7b-32k
   ```
4. **Iniciar o OpenCode apenas localmente (Janela 3 do PowerShell):**
   ```powershell
   opencode serve --hostname 127.0.0.1 --port 4096
   ```
5. **Confirmar tudo sem enviar conversa ainda (Janela 2):**
   ```powershell
   powershell -ExecutionPolicy Bypass -File brain\scripts\check_brain_runtime.ps1 -SaveEvidence
   ```
   - **Sinal esperado:** `Estado geral : services_available_unverified`, `Ollama acessivel : True`, `Qwen no Ollama : True`, `OpenCode saudavel : True` e caminho do arquivo salvo em `.runtime\h3_evidence\`.
6. **Como encerrar com segurança:** aperte `Ctrl+C` na Janela 3 (`opencode serve`) e na Janela 1 (`ollama serve`).
7. **O que enviar para auditoria (sem senhas):** o texto exibido entre `=== DIAGNOSTICO DO CEREBRO ===` e `Proximos passos` (ou o arquivo JSON sanitizado em `.runtime\h3_evidence\`).

---

## 7. Procedimento simples para Linux / macOS

1. **Rodar o assistente guiado (somente leitura):**
   ```bash
   python3 brain/scripts/prepare_local_brain.py --interactive
   ```
   *(Aperte **Enter** para reavaliar após cada instalação ou `s` para sair.)*
2. **Iniciar o Ollama (Terminal 1):**
   ```bash
   ollama serve
   ```
3. **Preparar o Qwen (Terminal 2, conforme o perfil de RAM):**
   ```bash
   ollama pull qwen3:1.7b
   ```
   *(Somente se RAM `>= 8 GB`:)*
   ```bash
   ollama create qwen3-1.7b-32k -f brain/ollama/Modelfile.qwen3-1.7b-32k
   ```
4. **Iniciar o OpenCode apenas localmente (Terminal 3):**
   ```bash
   opencode serve --hostname 127.0.0.1 --port 4096
   ```
5. **Confirmar tudo sem enviar conversa ainda (Terminal 2):**
   ```bash
   bash brain/scripts/check_brain_runtime.sh --save-evidence
   ```
6. **Como encerrar com segurança:** aperte `Ctrl+C` no Terminal 3 (`opencode serve`) e no Terminal 1 (`ollama serve`).
7. **O que enviar para auditoria (sem senhas):** o bloco `=== DIAGNOSTICO DO CEREBRO ===` até `Proximos passos` (ou o arquivo sanitizado em `.runtime/h3_evidence/`).

---

## 8. Diagnóstico, verificações e evidências sanitizadas

- **5 estados oficiais** (usados em `prepare_local_brain.py`, `check_brain_runtime.sh`, `check_brain_runtime.ps1` e `brain.cli diagnose`):
  - `PRONTO`, `AUSENTE`, `INDISPONÍVEL`, `CONFIGURAÇÃO INVÁLIDA`, `NÃO COMPROVADO`.
- **Nunca marca serviço como pronto só por existir o binário:** `ollama` e `opencode` instalados mas parados aparecem como `INDISPONÍVEL`; `OpenCode → Ollama` só vira `PRONTO` após conversa real verificando `ollama` + Qwen esperado sem ferramentas acionadas.
- **Evidências sanitizadas (`--save-evidence` / `-SaveEvidence`):** grava apenas em `.runtime/h3_evidence/` (permissão `0600`), registra `latency_ms`, provedor, modelo, ferramentas detectadas, erro e status por componente, aplicando `redact_text()` e marcando `secrets_included: false`.

---

## 9. Segurança, permissões e proposta de menor privilégio (`opencode.json` intocado)

- Estado atual preservado em `opencode.json`: `bash: "deny"`, `edit: "ask"`, `webfetch: "ask"` e 8 categorias omitidas (`read`, `write`, `glob`, `grep`, `mcp`, `external_directory`, `task`, `todowrite`).
- A bridge `brain/opencode_bridge.py` aplica `_MODE_PREFIXES` apenas no texto da mensagem e não envia `permission`/`tools` no payload HTTP; `opencode` não está instalado neste sandbox.
- **Proposta separada para decisão do fundador (NÃO aplicada ao `opencode.json`):**

```json
{
  "permission": {
    "bash": "deny",
    "edit": "deny",
    "webfetch": "deny",
    "read": "deny",
    "write": "deny",
    "glob": "deny",
    "grep": "deny",
    "mcp": "deny",
    "external_directory": "deny",
    "task": "deny",
    "todowrite": "deny"
  }
}
```

- **Por que esta proposta?** No perfil inicial headless da H3, `deny` em todas as 11 categorias garante menor privilégio, evita travas de prompt interativo (`ask`) em `opencode serve`, bloqueia acesso externo e impede spawn de subagentes ou alteração de arquivos sem autorização expressa.
- **Exigência de aprovação:** alterar `opencode.json` depende de decisão explícita do fundador. Zero permissões foram ampliadas, zero `allow` foi adicionado e zero execução arbitrária existe.

---

## 10. Memória e Gateway (mantidos desacoplados)

- **Memória Markdown (`brain/memory.py`):** permanece **separada do chat** (`brain_chat_auto_memory_integrated: false`, `cross_session_live_verified: false`), com opção de desligar gravações manuais via `EDA_MEMORY_DISABLED=1`.
- **Sequência recomendada sem dependências prematuras:**
  1. Concluir preparação local e **H3** (OpenCode + Ollama + Qwen sem memória automática).
  2. Definir política de escopo, orçamento de contexto, retenção e tratamento como dado não confiável para a memória Markdown.
  3. Integrar **MemSearch** sobre os mesmos arquivos Markdown (mantendo `EDA_MEMORY_DISABLED=1` como kill-switch).
  4. Escolher **FalkorDB vs Neo4j** para **Graphiti** (memória factual/temporal).
  5. Evoluir o Gateway de `SQLiteTaskStore` para **DBOS Transact + PostgreSQL** apenas quando houver infraestrutura dedicada.
  6. Somente após H3 e aprovação de segurança, conectar propostas revisadas do OpenCode ao Gateway (`gateway_bridge/`).

---

## 11. Critérios para iniciar a futura H3 (NÃO executada na REV22)

A execução futura de H3 **somente** deve ocorrer após:
1. Ambiente local preparado (Python, Ollama, OpenCode, RAM compatível).
2. `ollama serve` ativo em `127.0.0.1:11434`.
3. `qwen3:1.7b` (ou `qwen3-1.7b-32k` se RAM `>= 8 GB`) disponível no Ollama.
4. `opencode serve --hostname 127.0.0.1 --port 4096` ativo em loopback.
5. `check_brain_runtime` confirmando `services_available_unverified` (modelo e provedor visíveis).
6. Revisão e autorização expressa da política de permissões do OpenCode pelo fundador.

**Comando exato da futura H3 (com gravação de evidência sanitizada):**
- **Windows (PowerShell):** `powershell -ExecutionPolicy Bypass -File brain\scripts\check_brain_runtime.ps1 -LiveChat -SaveEvidence`
- **Linux / macOS:** `bash brain/scripts/check_brain_runtime.sh --live-chat --save-evidence`

*(O teste envia 1 pergunta curta e inofensiva, registra latência, confere provedor/modelo reportados, detecta eventual acionamento de ferramentas e nunca considera texto isolado como prova suficiente de uso do Qwen.)*

---

## 12. Testes realizados e resultados da regressão

### Novos testes adicionados na REV22
- `test_hardware_profiles_do_not_assume_8gb_ram`: `unknown`, `insufficient_for_local_llm` (`2048 MB`), `insufficient_disk` (`1024 MB`), `experimental_8k_only` (`4096 MB` → `qwen3:1.7b`), `recommended_32k_ready` (`16384 MB` → `qwen3-1.7b-32k`).
- `test_latency_and_sanitized_h3_evidence_writer`: confirma `latency_ms` numérico, redação de `OPENAI_API_KEY=sk-...` na evidência e gravação segura em diretório confinado com `secrets_included: false`.
- `test_prepare_local_brain_assistant_read_only_and_windows_guidance`: confirma modo read-only (`live_chat_executed: false`, `opencode_json_modified: false`), 10 itens nos 5 estados oficiais e orientações PowerShell quando simulado em Windows.
- `test_opencode_effective_permissions_honest_gaps` / `test_h3_conversation_prepared_not_executed`: confirma `plan_id="rev22-h1-h6-assisted-homologation"`, proposta de menor privilégio com 11× `"deny"` não aplicada ao `opencode.json`, e comandos `--save-evidence` / `-SaveEvidence`.

### Regressão completa aprovada
- `brain/tests`: **25 OK** (17 `test_brain_and_memory.py` + 8 `test_homologation_h1_h6.py`)
- `health_monitor/tests`: **13 OK**
- `commerce/tests`: **5 OK**
- `gateway_bridge/tests`: **27 OK**
- `kaggle_worker/tests`: **79 OK (`skipped=7` esperados)**
- `scripts/ci`: **54 OK**
- **Total Python:** **203 testes aprovados, 0 falhas (`7 skipped` esperados)**
- `PYTHONPATH=kaggle_worker/src python3 -m kaggle_worker.homologation`: `overall_status=passed_with_pending` (`total=8`, `passed=4`, `passed_with_pending=4`, `failed=0`)
- `python3 brain/scripts/prepare_homologation_h1_h6.py`: `ok=True`, `plan=rev22-h1-h6-assisted-homologation`, `live_chat=False`, `kaggle_remote=False`, `net=False`, `gaps=5`
- `python3 brain/scripts/prepare_local_brain.py`: saída limpa (exit `10`, detectou `experimental_8k_only` para 4096 MB RAM, recomendou não criar 32K)
- `bash brain/scripts/check_brain_runtime.sh` (`--help` e padrão): saída limpa (exit `0` no `--help`, `10` no padrão)
- `bash -n`: **`BASH_OK`** | `py_compile`: **`PY_COMPILE_OK`**
- `compile_applet` (`vite build`): **aprovado** | `lint_applet` (`tsc --noEmit`): **aprovado**
- Varredura de segredos: apenas strings sintéticas de teste; zero segredos reais.

### Hashes SHA-256 dos arquivos criados, modificados e preservados
| Arquivo | Status | SHA-256 |
|---|---|---|
| `brain/opencode_bridge.py` | modificado | `7c892c609da9950b386ff1279646dbc438bd30d4b88a4aa14003e7162caefc25` |
| `brain/cli.py` | modificado | `83e7872e870172950f1ab5661d74e1fe405f0a60113f38aa76484ee9399bdb78` |
| `brain/README.md` | modificado | `f6e9009d2ecd236c179c1f8396b0c749d062ee4f199bbb979f089a6308bbfabd` |
| `brain/scripts/prepare_local_brain.py` | **criado** | `0c4f3bbebb320481788f260465d813437d50bb5ea8a93160a02d3388689bb1f6` |
| `brain/scripts/check_brain_runtime.sh` | modificado | `ca8f7bc298e068c5f53d5f55a2ff497c6b1df1b844fd75ce2a114074022b6c33` |
| `brain/scripts/check_brain_runtime.ps1` | modificado | `d1354e699cff0d22f6a48010f377a1e393dbf3001f24e8d7572eeb0f00ccfe01` |
| `brain/scripts/prepare_homologation_h1_h6.py` | modificado | `48f461ffdc91d7d1ef4dae9d75cb122836a3a62630f4731a64672c99f5772627` |
| `brain/tests/test_brain_and_memory.py` | modificado | `d75c41bc50e1139ec990ce82a3f67f57e857eb22b9c28656cf4c2352eb4f3385` |
| `brain/tests/test_homologation_h1_h6.py` | modificado | `0a3f6c60aeca1ab648595fc4489c95ce2b48a955bf4b69c95c3304d17727fffd` |
| `opencode.json` | **intocado** | `ae8ed5ca471d20849d019e69e70ad3fa2908304e18ce0943b0e4ff7bd3d085b9` |
| `kaggle_worker/config/kaggle_sync_manifest.json` | **intocado** | `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043` |
| `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` | **intocado** | `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1` |

---

## 13. Limitações

- Este sandbox Linux não possui `ollama`, `opencode`, PowerShell (`pwsh`/`powershell`) nem `.git`, e tem `4096 MB` de RAM (abaixo dos `8192 MB` recomendados para `num_ctx=32768`).
- `prepare_local_brain.py` e `check_brain_runtime.ps1` ainda precisam ser executados no Windows real do fundador para confirmação fora do Linux.
- Os `7 skipped` em `kaggle_worker/tests` correspondem a dependências externas opcionais do worker (Chromium/Xvfb/Agent S3), preservados sem simulação.

---

## 14. Pendências do fundador

1. Sincronizar manualmente a REV22 na branch `main` e executar a CI oficial no GitHub Actions.
2. Executar `prepare_local_brain.py --interactive` no próprio computador para conferir o perfil real de RAM/disco e instalar Ollama/OpenCode se ausentes.
3. Decidir expressamente se aprova a proposta de menor privilégio (Seção 9) para atualizar `opencode.json` antes da H3.
4. Quando estiver tudo pronto e autorizado, decidir iniciar a **H3** usando o comando da Seção 11.

---

## 15. Próximo marco recomendado

- **REV23 — Execução Autorizada e Auditoria da Primeira Conversa Real (H3):** com a evidência sanitizada gerada no computador do fundador (`.runtime/h3_evidence/h3-evidence-live-*.json`), confirmar em runtime real latência, provedor `ollama`, modelo Qwen esperado e ausência de chamadas de ferramentas.
