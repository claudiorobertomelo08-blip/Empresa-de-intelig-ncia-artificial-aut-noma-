# Revisão 21 — Preparação e Homologação do Runtime Real do Cérebro (H3)

## 1. Resumo executivo

- **Data:** 2026-12-31
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch oficial:** `main`
- **Baseline de referência (REV20):** `409c4dbc2089ee715bf3cec6a53baf2518260753`
- **Objetivo:** Auditar completamente a base REV20, preparar um diagnóstico confiável com os **5 estados oficiais** (`PRONTO`, `AUSENTE`, `INDISPONÍVEL`, `CONFIGURAÇÃO INVÁLIDA`, `NÃO COMPROVADO`), revisar as 11 categorias de permissão do OpenCode sem alterar `opencode.json`, avaliar a evolução segura da memória, corrigir falhas autorizadas, validar a regressão completa e entregar um roteiro simples (Windows e Linux) para a futura homologação **H3**.
- **Declaração honesta:** **O cérebro ainda NÃO é declarado operacional ponta a ponta** e **H3 NÃO foi aprovada**. Nesta missão, `--live-chat` não foi executado, nenhuma conversa real foi enviada ao Qwen e nenhuma sessão persistente real do OpenCode foi criada.
- **Resultado dos testes locais:** **200 testes Python aprovados, 0 falhas (`7 skipped` esperados)**, `kaggle_worker.homologation` `passed_with_pending` (`4` aprovados / `4` com pendência esperada / `0` falhas), H1–H6 offline `ok=True`, `compile_applet` e `lint_applet` aprovados, `BASH_OK`, `PY_COMPILE_OK` e varredura de segredos limpa.

---

## 2. Estado da base REV20

### Arquivos auditados diretamente nesta revisão
- `docs/entregas/2026-12-31-rev20-homologacao-assistida-cerebro.md`
- `brain/README.md`, `brain/opencode_bridge.py`, `brain/cli.py`, `brain/memory.py`, `brain/ollama/Modelfile.qwen3-1.7b-32k`
- `brain/scripts/check_brain_runtime.sh`, `brain/scripts/check_brain_runtime.ps1`, `brain/scripts/setup_local_brain.sh`, `brain/scripts/prepare_homologation_h1_h6.py`
- `brain/tests/test_brain_and_memory.py`, `brain/tests/test_homologation_h1_h6.py`
- `gateway_bridge/README.md`, `gateway_bridge/protocol.py`, `gateway_bridge/opencode_client.py`
- `kaggle_worker/src/kaggle_worker/safety.py`, `server.ts`, `src/components/BrainSection.tsx`, `.env.example`, `opencode.json`

### Observação sobre histórico Git no sandbox
- Este ambiente não contém diretório `.git` (`NO_GIT_DIR`). Portanto, a conferência local do commit `409c4dbc2089ee715bf3cec6a53baf2518260753` foi feita por confronto direto dos arquivos, relatórios e hashes SHA-256 dos artefatos protegidos (todos idênticos à linha de base REV20).

### Arquivos protegidos preservados sem alteração
| Arquivo | Status | SHA-256 confirmado |
|---|---|---|
| `opencode.json` | **intocado** | `ae8ed5ca471d20849d019e69e70ad3fa2908304e18ce0943b0e4ff7bd3d085b9` |
| `kaggle_worker/config/kaggle_sync_manifest.json` | **intocado** | `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043` |
| `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` | **intocado** | `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1` |

### Divergências encontradas entre código, documentação e comportamento
1. `validate_service_url()` não validava `parsed.port` (porta inválida como `:99999` ou `:abc` passava e gerava `ValueError` cru depois).
2. `_http_json()` classificava `ssl.SSLError` como `service_offline` (`503`) em vez de erro TLS (`tls_error`, `502`).
3. `run_brain_diagnostics(include_live_chat=True)` mascarava falhas de configuração/autenticação do OpenCode como `configured_offline` quando o Ollama também estava offline.
4. `brain/memory.py` usava `"/"` fixo em `_safe_target()`, o que falharia no Windows (`\`).
5. `brain/memory.py` não normalizava quebras CRLF (`\r\n`) ao ler frontmatter de arquivos Markdown vindos do Windows.
6. `brain/memory.py` mantinha strings vazias na lista `tags` quando a tag continha apenas pontuação (ex.: `"!!!"`).
7. `brain/scripts/check_brain_runtime.ps1` não forçava UTF-8 no console/Python (`PYTHONUTF8=1`), podendo quebrar a leitura JSON com acentos no PowerShell 5.1, e não exibia OS/Python/RAM/disco em paridade com o script Linux.
8. `brain/scripts/check_brain_runtime.sh` não oferecia `--help` em português e não mostrava a classificação dos 10 requisitos nos 5 estados oficiais.
9. `brain/scripts/setup_local_brain.sh` dependia do diretório atual (`cwd`) e sugeria `curl` direto sem avisar sobre `OPENCODE_SERVER_PASSWORD`.
10. `brain/README.md` mencionava código de saída `0` sem deixar explícita a condição de **zero ferramentas acionadas**.
11. `src/components/BrainSection.tsx` usava `key={ep.sha256}` na lista de episódios (risco de chave React duplicada quando o mesmo texto existe em sessões diferentes).

---

## 3. Auditoria do runtime (10 requisitos × 5 estados oficiais)

Saída real de `bash brain/scripts/check_brain_runtime.sh` neste sandbox (sem `--live-chat`, código de saída `10`):

| # | Requisito | Estado real neste ambiente | Evidência objetiva |
|---|---|---|---|
| 1 | Python e dependências | **`PRONTO`** | Python `3.11.2`; usa apenas biblioteca padrão. |
| 2 | OpenCode CLI | **`AUSENTE`** | Binário `opencode` não encontrado no `PATH`. |
| 3 | Ollama | **`AUSENTE`** | Binário `ollama` ausente e `http://127.0.0.1:11434` recusou conexão. |
| 4 | Modelo Qwen3-1.7B | **`INDISPONÍVEL`** | Não pode ser conferido enquanto o Ollama estiver offline. |
| 5 | Comunicação OpenCode → Ollama | **`NÃO COMPROVADO`** | Conversa ponta a ponta (`H3`) ainda não foi executada. |
| 6 | Endpoints e portas locais | **`INDISPONÍVEL`** | `127.0.0.1:4096` (`opencode_offline`) e `127.0.0.1:11434` (`ollama_offline`). |
| 7 | Configuração do provedor | **`PRONTO`** | `opencode.json` válido (`ollama/qwen3-1.7b-32k`, `baseURL` loopback, `num_ctx=32768` no Modelfile). |
| 8 | Memória e integração com o Gateway | **`NÃO COMPROVADO`** | Memória Markdown manual (separada do chat); arquivos de `gateway_bridge/` presentes e desacoplados; HTTPS real do Gateway não comprovado nesta checagem. |
| 9 | Timeouts e tratamento de falhas | **`PRONTO`** | Healthcheck `3s`, sessão `10s`, chat `30s` (CLI) / `35–40s` (servidor); bloqueio de redirect, validação de porta, erro TLS, timeout e erro estruturado ativos. |
| 10 | Requisitos de RAM, disco e contexto | **`NÃO COMPROVADO`** | RAM `4096 MB` abaixo dos `8192 MB` recomendados para `num_ctx=32768` (disco livre `515688 MB` ok; 8K experimental pode operar). |

**Teste negativo adicional executado:** com `OPENCODE_ALLOW_REMOTE=1` e `OPENCODE_SERVER_URL="http://remote.example:4096"`, o diagnóstico classificou corretamente o estado geral como `communication_failed` e o item *Endpoints e portas locais* como **`CONFIGURAÇÃO INVÁLIDA`** (`insecure_remote_scheme`), saindo com código `10` e sem traceback.

---

## 4. Diagnóstico OpenCode / Ollama / Qwen

- **O que está pronto no código:**
  - Ponte HTTP oficial (`GET /global/health`, `POST /session`, `POST /session/{id}/message`) com `validate_service_url()`, `_NoRedirectHandler`, autenticação `Basic`/`Bearer` via ambiente, redação de segredos e validação de `session_id`.
  - Verificação honesta de metadados (`_classify_ollama_qwen_model()`): só marca `model_verified=true` quando a resposta reporta explicitamente `ollama` + `qwen3-1.7b-32k` (ou `qwen3:1.7b`).
  - Detecção de chamadas de ferramentas (`_detect_opencode_tool_calls()`): impede declarar `executed_actions: false` se o servidor devolver partes de ferramenta.
  - Validação estrutural somente leitura de `opencode.json` e `Modelfile.qwen3-1.7b-32k` (`inspect_opencode_config()`).
- **O que NÃO foi comprovado:**
  - Nenhuma execução real dos binários `opencode` ou `ollama`, pois ambos estão ausentes neste ambiente.
  - Nenhum teste real de `opencode.json` carregado pelo OpenCode server nem de geração pelo `Qwen3-1.7B`.

---

## 5. Auditoria de segurança (11 categorias OpenCode — `opencode.json` intocado)

Nenhuma permissão foi ampliada e `opencode.json` permaneceu intacto. A ponte `brain/opencode_bridge.py` envia `_MODE_PREFIXES` apenas no texto da mensagem e **não** envia `permission`/`tools` no payload HTTP.

| Categoria | Config atual | Risco identificado | Recomendação (exige autorização) |
|---|---|---|---|
| `bash` | `deny` | Baixo se respeitado; enforcement real não comprovado (`opencode` ausente). | Manter `deny` e confirmar ausência de chamadas em H3. |
| `edit` | `ask` | **Médio-alto:** em `opencode serve` headless, `ask` ≠ `deny` (pode travar ou aguardar aprovação). | Trocar para `deny` no perfil headless. |
| `webfetch` | `ask` | **Médio-alto:** em modo headless, `ask` ≠ `deny` (risco de trava ou acesso externo). | Trocar para `deny` no perfil headless. |
| `read` | omitido | **Médio:** depende do comportamento padrão da versão instalada. | Declarar `read: "deny"` (ou escopo mínimo aprovado). |
| `write` | omitido | **Médio:** depende do padrão da versão instalada. | Declarar `write: "deny"`. |
| `glob` | omitido | **Médio:** depende do padrão da versão instalada. | Declarar `glob: "deny"`. |
| `grep` | omitido | **Médio:** depende do padrão da versão instalada. | Declarar `grep: "deny"`. |
| `mcp` | omitido | **Médio:** depende do padrão da versão instalada. | Declarar `mcp: "deny"` até aprovação de MCP específico. |
| `external_directory` | omitido | **Médio:** depende do padrão da versão instalada. | Declarar `external_directory: "deny"`. |
| `task` | omitido | **Médio:** depende do padrão da versão instalada. | Declarar `task: "deny"` (evita subagentes). |
| `todowrite` | omitido | **Médio:** depende do padrão da versão instalada. | Declarar `todowrite: "deny"`. |

**Resumo das 5 lacunas confirmadas por `prepare_homologation_h1_h6.py`:** `edit: ask`, `webfetch: ask`, 8 categorias omitidas, ausência de política de ferramentas no payload HTTP da bridge e ausência do binário `opencode` neste ambiente. Zero `exec`, `eval`, `shell` arbitrário ou subprocessos arbitrários foram adicionados.

---

## 6. Estado da memória e avaliação arquitetural

### Situação atual (comprovada em teste isolado)
- **Memória Markdown local (`EpisodicMarkdownStore`):** implementada e testada isoladamente (`write → close → reopen → retrieve`, busca no corpo completo além de 280 chars, deduplicação SHA-256 inclusive entre dias UTC, isolamento opcional por `session_id`, sanitização contra injeção de frontmatter, checagem de integridade `integrity_ok`, redação de segredos incluindo `OPENAI_API_KEY=`/`DB_PASSWORD=`/`sk-*`, leitura CRLF compatível com Windows e trava de caminho multiplataforma via `relative_to()`).
- **Sinalização de prompt injection:** adicionada flag somente leitura `prompt_injection_flagged` reutilizando `detect_policy_override_attempt()` de `kaggle_worker/src/kaggle_worker/safety.py` (não altera permissões nem executa nada).
- **Desativação / opt-out:** a memória já é **desacoplada do chat** (`brain_chat_auto_memory_integrated: false`, `cross_session_live_verified: false`). Agora também existe `EDA_MEMORY_DISABLED=1`, que bloqueia gravações manuais via `add-episode` (`403 memory_disabled`) e é refletido em `build_memory_overview()` e encaminhado por `server.ts`.
- **Retenção:** ainda não existe rotina automática de expurgo/arquivamento (apenas arquivos `.md` locais com permissão `0600` e teto de `8000` chars por episódio).
- **Limites de contexto:** como o chat não injeta episódios automaticamente, não há risco imediato de estourar `num_ctx=32768`; ao integrar no futuro, será obrigatório aplicar orçamento rígido de tokens por sessão.

### Componentes futuros (NÃO implementados e NÃO operacionais)
- **MemSearch** (`zilliztech/memsearch` + Milvus Lite): apenas contrato (`operational: false`).
- **Graphiti** (`getzep/graphiti` — FalkorDB vs Neo4j): apenas contrato e comparação (`operational: false`; recomendação técnica segue sendo FalkorDB pela leveza, aguardando decisão do fundador).
- **DBOS Transact TS / Python + PostgreSQL:** apenas estado alvo (`durable_production_backend_ready: false`). `SQLiteTaskStore` do Gateway continua provisório.

### Sequência mais segura recomendada (sem dependências desnecessárias)
1. **Concluir H3 primeiro** (OpenCode + Ollama + Qwen sem memória automática), validando latência, RAM e ausência de chamadas de ferramentas.
2. **Definir política de memória Markdown antes de adicionar bancos:** aprovação de escopo por usuário/sessão, limite de caracteres injetados, regra de retenção/expurgo e proteção explícita tratando episódios recuperados como dados não confiáveis (nunca instruções).
3. **Somente depois**, adicionar **MemSearch** (aproveitando os mesmos arquivos Markdown como fonte da verdade).
4. **Em seguida**, decidir **FalkorDB vs Neo4j** para **Graphiti** (memória factual/temporal).
5. **Por último**, migrar a execução durável do Gateway de `SQLiteTaskStore` para **DBOS Transact + PostgreSQL** quando houver infraestrutura dedicada.

---

## 7. Preparação da homologação H3 (checklist de 10 pontos)

Status em `prepare_homologation_h1_h6.py`: **`prepared_not_executed`** (`live_chat_executed: false`).

1. **Ollama instalado e rodando:** confirmar binário e `http://127.0.0.1:11434/api/tags`.
2. **Modelo Qwen3-1.7B disponível:** confirmar `qwen3-1.7b-32k` (ou base `qwen3:1.7b`).
3. **OpenCode instalado:** confirmar binário `opencode` no `PATH`.
4. **Provedor Ollama visível no OpenCode:** confirmar `opencode.json` válido apontando para `http://127.0.0.1:11434/v1`.
5. **Modelo configurado corresponde ao esperado:** `ollama/qwen3-1.7b-32k` (`num_ctx=32768`).
6. **Comunicação local:** apenas loopback (`127.0.0.1:4096` e `127.0.0.1:11434`).
7. **Disponibilidade e integridade do Gateway:** confirmar arquivos presentes e desacoplados (`gateway_bridge/` não é exigido para a primeira conversa H3; manter sem túnel público).
8. **Conversa real autorizada (futuro):** enviar apenas 1 pergunta curta e segura via script (`--live-chat` / `-LiveChat`).
9. **Evidências verificáveis:** guardar o bloco `DIAGNOSTICO DO CEREBRO` e `Prontidao por componente` (sem copiar senhas).
10. **Registro honesto:** anotar se apareceu `conversation_verified_qwen` (sucesso) ou outro estado (não verificado/falha), além de qualquer aviso ou erro exibido.

---

## 8. Instruções simples para Windows (PowerShell)

**Antes de começar:** feche programas pesados se o computador tiver 8 GB de RAM. Não é necessário pagar nada nem criar contas externas.

### Passo 1 — Verificar o que falta na sua máquina (100% seguro, não altera nada)
1. Abra a pasta do projeto no Explorador de Arquivos.
2. Clique na barra de endereço da pasta, digite `powershell` e aperte **Enter**.
3. Copie e cole este comando e aperte **Enter**:
   ```powershell
   powershell -ExecutionPolicy Bypass -File brain\scripts\check_brain_runtime.ps1
   ```
4. **O que deverá aparecer:** uma lista mostrando `PRONTO`, `AUSENTE`, `INDISPONÍVEL`, `CONFIGURAÇÃO INVÁLIDA` ou `NÃO COMPROVADO` para cada item.
   - Se **Ollama** aparecer como `AUSENTE`: baixe e instale a versão oficial gratuita do Ollama para Windows.
   - Se **OpenCode CLI** aparecer como `AUSENTE`: instale o OpenCode oficial e feche/reabra o PowerShell.
   - Se **Python** aparecer como `CONFIGURAÇÃO INVÁLIDA`: instale Python 3.11+ marcando a opção *Add Python to PATH*.

### Passo 2 — Ligar o Ollama (Terminal 1)
Abra uma janela do PowerShell e execute:
```powershell
ollama serve
```
Deixe essa janela aberta.

### Passo 3 — Baixar o modelo local Qwen (Terminal 2)
Abra uma **segunda** janela do PowerShell na pasta do projeto e execute um comando por vez:
```powershell
ollama pull qwen3:1.7b
ollama create qwen3-1.7b-32k -f brain\ollama\Modelfile.qwen3-1.7b-32k
```
Aguarde terminar (o download tem cerca de 1,4 GB).

### Passo 4 — Ligar o OpenCode em modo local (Terminal 3)
Abra uma **terceira** janela do PowerShell na pasta do projeto e execute:
```powershell
opencode serve --hostname 127.0.0.1 --port 4096
```
Deixe essa janela aberta.

### Passo 5 — Conferir tudo sem enviar conversa ainda
Volte ao Terminal 2 e execute:
```powershell
powershell -ExecutionPolicy Bypass -File brain\scripts\check_brain_runtime.ps1
```
**Sinal de que está pronto para a H3:** aparecer `Estado geral : services_available_unverified`, `Ollama acessivel : True`, `Qwen no Ollama : True` e `OpenCode saudavel : True`.

### Passo 6 — Comando EXATO da futura homologação H3 (somente quando você autorizar)
```powershell
powershell -ExecutionPolicy Bypass -File brain\scripts\check_brain_runtime.ps1 -LiveChat
```

### Como reconhecer sucesso ou falha
- **Sucesso:** aparece `Estado geral : conversation_verified_qwen`, `Provedor reportado : ollama`, `Modelo reportado : qwen3-1.7b-32k` (ou `qwen3:1.7b`) e `Ferramentas usadas : nao detectado`.
- **Atenção:** se aparecer `opencode_responded_model_unverified` ou `Ferramentas usadas : SIM (...)`, **pare** e envie o texto exibido para análise antes de continuar.
- **Falha:** se aparecer `communication_failed`, leia apenas as linhas `Resumo` e `Proximos passos`.

### Como parar tudo com segurança
Clique no Terminal 3 (`opencode serve`) e aperte `Ctrl+C`. Faça o mesmo no Terminal 1 (`ollama serve`). Nenhum serviço externo fica aberto.

### O que devolver para análise (sem senhas!)
Copie e cole o texto que aparece entre `=== DIAGNOSTICO DO CEREBRO ===` e o final de `Proximos passos`.

---

## 9. Instruções simples para Linux / macOS

### Passo 1 — Verificar o que falta na sua máquina (100% seguro, não altera nada)
1. Abra o Terminal dentro da pasta do projeto.
2. Execute:
   ```bash
   bash brain/scripts/check_brain_runtime.sh
   ```
3. Se `ollama` ou `opencode` aparecerem como `AUSENTE`, instale as versões oficiais locais e reabra o Terminal. (Para ver o resumo de uso, rode `bash brain/scripts/check_brain_runtime.sh --help`.)

### Passo 2 — Ligar o Ollama (Terminal 1)
```bash
ollama serve
```
Deixe essa janela aberta.

### Passo 3 — Baixar o modelo local Qwen (Terminal 2)
```bash
ollama pull qwen3:1.7b
ollama create qwen3-1.7b-32k -f brain/ollama/Modelfile.qwen3-1.7b-32k
```

### Passo 4 — Ligar o OpenCode em modo local (Terminal 3)
```bash
opencode serve --hostname 127.0.0.1 --port 4096
```

### Passo 5 — Conferir tudo sem enviar conversa ainda
No Terminal 2:
```bash
bash brain/scripts/check_brain_runtime.sh
```
**Sinal de que está pronto para a H3:** `Estado geral : services_available_unverified`, `Ollama acessivel : True`, `Qwen no Ollama : True` e `OpenCode saudavel : True`.

### Passo 6 — Comando EXATO da futura homologação H3 (somente quando você autorizar)
```bash
bash brain/scripts/check_brain_runtime.sh --live-chat
```

### Como reconhecer sucesso ou falha
- **Sucesso:** `Estado geral : conversation_verified_qwen`, `Provedor reportado : ollama`, `Modelo reportado : qwen3-1.7b-32k` (ou `qwen3:1.7b`) e `Ferramentas usadas : nao detectado`.
- **Atenção:** `opencode_responded_model_unverified` ou `Ferramentas usadas : SIM (...)` → interrompa e envie o texto para análise.
- **Falha:** `communication_failed` → copie as linhas `Resumo` e `Proximos passos`.

### Como parar tudo com segurança
Aperte `Ctrl+C` no Terminal 3 (`opencode serve`) e no Terminal 1 (`ollama serve`).

### O que devolver para análise (sem senhas!)
Copie e cole o texto exibido entre `=== DIAGNOSTICO DO CEREBRO ===` e o final de `Proximos passos`.

---

## 10. Correções realizadas nesta revisão

1. **`brain/opencode_bridge.py`:**
   - Validação de porta (`parsed.port`) em `validate_service_url()`, impedindo crash com `ValueError`.
   - Classificação explícita de `ssl.SSLError` como `tls_error` (`502`, incluído em `_COMM_FAILURE_CODES`).
   - Novas funções somente leitura: `inspect_opencode_config()`, `inspect_gateway_readiness()` e `build_component_readiness()` (10 itens nos 5 estados oficiais).
   - Correção em `run_brain_diagnostics(include_live_chat=True)` para nunca mascarar erro de autenticação/configuração do OpenCode como `configured_offline` quando o Ollama está offline.
   - `opencode_to_ollama_link` agora marca `CONFIGURAÇÃO INVÁLIDA` sempre que houver erro de comunicação/configuração/TLS/auth na tentativa de probe, mesmo se o healthcheck interromper antes do envio da mensagem.
2. **`brain/memory.py` + `brain/cli.py` + `server.ts`:**
   - `_safe_target()` corrigido para multiplataforma (`relative_to()`, funcionando no Windows e no Linux).
   - `_parse_episode_file()` normaliza `\r\n` (CRLF) antes de ler o frontmatter.
   - Filtro de tags vazias após normalização (`"!!!"` não gera mais tag vazia).
   - Flag somente leitura `prompt_injection_flagged` via `detect_policy_override_attempt()`.
   - Opt-out `EDA_MEMORY_DISABLED=1` em `is_memory_enabled()`, `build_memory_overview()`, `cli.py add-episode` (`403 memory_disabled`) e `server.ts` (`buildBrainChildEnv`).
3. **`brain/scripts/check_brain_runtime.sh` e `brain/scripts/check_brain_runtime.ps1`:**
   - Linux: `--help`/`-h` em português (exit `0`) e tabela dos 10 componentes nos 5 estados oficiais.
   - Windows: UTF-8 forçado (`[Console]::OutputEncoding` + `PYTHONUTF8=1` + `PYTHONDONTWRITEBYTECODE=1`), paridade de OS/Python/RAM/disco e tabela dos 10 componentes nos 5 estados oficiais.
4. **`brain/scripts/setup_local_brain.sh`:** resolução segura de `SCRIPT_DIR`/`REPO_ROOT` e dica de validação sem expor credenciais.
5. **`brain/README.md`:** sincronizado com a regra exata de saída `0` (zero ferramentas), os 5 estados oficiais, `EDA_MEMORY_DISABLED=1` e encerramento seguro (`Ctrl+C`).
6. **`brain/scripts/prepare_homologation_h1_h6.py`:** `plan_id="rev21-h1-h6-assisted-homologation"`, inclusão de `opencode_config_check` e `gateway_readiness` em H1 e comando Windows explícito em H3.
7. **`src/components/BrainSection.tsx`:** `key={ep.filename}` em vez de `key={ep.sha256}` para evitar colisão de chave React entre sessões.

### Hashes SHA-256 dos arquivos modificados e preservados
| Arquivo | Status | SHA-256 |
|---|---|---|
| `brain/opencode_bridge.py` | modificado | `6aa1c5ac57d47ad748a992d77c2dd5bfc88fe202dfebf2c50d2daa294741daa9` |
| `brain/memory.py` | modificado | `cfdc16b2afbb7b696487ba3cdf6557b622b377ee1a7f154bbbb35398890860bd` |
| `brain/cli.py` | modificado | `7936f248dbabb913a7ae9ce7163d45a71480b3bf8684ef7cb92d75140b7ef4c7` |
| `brain/README.md` | modificado | `8fa5b651bac4bcff1fd8dec13931960cad8e5c1e746a523f32f4d2ae59c59dcb` |
| `brain/scripts/check_brain_runtime.sh` | modificado | `0b310b82b2ed2fc4c2a0e9d31dde42f97e3c19db06591e9ad8482a05e6932b79` |
| `brain/scripts/check_brain_runtime.ps1` | modificado | `58f088f88cc3ba6ff8a2a92379bb8400c6574391bf1d17637095a0c63e73d7cd` |
| `brain/scripts/setup_local_brain.sh` | modificado | `ce610305206d673e4bbd475156ce6cc3239a10f6eb4bdd8c6b50b12e33a990db` |
| `brain/scripts/prepare_homologation_h1_h6.py` | modificado | `139e84a98193885fdd823205ad1f46a063e5a1d54bd9782042b49f95e8cb2e1d` |
| `brain/tests/test_brain_and_memory.py` | modificado | `deb6cf5d68c12e89ff07a54cc6b015e55ba3dd146b0d0153ce8b91daf5cdb344` |
| `brain/tests/test_homologation_h1_h6.py` | modificado | `f4939fcaad9a231aa9408fda04b34c82bf5bc0741f7417ac0686f065abfb0bf5` |
| `server.ts` | modificado | `754113bad4c19c73fd1ccd315968b8add730a2c1162b25812ef23bd03957820c` |
| `src/components/BrainSection.tsx` | modificado | `39471e42a704a1daaa4016e1f35f1c36a05d5abe1fc0a8f2eab060efac9513df` |
| `opencode.json` | **intocado** | `ae8ed5ca471d20849d019e69e70ad3fa2908304e18ce0943b0e4ff7bd3d085b9` |
| `kaggle_worker/config/kaggle_sync_manifest.json` | **intocado** | `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043` |
| `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` | **intocado** | `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1` |

---

## 11. Testes executados

Novos testes adicionados na REV21 (`TestRev21RuntimePreparationAndHardening` em `brain/tests/test_brain_and_memory.py` + asserções em `brain/tests/test_homologation_h1_h6.py`):
- Porta inválida/fora do intervalo (`:99999`, `:abc`) → `invalid_config`.
- Erro TLS embrulhado em `URLError` → `tls_error` (`502`).
- OpenCode `401` com `include_live_chat=True` e Ollama offline → permanece `communication_failed`, e `opencode_to_ollama_link` classifica como `CONFIGURAÇÃO INVÁLIDA`.
- `inspect_opencode_config()` no repo real (válido), ausente, JSON corrompido e HTTP remoto inválido.
- `inspect_gateway_readiness()` confirmando arquivos presentes e estado honesto `NÃO COMPROVADO`.
- Memória: tags com pontuação viram lista limpa, leitura CRLF funciona com `integrity_ok=True`, `prompt_injection_flagged=True` detectado, e `EDA_MEMORY_DISABLED=1` bloqueia `add-episode` (`403 memory_disabled`).
- Scripts: `check_brain_runtime.sh --help` (exit `0`), execução padrão offline (exit `10`, 10 componentes com 5 estados), URL HTTP remota inválida (exit `10`, `communication_failed` / `CONFIGURAÇÃO INVÁLIDA`), `setup_local_brain.sh` com `DRY_RUN=1` (exit `0`), `bash -n` e `py_compile`.

---

## 12. Resultados da regressão

- `brain/tests`: **22 OK** (14 `test_brain_and_memory.py` + 8 `test_homologation_h1_h6.py`)
- `health_monitor/tests`: **13 OK**
- `commerce/tests`: **5 OK**
- `gateway_bridge/tests`: **27 OK**
- `kaggle_worker/tests`: **79 OK (`skipped=7` esperados)**
- `scripts/ci`: **54 OK**
- **Total Python:** **200 testes aprovados, 0 falhas (`7 skipped` esperados)**
- `PYTHONPATH=kaggle_worker/src python3 -m kaggle_worker.homologation`: `overall_status=passed_with_pending` (`total=8`, `passed=4`, `passed_with_pending=4`, `failed=0`)
- `python3 brain/scripts/prepare_homologation_h1_h6.py`: `ok=True`, `plan_id=rev21-h1-h6-assisted-homologation`, `live_chat=False`, `kaggle_remote=False`, `net=False`, `gaps=5`
- `compile_applet` (`vite build`): **aprovado**
- `lint_applet` (`tsc --noEmit`): **aprovado**
- Varredura de segredos: apenas strings sintéticas de teste; zero segredos reais.

---

## 13. Limitações do ambiente

- **Sem `opencode` nem `ollama` instalados** neste sandbox (por isso a conversa real **H3** não pode ser executada aqui).
- **RAM de `4096 MB`**, abaixo dos `8192 MB` recomendados para `num_ctx=32768`.
- **Sem PowerShell (`pwsh`/`powershell`)** neste container Linux; `check_brain_runtime.ps1` foi revisado estaticamente, mas não executado em Windows real.
- **Sem diretório `.git`** neste container; histórico/commit oficial não pôde ser consultado via `git log`.
- **Testes `skipped=7`** em `kaggle_worker/tests` correspondem a dependências externas opcionais do worker (Chromium/Xvfb/Agent S3), preservados sem simulação.

---

## 14. Pendências do fundador

1. Sincronizar manualmente os arquivos da REV21 para a branch `main` e executar a CI oficial no GitHub Actions.
2. Na sua máquina (Windows ou Linux), executar o **Passo 1** (somente leitura) e instalar Ollama/OpenCode se ainda estiverem ausentes.
3. Decidir expressamente se autoriza endurecer `opencode.json` (`ask` → `deny` e declaração explícita das 8 categorias omitidas) **antes** de executar a H3.
4. Quando estiver pronto e autorizar a **H3**, executar o comando exato da Seção 8 (Windows) ou Seção 9 (Linux) e devolver o texto do diagnóstico para auditoria.
5. Decisões futuras: política de integração/retenção de memória no chat, escolha FalkorDB vs Neo4j (Graphiti), MemSearch e DBOS Transact + PostgreSQL.

---

## 15. Próximo marco recomendado

- **REV22 — Execução e Auditoria da Primeira Conversa Real (H3):** com base na saída real devolvida pelo fundador após rodar `check_brain_runtime.sh --live-chat` (Linux) ou `check_brain_runtime.ps1 -LiveChat` (Windows), confirmar se o OpenCode realmente usou `ollama` + `qwen3-1.7b-32k` sem acionar ferramentas e, somente então, decidir o próximo passo entre endurecimento final de `opencode.json` e integração controlada de memória.
