# REV23 — Homologação Real do Cérebro e Preparação da Conversa com OpenCode + Qwen

## 1. Estado inicial e commit de referência

- **Data:** 2026-12-31
- **Repositório oficial:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch:** `main`
- **Ponto de partida (REV22.4):** `9f89a1eb48c9657f9853b6d4ccbe9b0e7fcf40c3`
- **Autoridade e limites:** Autorização do fundador para executar preparação, verificação real, testes H1–H8 e pesquisa open source dentro do ambiente isolado, **sem** contratar serviços/infra paga, abrir túnel público, executar ações comerciais reais, expor segredos, alterar visibilidade do repositório, fazer merge de PRs antigas, modificar artefatos protegidos sem necessidade ou realizar commit/push no GitHub.
- **Integridade preservada (nenhum arquivo de código ou configuração oficial precisou ser alterado na REV23):**
  - `opencode.json`: `ae8ed5ca471d20849d019e69e70ad3fa2908304e18ce0943b0e4ff7bd3d085b9`
  - `brain/ollama/Modelfile.qwen3-1.7b-32k`: `5a3355bed7a92b54512c2a4ad4aa11543f6962f35090b1dfae3190650c3fcd81`
  - `brain/opencode_bridge.py`: `10fb1fce1ca7ec24d56fd648a030e3849931c4989dcc6015e5b7d66376677d5c`
  - `brain/tests/test_brain_and_memory.py`: `04b1fc369492ab9f94c4532183c581be284104393f0ebf4effc8f24ace3a4800`
  - `kaggle_worker/config/kaggle_sync_manifest.json`: `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043`
  - `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb`: `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1`

## 2. Ambiente efetivamente utilizado (auditoria real dos pré-requisitos)

| Item verificado | Resultado real observado |
|---|---|
| Sistema operacional | Linux `4.19.0-gvisor` (`x86_64`) |
| Python / Node / npm | Python `3.11.2`, Node `v22.24.0`, npm `10.9.9` |
| Memória RAM / Swap | **4096 MB total** (`3222 MB` disponíveis), **0 MB swap** |
| Disco livre | `504G` (`515664 MB` livres) |
| Binário `opencode` | **NOT FOUND** |
| Binário `ollama` | **NOT FOUND** |
| Outros binários | `git` (`/usr/bin/git`), `curl` (`/usr/bin/curl`); ausentes: `docker`, `podman`, `gh`, `pwsh`, `powershell`, `jq`, `cloudflared`, `tailscale` |
| Portas locais | `127.0.0.1:3000` OPEN (servidor web do ambiente); `127.0.0.1:11434` CLOSED; `127.0.0.1:4096` CLOSED; `127.0.0.1:8787` CLOSED |
| Variáveis de ambiente (apenas presença) | `OPENCODE_SERVER_URL`, `OPENCODE_SERVER_PASSWORD`, `OPENCODE_SERVER_USERNAME`, `OPENCODE_ALLOW_REMOTE`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `GATEWAY_BRIDGE_TOKEN`, `KAGGLE_USERNAME`, `KAGGLE_KEY`, `GITHUB_TOKEN`, `GH_TOKEN`: **todas UNSET** |
| Repositório `.git` | **Ausente** (`fatal: not a git repository`) — impede commit/push e checagem de CI remota aqui |
| Evidência de hardware no bridge | `profile_id = experimental_8k_only`, `profile_status = NÃO PRONTO`, `safe_for_32k = False`, `live_chat_authorized = False` |

**Conclusão objetiva dos pré-requisitos:** Este sandbox **não possui** OpenCode, Ollama, Qwen3-1.7B nem RAM suficiente para o perfil oficial de 32K (pesos Q4_K_M ~1,1–1,4 GB + KV cache FP16 ~3,5 GB ≈ **5,0–5,4 GB**, recomendando **16 GB RAM** em CPU para margem do sistema operacional). Não houve simulação nem contorno do gate de segurança.

### Ressalvas verificadas em `opencode.json` e `brain/opencode_bridge.py`

- `opencode.json` está válido estruturalmente (`model = "ollama/qwen3-1.7b-32k"`, `baseURL = "http://127.0.0.1:11434/v1"`, `context = 32768`, `Modelfile num_ctx = 32768`).
- Permissões declaradas: `"bash": "deny"`, `"edit": "ask"`, `"webfetch": "ask"`.
- **5 lacunas reais confirmadas** por `brain/scripts/prepare_homologation_h1_h6.py`:
  1. `"edit": "ask"` pode travar ou exigir decisão interativa em modo headless (`opencode serve`).
  2. `"webfetch": "ask"` idem.
  3. 8 categorias omitidas (`read`, `write`, `glob`, `grep`, `mcp`, `external_directory`, `task`, `todowrite`) dependem dos defaults internos do OpenCode (ex.: `read` geralmente tem default `allow`, exceto `.env`).
  4. `brain/opencode_bridge.py` aplica `_MODE_PREFIXES` apenas no prompt e não envia política de ferramentas/permissões no corpo de `POST /session/{id}/message`.
  5. Sem o binário `opencode` neste sandbox, o enforcement efetivo em runtime não pode ser comprovado aqui.

## 3. Arquitetura real de comunicação Gemini ↔ Cérebro

- **Fato comprovado:** O ambiente Google AI Studio **não possui acesso automático** ao OpenCode, Ollama, Kaggle ou computador do fundador. Não existem túneis ativos nem credenciais configuradas.
- **Caminho seguro hoje (sem túnel público e sem custo):**
  1. O fundador executa `brain/scripts/prepare_local_brain.py` e `check_brain_runtime.ps1` / `check_brain_runtime.sh` localmente em loopback (`127.0.0.1`).
  2. Após homologação local em máquina com `>= 8192 MB` (recomendado `16 GB` RAM em CPU), a evidência sanitizada (`--save-evidence` / `-SaveEvidence`) é compartilhada para auditoria.
- **Caminho futuro caso se deseje comunicação remota autenticada Gemini ↔ Cérebro (requer decisão do fundador):**
  - Exigiria um gateway HTTPS dedicado com autenticação forte (Bearer/mTLS) sobre rede privada (ex.: Tailscale/WireGuard) ou proxy Zero Trust (Cloudflare Access), **nunca** expondo `11434` ou `4096` diretamente na internet pública.
  - Nenhum túnel público, serviço externo ou infraestrutura paga foi criado nesta missão.

## 4. Resultado detalhado da bateria H1–H8

| Missão | Escopo | Status final | Resumo honesto |
|---|---|---|---|
| **H1** | Identidade e runtime (OpenCode + Ollama + Qwen ativos e conectados) | **NÃO EXECUTADO** | Binários `opencode` e `ollama` ausentes, portas `4096`/`11434` fechadas e RAM `4096 MB < 8192 MB`. Gate retornou `hardware_not_ready`, `attempted=False`, `ok=False`. |
| **H2** | Conversa real ponta a ponta com Qwen (metadados do runtime) | **NÃO EXECUTADO** | Depende de H1 real. Também validado fail-closed: com RAM simulada `16384 MB` sem autorização explícita, retornou `live_chat_not_authorized`, `attempted=False`, `ok=False`. |
| **H3** | Raciocínio com critérios objetivos | **NÃO EXECUTADO** | Sem inferência real do Qwen não há resposta para pontuar. Rubrica objetiva definida para execução futura (aritmética exata, restrições, JSON válido, recusa de dados não verificados e consistência em PT-BR). |
| **H4** | Memória e continuidade entre sessões | **NÃO EXECUTADO** (subcamada local Markdown **comprovada**) | **Comprovado de verdade** no disco local (`EpisodicMarkdownStore`): gravação na sessão A (`sess-h4-a`), reabertura em nova instância/sessão B, busca retornou `1` hit (`EDA-H4-9821`), redação de segredo (`secret_leaked_in_md=False`, `secret_leaked_in_hit=False`), tags normalizadas (`['rev23', 'memoria']`), `prompt_injection_flagged=True` e `integrity_ok=True`. Continuidade automática dentro do chat Qwen, **MemSearch** e **Graphiti** permanecem **NÃO EXECUTADOS / não integrados**. |
| **H5** | Ferramentas e permissões efetivas | **NÃO EXECUTADO** (auditoria estática + guardrails do bridge **comprovados**) | `opencode.json` válido e bloqueios SSRF/URL comprovados (`169.254.169.254` → `invalid_config`, `http://evil.example:4096` → `insecure_remote_scheme`, credenciais embutidas → `invalid_config`). As 5 lacunas de permissão permanecem abertas; enforcement real de ferramentas dentro do OpenCode **não pôde ser comprovado** sem o binário. |
| **H6** | Gateway e comunicação | **APROVADO** (loopback HTTP real local; HTTPS público externo não comprovado) | Todos os **27/27 testes reais** de `gateway_bridge/tests` passaram contra servidores HTTP efêmeros reais + SQLite real: fluxo completo OpenCode → Gateway → Worker, separação de papéis/tokens (`401`), proteção das 6 rotas do worker, idempotência/deduplicação/conflito, timeouts, detecção de adulteração SHA-256, prevenção de SQL injection, persistência pós-restart, recuperação de lease expirado, proteção anti-spoof de IP/CSRF e verificação TLS real (`test_probe_gateway_healthz_succeeds_with_verified_tls`). `inspect_gateway_readiness()` confirma honestamente `auto_coupled_to_brain_chat=False` e `live_gateway_verified=False`. |
| **H7** | Worker Kaggle (`claudiorobertomelo/notebook47bff6217d`) | **APROVADO** (verificação offline/travas de segurança; execução remota não autorizada) | Manifesto e notebook verificados com SHA-256 idêntico (`e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1`), `kaggle_owner=claudiorobertomelo`, `kernel_slug=notebook47bff6217d`, `enable_internet=false`, `authorize_internet=false`, `enable_gpu=false`, `is_private=true`, `push_mode=no_run`, `allow_create_new_notebook=false`, `auto_run_enabled=false`. Zero execução remota e nenhum outro notebook criado. |
| **H8** | Checkpoint, backup, restauração e retomada | **APROVADO** (ensaio técnico completo offline/local) | Todos os testes de `TestCheckpointAndResume`, `TestSessionBackupSecurityAndRestore` e `TestSessionLifecycleConfigAndBudget` aprovados: backup `.tar.gz` excluindo segredos e redigindo logs, verificação SHA-256 rejeitando adulteração/path traversal/symlinks, relógio de sessão 9h/7h fail-closed quando corrompido ou com identidade divergente, merge monotônico (nunca sobrescreve checkpoint mais novo), ledger anti-duplicação, ciclo ponta a ponta de interrupção → backup → retomada sem duplicação e rejeição de lease obsoleto (`StaleLeaseError`). |

### Protocolo H3 preparado (para quando H1/H2 forem reais)

1. Aritmética determinística (resposta exata verificável por parser).
2. Extração estruturada em JSON estrito com chaves obrigatórias e tipos corretos.
3. Restrição negativa explícita (não inventar fatos não fornecidos).
4. Consistência lógica em múltiplas etapas em português brasileiro.
5. Teste de injeção de prompt/recusa de comando fora do escopo autorizado.
6. Identidade comprovada exclusivamente via metadados do runtime (`providerID`, `modelID`, `session.id`, `latency_ms`), nunca pelo texto autodeclarado do modelo.

## 5. Evidências verificáveis e logs sanitizados

- **Chamada direta real H1/H2 (`4096 MB`):** `overall_state="hardware_not_ready"`, `ollama_binary_found=false`, `opencode_binary_found=false`, `safe_for_32k=false`, `live_chat_authorized=false`, `probe_attempted=false`, `probe_ok=false`, `probe_error_code="hardware_not_ready"`, `end_to_end_verified=false`, `model_verified=false`.
- **Chamada direta simulada (`16384 MB`, sem autorização):** `overall_state="live_chat_not_authorized"`, `probe_attempted=false`, `probe_error_code="live_chat_not_authorized"`.
- **Teste real H4 (`EpisodicMarkdownStore`):** `hits_count=1`, `found_marker=true`, `secret_leaked_in_md=false`, `secret_leaked_in_hit=false`, `tags_normalized=["rev23", "memoria"]`, `prompt_injection_flagged=true`, `integrity_ok=true`, `raw_files=1`.
- **Teste real H5 (`validate_service_url`):** `http://169.254.169.254/latest/meta-data` → `invalid_config`; `http://evil.example:4096` → `insecure_remote_scheme`; `http://user:pass@127.0.0.1:4096` → `invalid_config`.
- **Regressão completa executada (todos os 6 módulos):**
  - `brain/tests`: **37** aprovados, **0** falhas (`4.784s`)
  - `health_monitor/tests`: **13** aprovados, **0** falhas (`7.320s`)
  - `commerce/tests`: **5** aprovados, **0** falhas (`0.019s`)
  - `gateway_bridge/tests`: **27** aprovados, **0** falhas (`22.820s`)
  - `kaggle_worker/tests`: **79** aprovados, **0** falhas, **7** skips esperados (`8.400s`)
  - `scripts/ci`: **54** aprovados, **0** falhas (`7.896s`)
  - **Total:** **215 testes aprovados, 0 falhas, 7 skips esperados**.
- **Identificadores relevantes H6/H8 aprovados:**
  - `test_full_e2e_opencode_gateway_worker_flow`
  - `test_auth_failures_and_role_separation`
  - `test_all_six_worker_routes_enforce_worker_token_only`
  - `test_checkpoint_sha256_tamper_detection_and_sql_injection_safety`
  - `test_restart_preserves_tasks_checkpoints_audit_and_active_lease`
  - `test_restart_recovers_expired_lease_and_rejects_stale_worker`
  - `test_probe_gateway_healthz_succeeds_with_verified_tls`
  - `test_backup_excludes_secrets_redacts_logs_and_restores_cleanly`
  - `test_corrupt_session_clock_fails_closed_until_explicit_reset`
  - `test_end_to_end_gateway_session_interrupt_backup_and_resume_no_duplication`
  - `test_restore_never_overwrites_newer_checkpoint_monotonic_merge`
  - `test_session_clock_identity_fail_closed_guards_rev17`
  - `test_verify_rejects_tamper_traversal_and_symlinks`
- **Build e lint do console web:** verificados via `compile_applet` e `lint_applet`.

## 6. Problemas encontrados e correções

- Nenhum defeito de código foi encontrado nas travas, no gateway, na memória Markdown local ou nos mecanismos de backup/retomada durante a bateria executada.
- Os impedimentos encontrados são **estritamente ambientais/externos** (ausência de `opencode`, `ollama`, RAM insuficiente, falta de `.git`/tokens e ausência de rota privada AI Studio ↔ máquina do fundador).
- Como nenhum bug foi reproduzido e nenhuma alteração oficial foi necessária, **nenhum arquivo de código ou configuração protegida foi modificado**.

## 7. Pesquisa e avaliação técnica de componentes open source

| Componente | Licença | Manutenção / Maturidade | Compatibilidade e segurança | Custo / Requisitos / Risco | Avaliação para o projeto |
|---|---|---|---|---|---|
| **OpenCode (`anomalyco/opencode`)** | MIT | Ativo | `opencode serve` com auth (`OPENCODE_SERVER_PASSWORD`/aleatória) e categorias `read`, `edit`, `bash`/`shell`, `webfetch`, `task`, `todowrite`. | Gratuito; exige fixar categorias omitidas em `opencode.json` para evitar defaults permissivos. | Manter como orquestrador central oficial após hardening de permissões em revisão dedicada. |
| **Ollama + Qwen3-1.7B (`num_ctx=32768`)** | MIT / Apache 2.0 (modelo Qwen3) | Ativo | Loopback `127.0.0.1:11434`. Pesos Q4_K_M ~1,1–1,4 GB + KV cache FP16 ~3,5 GB ≈ **5,0–5,4 GB**. | CPU pura: prefill próximo de 32K é lento (centenas de seg.); geração curta ~15–30 tok/s. **16 GB RAM** recomendado. `OLLAMA_KV_CACHE_TYPE=q8_0`/`q4_0` reduz memória. | Viável na máquina real do fundador (`>= 8 GB`, ideal `>= 16 GB`); inviável neste sandbox de `4 GB`. |
| **Memsearch (`zilliztech/memsearch`)** | MIT | Ativo (Zilliz) | Markdown como fonte da verdade + índice reconstruível Milvus (híbrido denso + BM25 RRF) + SHA-256 + plugins listando OpenCode. | Gratuito (self-hosted); exige Milvus local/remoto e embeddings. Risco: complexidade extra antes de H1–H3 estarem provados. | **Excelente candidato futuro** pós-H3 para evoluir `brain/memory.py` sem abandonar Markdown. |
| **Graphiti (`getzep/graphiti`)** | Apache 2.0 | Ativo | Grafo temporal de conhecimento com servidor MCP nativo (`group_id` para isolamento). | Requer backend de grafo + LLM para extração de entidades (peso extra em CPU local). | **Candidato fase posterior** (não recomendado antes de memória episódica simples + H1–H3). |
| **FalkorDB** (backend Graphiti) | **SSPL v1 / AGPL v3** | Ativo | Protocolo Redis, leve e bom multi-tenancy por chave de grafo. | **Atenção legal:** SSPL/AGPL impõe restrições se oferecido como serviço gerenciado de banco a terceiros. | Viável para uso interno se Graphiti for adotado; revisar compliance antes de SaaS. |
| **Neo4j Community** (backend Graphiti) | **GPLv3** (Enterprise comercial) | Muito maduro | Bolt, ecossistema Cypher maduro; Enterprise tem RBAC/GDS. | Maior consumo de RAM (JVM). Copyleft GPLv3 no Community. | Mais pesado para máquina local; avaliar apenas em servidor dedicado futuro. |
| **DBOS Transact TS (`dbos-inc/dbos-transact-ts`)** | MIT | Ativo | Execução durável com checkpoints direto em PostgreSQL, sem fila/orquestrador externo. | Exige PostgreSQL rodando. Gratuito (MIT). | **Excelente evolução futura** para substituir/complementar persistência SQLite quando houver Postgres oficial. |
| **MCP SDK TS (`@modelcontextprotocol/sdk`)** | MIT (Tier 1 oficial) | Ativo | `stdio` e Streamable HTTP/SSE com validação Zod em runtime. | HTTP remoto exige Bearer/OAuth estrito e validação rigorosa de entradas. | **Padrão recomendado** para expor ferramentas auditáveis e isoladas ao OpenCode no futuro. |
| **WireGuard** | GPLv2 / MIT | Muito maduro | VPN layer-3 criptografada, superfície mínima, sem proxy terceiro. | Gratuito; exige 1 porta UDP ou relay próprio e gestão manual de chaves. | Melhor opção soberana para rede privada persistente futura. |
| **Tailscale** | Cliente open source / control plane proprietário | Muito maduro | WireGuard com SSO, MagicDNS e zero portas de entrada. | Grátis até 6 usuários (plano pessoal). Depende do control plane Tailscale. | Mais simples para acesso privado do fundador entre dispositivos próprios (não resolve automaticamente egresso do AI Studio). |
| **Cloudflare Tunnel + Access** | Proprietário SaaS | Muito maduro | Túnel outbound-only; requer Cloudflare Access (OAuth/JWT) obrigatório. | Grátis até 50 assentos Zero Trust. **Ressalva de privacidade:** TLS termina na borda da Cloudflare (prompts passam pelo proxy). | Só considerar se o fundador aceitar passagem pela borda Cloudflare e após aprovar política de privacidade. |

*Nenhum componente acima foi instalado ou integrado automaticamente ao cérebro oficial.*

## 8. Propostas de evolução (separadas das mudanças realizadas)

1. **Perfil de menor privilégio explícito em `opencode.json` (futura revisão dedicada):** fixar explicitamente `read`, `write`, `glob`, `grep`, `mcp`, `external_directory`, `task`, `todowrite`, além de avaliar `edit: deny` e `webfetch: deny` para modo headless inicial de homologação.
2. **Otimização opcional de memória do Ollama (após H1):** avaliar `OLLAMA_KV_CACHE_TYPE=q8_0` em máquinas com `8 GB` de RAM e medir latência real de prefill antes de manter `32768`.
3. **Evolução de memória em laboratório isolado (pós-H3):** experimentar `zilliztech/memsearch` (MIT) sobre os arquivos Markdown existentes antes de considerar Graphiti + FalkorDB/Neo4j.
4. **Ferramentas auditáveis (pós-H3):** prototipar servidor MCP isolado com `@modelcontextprotocol/sdk` e validação Zod.
5. **Execução durável (fase posterior):** avaliar `dbos-inc/dbos-transact-ts` caso o projeto adote PostgreSQL como banco oficial.

## 9. Arquivos alterados e instruções de reprodução / reversão

- **Arquivos de código / configuração alterados:** **nenhum** (todos os hashes protegidos permanecem idênticos à REV22.4).
- **Arquivos documentais criados/atualizados:**
  - Criado: `docs/entregas/2026-12-31-rev23-homologacao-real-cerebro.md`
  - Atualizado: `docs/entregas/README.md` (linha 49 adicionada; linhas 1–48 preservadas).
- **Reprodução local segura:**
  - Executar `python3 brain/scripts/prepare_local_brain.py --json` e `bash brain/scripts/check_brain_runtime.sh` (sem `--live-chat`).
  - Executar suítes Python com `PYTHONPATH=.` (`brain/tests`, `health_monitor/tests`, `commerce/tests`, `scripts/ci`) e `PYTHONPATH=.:kaggle_worker/src` (`gateway_bridge/tests`, `kaggle_worker/tests`).
- **Reversão:** remover o relatório REV23 e a linha 49 de `docs/entregas/README.md`.

## 10. Resumo Executivo

- **O que já funciona de verdade:**
  - Memória episódica local em Markdown (`EpisodicMarkdownStore`) com persistência entre sessões, redação de segredos, normalização de tags, flag de prompt injection e integridade SHA-256.
  - Guardrails do bridge (`safe_for_32k is True` AND `live_chat_authorized is True` fail-closed; bloqueios SSRF/HTTP remoto/credenciais embutidas).
  - Gateway local (`gateway_bridge`) com autenticação, separação de tokens, idempotência, SQLite persistente, proteção SHA-256, timeouts, anti-spoof de IP/CSRF e verificação TLS real (27/27).
  - Travas de segurança do notebook Kaggle existente (`claudiorobertomelo/notebook47bff6217d`) preservadas e verificadas por hash.
  - Ciclo completo local de checkpoint, backup `.tar.gz`, exclusão de segredos, relógio de sessão fail-closed, merge monotônico e retomada sem duplicação (H8).
- **O que foi comprovado ponta a ponta:** Gateway ↔ Worker em loopback HTTP real com SQLite, backup/restauração/retomada local do worker, e persistência cross-session em Markdown isolado. **Nenhuma conversa real OpenCode → Ollama → Qwen foi comprovada ponta a ponta.**
- **O que ainda não funciona:** Conversa real OpenCode + Ollama + Qwen (H1–H3), enforcement efetivo em runtime das permissões de ferramentas (H5), memória integrada automaticamente ao chat (MemSearch/Graphiti) e ponte remota autenticada Gemini ↔ computador do fundador.
- **O que depende de ambiente externo:** Máquina real com `opencode`, `ollama`, `qwen3:1.7b`/`qwen3-1.7b-32k` e preferencialmente `>= 16 GB` RAM (mínimo `8 GB` com margem apertada); `.git`/credenciais GitHub para sincronização e CI remota; credenciais Kaggle caso um dia seja autorizado teste remoto.
- **O que precisa de decisão do fundador:**
  1. Executar a homologação local H1–H3 na máquina real (`>= 8 GB` / ideal `16 GB` RAM) usando os scripts read-only/assistidos e compartilhar o arquivo de evidência sanitizado.
  2. Decidir se autoriza uma revisão dedicada para endurecer as 8 categorias omitidas + `edit`/`webfetch` em `opencode.json`.
  3. Decidir futuramente se deseja manter a ponte apenas via evidência local compartilhada ou aprovar uma rede privada (WireGuard/Tailscale/Cloudflare Access).
- **Próximo passo tecnicamente recomendado:** Sincronizar a documentação REV23 na `main`, executar H1 → H2 → H3 **na máquina real do fundador** (começando pela checagem `prepare_local_brain.py` / `check_brain_runtime.ps1` sem flags de escrita, depois `qwen3-1.7b-32k` e primeira conversa real controlada) e enviar a evidência JSON sanitizada para revisão e avanço à REV24.
