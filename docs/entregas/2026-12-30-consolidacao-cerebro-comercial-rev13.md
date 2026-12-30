# Revisão 13 — Consolidação Técnica, Segurança, Cérebro OpenCode/Qwen3 e Fundação Comercial

## 1. Identificação

- **Data:** 2026-12-30
- **Repositório oficial:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch / HEAD de referência na `main`:** `870c1cdaa8d3b48dd5e81ad3d3164a0021233618` (`2026-12-30T12:04:31Z`)
- **Escopo:** entrega local consolidada no Google AI Studio (sem commit/push, sem merge/fechamento de PRs, sem execução remota no Kaggle, sem Internet/GPU, sem ações comerciais externas).

## 2. Reconciliação das PRs e Execuções Oficiais (`main` `870c1cda`)

- **Run Offline `52746173079`** (`main`, `870c1cda`): `completed / success` (artefato `18239336495`, `11061` B, `sha256:66f9ad08cc7ced0e6af8d768035fba1f1c188c2d10386b549ec8cad73e16e7ce`).
- **Run Runtime H2/H3/H4 `52746173065`** (`main`, `870c1cda`): `completed / success` (artefato `18238483286`, `258734` B, `sha256:159e11a1b24d087ca3c80cf5f240f06bb1918461e9907d2089993ed517ce0e04`).
- **PR #1 (`0630def2`, Run `52542285653`) — OBSOLETA:** `requirements.lock` com `259524` B, `128` pins, `2957` hashes, **`setuptools=False`** (quebra `modelscope==1.40.3`).
- **PR #2 (`37efff20`, Run `52733887289`) — VERSÃO CORRETA DO LOCKFILE:** `requirements.lock` com `259571` B, `sha256=aaf4830b71d5d9e2ca77c3559399125902f8e1fb0d972263094ac84534a8ef92`, **`129` pins**, **`2959` hashes**, `modelscope=True`, **`setuptools=True`**. Observação honesta: o download do ZIP do artefato `18234490328` exige autenticação GitHub (`HTTP 401` sem token); os metadados acima refletem a auditoria já registrada na PR #2 e no workflow oficial.
- **PR #3 (`7a15322c`) — INCORPORADA / OBSOLETA (`mergeable_state=dirty`):** os 6 arquivos da rev12 conferidos por SHA-256 já estão byte-a-byte em `main` (`870c1cda`). Nenhuma PR foi alterada, aprovada, fechada ou mergeada.

## 3. Segurança e Hardening

Resumo detalhado em [`../../walkthrough.md`](../../walkthrough.md). Principais correções aplicadas:

- `gateway_bridge/server.py`: validação estrita de `task_id` (`_SAFE_ID_RE`), recusa `HTTP 400` para cabeçalho `Transfer-Encoding` e auditoria em `opencode_get_checkpoints`.
- `server.ts`: isolamento mínimo de variáveis de ambiente para todos os processos filhos (`buildSanitizedChildEnv`), redação de segredos em erros/saídas (`redactServerText`), handler JSON `400` para payload malformado, validação de `X-Worker-Id` no proxy de worker e uso de marcadores booleanos (sem valores reais de credenciais) ao consultar prontidão dos conectores comerciais.
- Dependências: `bun audit` com **`0` vulnerabilidades (`261` pacotes)**. Nenhuma dependência nova adicionada em `package.json`.

## 4. Cérebro Funcional (OpenCode + Qwen3-1.7B + Ollama) e Memória

- **`opencode.json`**: provedor `ollama` (`http://127.0.0.1:11434/v1`), modelo `ollama/qwen3-1.7b-32k` (`context: 32768`, `output: 4096`), permissões conservadoras (`edit: ask`, `bash: deny`, `webfetch: ask`).
- **`brain/ollama/Modelfile.qwen3-1.7b-32k`**: `FROM qwen3:1.7b` com `PARAMETER num_ctx 32768` e `PARAMETER temperature 0.2`.
- **`brain/scripts/setup_local_brain.sh`**: script seguro com `DRY_RUN=1` por padrão.
- **`brain/opencode_bridge.py` + `brain/cli.py`**: cliente HTTP real para `GET /global/health`, `POST /session` e `POST /session/{id}/message` (OpenCode) e `GET /api/tags` (Ollama). Separação explícita entre `Conversa`, `Planejamento` e `Proposta de execução`. Zero respostas simuladas e zero provedores pagos externos.
- **`brain/memory.py`**: contratos `MemSearchContract` (episódica, MIT) e `GraphitiContract` (factual/relacional/temporal, Apache 2.0), armazenamento provisório `EpisodicMarkdownStore` com confinamento de caminho, redação de segredos e deduplicação SHA-256. **Status honesto:** `persistent_memory_operational: false` e `durable_production_backend_ready: false`.
- **Decisão em aberto (FalkorDB vs Neo4j):** recomendação técnica para início local/gratuito é **FalkorDB** (menor consumo de RAM sem JVM, container único, multi-tenancy nativo; revisar licença SSPL caso oferecido como serviço gerenciado a terceiros). **Neo4j Community** (GPLv3) fica documentado como alternativa para GDS/RBAC Enterprise. Nenhuma escolha foi travada sem aprovação do fundador.

## 5. Fundação Comercial (`commerce/`)

- **`commerce/connectors.py`**: conectores modulares para **Awin**, **Hotmart**, **Admitad** e **Lomadee** — todos retornam `not_configured` enquanto variáveis de ambiente estiverem ausentes (zero contas/vendas inventadas), com normalizadores HTTPS puros.
- **`commerce/gates.py`**: gates **`W05` (publicação)**, **`W06` (mensagens)** e **`W07` (anúncios/gastos)** estritamente fail-closed (`HTTP 403`).
- **`commerce/models.py` + `commerce/pipeline.py` + `commerce/cli.py`**: `SQLiteCommerceStore` (explicitamente provisório), scoring determinístico explicável (`comissão 35 + demanda 30 + cookie 20 + segurança reembolso 15`), rascunhos (`draft_awaiting_w05`), campanhas (`planned_blocked_by_gates`), livro de tracking idempotente (`click`/`sale`/`commission`/`refund`) e analytics calculado somente sobre registros reais (`R$ 0,00` quando vazio).
- **`.env.example`**: adicionados placeholders vazios para OpenCode/Ollama e redes de afiliação.

## 6. Interface Web (Top Bar com 5 abas)

- **`src/App.tsx`** + **`src/components/AuthGateCard.tsx`**: sessão administrativa compartilhada exclusivamente em memória React (zero `localStorage`/`sessionStorage`). Top Bar mantida com 5 links curtos: `Cérebro`, `Comercial`, `Execução`, `Ambientes`, `Arquivos`.
- **`src/components/BrainSection.tsx`**: indicador real de ligação (`Conectado em tempo real` vs `Configurado · aguardando runtime local`), modos `Conversa` | `Planejamento` | `Proposta de execução`, episódios Markdown provisórios, tabela honesta de memória e comparação FalkorDB vs Neo4j.
- **`src/components/CommerceSection.tsx`**: status dos 4 conectores, testes interativos de bloqueio `HTTP 403` dos gates `W05`/`W06`/`W07`, cadastro e ranking explicável de ofertas, rascunhos, planos de campanha, registro de eventos idempotentes e analytics real.
- **`src/components/FilesHubSection.tsx`** e **`src/components/LiveConsoleSection.tsx`**: preservam integralmente explorador de arquivos, verificação, transferência GitHub/ZIP e console Gateway HTTPS.

## 7. SHA-256 dos Arquivos Criados/Modificados

| Arquivo | SHA-256 |
|---|---|
| `gateway_bridge/server.py` | `51511e2c93faca1bd5e31403998d4c3717e03d18bb0ec4e0065bb249a9a1a5d2` |
| `server.ts` | `8ca69dfe9eb9e9f27dcddc65e89f264f4266e67388335c0609fd2177fb68a3c5` |
| `opencode.json` | `ae8ed5ca471d20849d019e69e70ad3fa2908304e18ce0943b0e4ff7bd3d085b9` |
| `.env.example` | `f9b756eb075188083f163382e57d4bc6b23b316f92d7473851b055842970e33d` |
| `brain/__init__.py` | `d4bea9161dd65312f56369144772289d3a6367c8dde676fb619195bfc05c519b` |
| `brain/opencode_bridge.py` | `2837df95e689dd5f89bd07579bfaaa8b43cc96ddcebede8a911e5d3420c2c864` |
| `brain/memory.py` | `f7b3da6a1e4bd605b6088750c444c36c48f5e83b6f702bedd71f2d508ddfe95f` |
| `brain/cli.py` | `7ee329a891f26f86d96d81d3869a064ce49faf46ccd9f9249c3ccbd79f159b91` |
| `brain/ollama/Modelfile.qwen3-1.7b-32k` | `5a3355bed7a92b54512c2a4ad4aa11543f6962f35090b1dfae3190650c3fcd81` |
| `brain/scripts/setup_local_brain.sh` | `eb2c865638ef20ba13ff92762adf8add97786d6e116881344afeb004cc4f4cbc` |
| `brain/tests/test_brain_and_memory.py` | `5f4c5bae5fc6f93b190888be658613da2749be38a8b75a541618acfe12a9da63` |
| `commerce/__init__.py` | `1e56e4989cf01b6e65411a518423ef1f447cf19cd550f80a6205e0d6a19d1362` |
| `commerce/models.py` | `d871d0e9e1e3d823a691e281a4985c3d6768822bf5a9259d128c7b18e82d20e3` |
| `commerce/gates.py` | `6fb813a7202a507ed54af2e5f84b67c2c55cecffc92319886b2a00dae73276cd` |
| `commerce/connectors.py` | `cf81cd5905598ebd7256ed566c295dd8ac49c0dc49166938d7f9384d6e48a299` |
| `commerce/pipeline.py` | `fb743ac71905871d57eaa255141ba6769f9994720ae004f1905b03ecddd51bdf` |
| `commerce/cli.py` | `c978856339d0e0622fc55902d608d9fd1e995929052c76e06ad9256d9f3b08b5` |
| `commerce/tests/test_commerce.py` | `8fc09d0dd644005d8e59a04864f38a445bb8c574867f408d7a30603a9145f444` |
| `src/App.tsx` | `3e3a445f98eb067376594ec7ee06fcb586f9972974a3fcf406ebd9bb26035957` |
| `src/components/AuthGateCard.tsx` | `5f86d2371d6fca5b4e06fe3da6a72010e81a1571c078f4495006e321e673f18a` |
| `src/components/BrainSection.tsx` | `1299ad6f92410eb49978b83177d995722f4095b5b5ab130da5668a2a8655ae4f` |
| `src/components/CommerceSection.tsx` | `217eb12b24d575fe11adae93a44f26d56242a609e775fdbe19580e8f185e746b` |
| `src/components/FilesHubSection.tsx` | `924ffd171aa35b3ae8c873e6c9d8104830db7eb8983ea67935b93d39108173cc` |
| `src/components/LiveConsoleSection.tsx` | `9e06c5ae643109e0ed1218decb345f45cba86222d1a92bab698d034b044e8ede` |

## 8. Resultados dos Testes e Classificação

| Verificação | Evidência real | Classificação |
|---|---|---|
| `brain/tests` | `Ran 6 tests in 1.524s · OK` (wire OpenCode/Ollama loopback, auth `401`, SSRF/redirect `302`, redação, Markdown dedup, CLI) | **Aprovado** |
| `commerce/tests` | `Ran 5 tests in 0.026s · OK` (conectores `not_configured`, normalizadores HTTPS, scoring, idempotência, reembolsos, gates `W05`/`W06`/`W07` `403`) | **Aprovado** |
| `scripts/ci` | `Ran 54 tests in 7.857s · OK` | **Aprovado** |
| `gateway_bridge/tests` | `Ran 27 tests in 23.135s · OK` | **Aprovado** |
| `kaggle_worker/tests` | `Ran 68 tests in 3.357s · OK (skipped=7)` | **Aprovado com pendência externa** (`skipped=7` por ausência de Xvfb/Chromium/GPU/lockfile local) |
| `kaggle_worker.homologation` | `overall_status: passed_with_pending` (`4 passed`, `4 passed_with_pending`, `0 failed`) | **Aprovado com pendência externa** |
| `bash -n`, `tsc --noEmit`, `vite build`, `bun audit`, secret scan | `BASH_OK`, `Linting completed successfully`, `Build succeeded`, `0 vulnerabilities (261 packages)`, `NO_SECRETS` | **Aprovado** |
| Execução real OpenCode + Qwen3-1.7B via Ollama | Binários `ollama`/`opencode` ausentes e portas `11434`/`4096` offline neste sandbox | **Bloqueado por dependência** |
| Memória vetorial MemSearch / Graphiti / DBOS + PostgreSQL | Pacotes `memsearch`, `graphiti-core`, `dbos`, `psycopg` e Docker/PostgreSQL/FalkorDB/Neo4j ausentes | **Bloqueado por dependência** |
| Falhas encontradas | Nenhuma (`0`) | **Falhou** (0 itens) |

## 9. Decisões do Fundador e Próximo Passo

1. **GitHub / PRs:** avaliar merge da **PR #2** (`129` pins, `setuptools=True`, `sha256=aaf4830b...`) e fechamento das PRs obsoletas **#1** (`setuptools=False`) e **#3** (já incorporada em `870c1cda`).
2. **Sincronização desta entrega:** revisar e sincronizar os arquivos listados na seção 7 para o repositório oficial.
3. **Escolha de grafo (Graphiti):** aprovar **FalkorDB** (recomendado para início local leve) ou **Neo4j Community**.
4. **Próximo passo objetivo:** na máquina/runtime do fundador (com >= 8 GB RAM), executar `brain/scripts/setup_local_brain.sh` com `DRY_RUN=0`, iniciar `ollama serve` e `opencode serve`, e então validar conversa ao vivo na aba **Cérebro**.
