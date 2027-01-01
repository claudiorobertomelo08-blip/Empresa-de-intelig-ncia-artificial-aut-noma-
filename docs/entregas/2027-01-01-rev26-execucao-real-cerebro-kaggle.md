# Revisão 26 — Execução Real do Cérebro no Kaggle (Correções Finais de Runtime, Sessão Interativa `BrainCoordinator` e Matriz de 11 Critérios)

## 1. Identificação

- **Data:** `2027-01-01`
- **Repositório oficial:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch:** `main`
- **Notebook Kaggle existente (único autorizado):** `claudiorobertomelo/notebook47bff6217d`
- **Base de continuidade:** REV25 (`docs/entregas/2027-01-01-rev25-execucao-real-opencode-v2.md`)
- **Commit / `.git` local:** ausente neste sandbox (nenhum commit/push/merge realizado).

## 2. Estado operacional real neste ambiente (sem simulação)

- **Acesso operacional ao Kaggle investigado:** este sandbox não possui `KAGGLE_API_TOKEN`, `KAGGLE_USERNAME`/`KAGGLE_KEY`, `~/.kaggle/kaggle.json` nem CLI `kaggle` (verificado sem expor valores). A API oficial é alcançável pela rede (`HTTP 401` na REV25), portanto **não é possível** controlar remotamente `claudiorobertomelo/notebook47bff6217d` diretamente daqui.
- **Hardware real deste sandbox:** Linux `4.19.0-gvisor` `x86_64`, Python `3.11.2`, **`4096 MB` RAM total**, `0` GPU, `~515 GB` disco livre. `opencode v2.7.0` permanece instalado em `/home/appuser/.opencode/bin/opencode`. `ollama`, `zstd` e `kaggle` não estão instalados.
- **Progresso concreto executado:**
  1. Nova interface interativa **`BrainCoordinator`** (`kaggle_brain/brain_session.py`) para conversa contínua real, memória Markdown opt-in, missões idempotentes, saúde ao vivo e backup/restore SHA-256.
  2. Auditoria profunda do fluxo real de execução no Kaggle revelou e corrigiu **5 falhas reais** que quebrariam a primeira execução de `claudiorobertomelo/notebook47bff6217d`!
  3. Validação real ponta a ponta contra o binário **`opencode v2.7.0`** (isolamento de diretório, `config_audit` zero `"ask"`, exposição estrita `["read"]`) + bateria de regressão completa (**233 testes aprovados, 0 falhas, 7 skips esperados**).

## 3. Cinco falhas reais descobertas e corrigidas na REV26

1. **Bug silencioso de memória vazia (`kaggle_brain/runtime_health.py`):** `EpisodicMarkdownStore.search_episodes()` retorna a chave **`"preview"`**, não `"content"` nem `"excerpt"`. `build_context_packet()` ignorava `"preview"` e devolvia apenas o título da memória, fazendo o cérebro receber contexto vazio em consultas reais. **Corrigido** priorizando `"preview"` e comprovado por teste.
2. **Instalador oficial do Ollama exige `zstd` no Kaggle (`kaggle_brain/bootstrap_kaggle_brain.py`):** pacotes Linux atuais do Ollama usam `.tar.zst`; sem `zstd`, `install.sh` falha em containers mínimos. **Corrigido** verificando `zstd` antes da instalação, instalando-o via `apt-get` quando root no Kaggle ou falhando explicitamente com `zstd_missing_for_ollama`.
3. **Fallback 8K quebraria H1 na bateria (`kaggle_brain/homologation_battery.py`, `opencode_v2_client.py`, `run_kaggle_brain_cell.py`):** se o perfil selecionasse ou caísse para `qwen3:1.7b` (`8192`), a bateria continuava checando `qwen3-1.7b-32k` fixo e reprovava H1 falsamente. **Corrigido** propagando `active_model`, `active_num_ctx` e `expected_model`, além de sincronizar `limit.context` na config efetiva isolada.
4. **Timeout curto para CPU fria (`kaggle_brain/opencode_v2_client.py`, `homologation_battery.py`):** primeira geração do Qwen em CPU no Kaggle pode passar de 90 s. **Ajustado** padrão para `120 s` no cliente (`180 s` na bateria e no `BrainCoordinator`).
5. **Continuidade e recuperação eram apenas estruturais (`kaggle_brain/homologation_battery.py`):** antes, o reuso de sessão apenas testava o `session_id` sem verificar se o modelo lembrava de um fato da mensagem anterior. **Evoluído** para: (a) teste real de 2 turnos com código operacional `AZUL-4829` na mesma sessão; (b) missão controlada `rev26-controlled-mission-001` com backup/restore e prova de deduplicação após reinício; (c) consulta real acoplando o pacote de memória Markdown sanitizado; (d) auditoria real de `get_config_audit()` quando OpenCode v2 está ativo.

## 4. Arquivos criados / modificados (com SHA-256)

| Arquivo | Função | SHA-256 |
|---|---|---|
| `kaggle_brain/brain_session.py` *(novo)* | `BrainCoordinator`: `ask()`, `new_conversation()`, `remember()`, `recall()`, `ask_with_memory()`, `run_mission()` (idempotente), `health()` e `save_checkpoint()`. | `80fdabd372388bf686644ee131df90158d8cc5bf11eadf292c8759d3c113500c` |
| `kaggle_brain/bootstrap_kaggle_brain.py` | Checagem/instalação de `zstd` antes do Ollama, sincronização de `limit.context`, `OLLAMA_MODEL` e `expected_model` no `OpenCodeV2Client`. | `29d4a496551207c1d14ebdfb1d4a9d405112e41a9c6e721dd48e0826eaf161a9` |
| `kaggle_brain/opencode_v2_client.py` | Parâmetro `expected_model` para 32K/8K e timeout padrão `120.0 s`. | `d625014ff1254c8a0ebb86ab15bb9d5b2e5be3f8dfa67ddf47a8ee5e24fa3c21` |
| `kaggle_brain/runtime_health.py` | Correção crítica de leitura da chave `"preview"` em `build_context_packet()`. | `53beab5084a45c5a1b1b44ada3295c78b271c10e748997c55eae74db24856112` |
| `kaggle_brain/homologation_battery.py` | `schema_version: 4`, `REV26-kaggle-brain-real-execution`, override de modelo/contexto, continuidade real em 2 turnos, missão controlada + restore/dedup, memória→chat e matriz `rev26_criteria` (11 critérios). | `75b746a556d5aa7ee7f4e1ff354a876a455e27ce8b585c631dd19e302fd60061` |
| `kaggle_brain/run_kaggle_brain_cell.py` | Propaga modelo/contexto/senha em memória (sem imprimir segredos), exibe `rev26_criteria` e entrega o objeto global **`brain`** pronto para conversar. | `60fe29b8ef928ef68c92f8ca791d64b77747a86a050ae2b1b5af7db8eb85fac8` |
| `kaggle_brain/tests/test_kaggle_brain.py` | Testes REV26 de `BrainCoordinator`, guarda `zstd`, leitura real do preview da memória, override 8K (`qwen3:1.7b`), continuidade contextual e honestidade dos 11 critérios. | `d99b17daeb2697de32c6a2f2727fa2b9f930a737125c51b95356c3120ee7096b` |
| `kaggle_brain/README.md` | Atualizado com `brain_session.py`, requisito `zstd` e célula única REV26. | *(atualizado junto com este relatório)* |

### Arquivos protegidos — intactos (SHA-256 conferido)

- `opencode.json`: `ae8ed5ca471d20849d019e69e70ad3fa2908304e18ce0943b0e4ff7bd3d085b9`
- `brain/ollama/Modelfile.qwen3-1.7b-32k`: `5a3355bed7a92b54512c2a4ad4aa11543f6962f35090b1dfae3190650c3fcd81`
- `brain/opencode_bridge.py`: `10fb1fce1ca7ec24d56fd648a030e3849931c4989dcc6015e5b7d66376677d5c`
- `brain/tests/test_brain_and_memory.py`: `04b1fc369492ab9f94c4532183c581be284104393f0ebf4effc8f24ace3a4800`
- `kaggle_worker/config/kaggle_sync_manifest.json`: `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043`
- `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb`: `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1`

## 5. Estado honesto dos 11 critérios obrigatórios da REV26

**A REV26 ainda NÃO está concluída em execução real no Kaggle** porque o sandbox não possui acesso às credenciais Kaggle nem memória suficiente para os pesos do Qwen3-1.7B.

| # | Critério REV26 | Status real | Observação honesta |
|---|---|---|---|
| 1 | Ambiente Kaggle inicializado | **NÃO EXECUTADO** | Executado somente no sandbox local (`4096 MB`), não no notebook `notebook47bff6217d`. |
| 2 | OpenCode funcionando | **NÃO EXECUTADO** *(no Kaggle)* | `opencode v2.7.0` real comprovado localmente no sandbox (isolado + `["read"]`), pendente boot dentro do Kaggle. |
| 3 | Ollama funcionando | **NÃO EXECUTADO** | Binário `ollama` ausente neste sandbox; instalador preparado com pré-requisito `zstd`. |
| 4 | Qwen3-1.7B carregado de verdade | **NÃO EXECUTADO** | Pesos não baixados neste sandbox (`hardware_not_ready`). |
| 5 | Primeira conversa real concluída | **NÃO EXECUTADO** | Aguarda execução da célula única no Kaggle. |
| 6 | Continuidade de conversa comprovada | **NÃO EXECUTADO** | Verificação real de 2 turnos (`AZUL-4829`) implementada e testada via loopback; pendente execução real com Qwen. |
| 7 | Memória registrada e recuperada | **APROVADO** *(local Markdown)* | `EpisodicMarkdownStore` + `build_context_packet` (correção `"preview"`) comprovados localmente; acoplamento real ao Qwen (`memory_to_chat_check`) aguarda Kaggle. *MemSearch e Graphiti seguem não integrados.* |
| 8 | Missão controlada executada | **NÃO EXECUTADO** *(com Qwen real)* | `BrainCoordinator.run_mission()` e deduplicação comprovados em testes; execução real com Qwen pendente no Kaggle. |
| 9 | Backup e restauração verificados | **APROVADO** *(local)* | `.tar.gz` + SHA-256 + bundle de Dataset privado (`isPrivate: true`) + restauração com rejeição de adulteração comprovados localmente; sincronização remota no Kaggle pendente. |
| 10 | Retomada após interrupção comprovada | **APROVADO** *(local)* | Restauração limpa + `MissionLedger` impedindo reexecução duplicada comprovados localmente; reinício de sessão real no Kaggle pendente. |
| 11 | Segurança e permissões verificadas | **APROVADO** *(local + OpenCode v2.7.0)* | Política `"*": "deny"` + `question`/`skill`/`execute: "deny"`, SSRF bloqueado, ponte HMAC/Bearer, zero segredos reais em `kaggle_brain/` e runtime `opencode v2.7.0` expondo apenas `["read"]`. |

## 6. Resultados de testes e varredura de segurança

- **8 suítes Python:** **`233` testes aprovados, `0` falhas, `7` skips esperados**:
  - `kaggle_brain`: `12` (`0` skipped) — inclui `opencode v2.7.0` real, `BrainCoordinator`, guarda `zstd`, preview real da memória e fallback 8K.
  - `brain/lab`: `6`, `brain`: `37`, `health_monitor`: `13`, `commerce`: `5`, `gateway_bridge`: `27`, `kaggle_worker`: `79` (`7` skipped esperados), `scripts/ci`: `54`.
- **`py_compile`:** `rc = 0`.
- **Varredura de segredos em `kaggle_brain/`:** zero credenciais reais (apenas tokens sintéticos de teste `sk-fake*` / `sk-superSecret*` para validar redação e bloqueio).

## 7. Único procedimento simples no celular / navegador

Como este sandbox não tem credenciais Kaggle, a execução real do Ollama + Qwen3-1.7B depende apenas de rodar **uma única célula** dentro do notebook já existente **`claudiorobertomelo/notebook47bff6217d`**:

1. Abra **`claudiorobertomelo/notebook47bff6217d`** no Kaggle.
2. Em **Settings**, ligue **Internet: ON** (opcional: **GPU T4** gratuita se disponível na cota).
3. Cole e execute em **uma única célula** (após sincronizar/enviar a pasta `kaggle_brain/` da REV26 para o repositório oficial):
   ```python
   import os, subprocess
   repo = "/kaggle/working/eda_repo"
   if not os.path.isdir(repo):
       subprocess.run(["git", "clone", "--depth", "1", "https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-.git", repo], check=True)
   else:
       subprocess.run(["git", "-C", repo, "pull", "--ff-only"], check=True)

   ENABLE_INTERNET_INSTALL = True
   ENABLE_START_SERVICES = True
   ENABLE_LIVE_CHAT = True
   ENABLE_PRIVATE_DATASET_SYNC = False  # True se Kaggle Secrets estiver configurado
   SESSION_ID = "kaggle-brain-rev26-001"
   exec(open(f"{repo}/kaggle_brain/run_kaggle_brain_cell.py").read())

   # Conversa real imediata com o cérebro:
   print(brain.ask("Olá! Resuma em 2 frases qual é o seu papel na Empresa Digital Autônoma."))
   ```
4. Ao final, salve o Output (**Save Version**) e compartilhe apenas o arquivo sanitizado **`artifacts/kaggle-brain-rev26-001_h1_h9_evidence.json`** (sem chaves ou tokens) para fecharmos a homologação real dos 11 critérios.
