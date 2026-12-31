# REV24 — Encontrar e Preparar o Ambiente Real de Homologação do Cérebro (Sem PC Pessoal)

## 1. Identificação e condição de conclusão

- **Data:** 2026-12-31
- **Repositório oficial:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch:** `main`
- **Base oficial (REV23):** `787fb9d64e866e715dac631d9cf1aba76bdaa575`
- **Perfil do fundador:** utiliza **celular e navegador**, sem computador pessoal disponível para instalar e manter o cérebro localmente.
- **Condição alcançada nesta missão (clara e honesta):**
  > **Laboratório isolado preparado para execução gratuita via navegador/celular (`GitHub Actions ubuntu-latest`, 16 GB RAM), mas conversa real OpenCode + Qwen ainda NÃO EXECUTADA neste sandbox porque o ambiente isolado possui apenas 4096 MB de RAM, sem `opencode`/`ollama` e sem `.git`/token para acionar o runner remoto.**

### Separação rigorosa de objetivos

- **Objetivo A — Homologação do runtime (OpenCode + Ollama + Qwen3-1.7B):** **Desbloqueado tecnicamente sem PC pessoal** via runner efêmero `ubuntu-latest` do GitHub Actions (template pronto em `brain/lab/homologate_brain_ephemeral.workflow.yml`, aguardando ativação manual após revisão).
- **Objetivo B — Comunicação interativa Gemini ↔ cérebro:** **Continua não implementado** e **não bloqueia o Objetivo A**. O Google AI Studio não possui rota privada automática até um runner efêmero ou rede privada do fundador.

---

## 2. Alternativas pesquisadas e fontes oficiais

Fontes verificadas:

- GitHub Actions (runners padrão): documentação oficial `docs.github.com` (*GitHub-hosted runners reference*).
- GitHub Codespaces (cotas mensais): documentação oficial `docs.github.com` (*About billing for GitHub Codespaces*).
- Kaggle Notebooks (especificações e cotas): `https://www.kaggle.com/docs/notebooks` e `https://www.kaggle.com/docs/efficient-gpu-usage`.
- Google Colab (limites dinâmicos e ToS): documentação oficial/FAQ `research.google.com/colaboratory/faq.html`.
- OpenCode (`anomalyco/opencode`, licença MIT) e schema de permissões: `https://opencode.ai/docs/permissions` e `https://opencode.ai/config.json`.
- Ollama (`ollama.com/install.sh` / docs oficiais).
- Hugging Face Spaces e Lightning AI Studios (documentação oficial de tiers gratuitos).

### Comparação técnica e de custos (fatos confirmados vs estimativas)

| Ambiente | RAM / CPU / GPU | Disco / Persistência | Limite de sessão e cota gratuita | Acesso por celular/navegador | Egress / Rede | Privacidade / Riscos | Compatibilidade e veredito |
|---|---|---|---|---|---|---|---|
| **GitHub Actions (`ubuntu-latest`)** | **16 GB RAM**, **4 vCPU x64**, sem GPU (fato oficial) | **14 GB SSD** efêmero (fato oficial); artefatos retidos por prazo configurável (ex.: 7 dias) | Máx. **6 h/job** (fato oficial). **2.000 min/mês** grátis em repo privado; ilimitado em público | **Excelente**: dispara via `workflow_dispatch` e baixa evidência JSON pelo app/navegador | Egress normal para baixar `ollama`, `opencode` e `qwen3:1.7b`; **zero porta de entrada** | **Alta** em repo **privado**: VM efêmera descartada após o run, sem túnel público | **🏆 RECOMENDADO para Objetivo A (H1–H3)** — zero PC, zero custo, 16 GB RAM |
| **Lightning AI Studio (Free)** | **16 GB RAM**, **4 vCPU**, créditos iniciais de GPU (fato documentado) | **10 GB persistente** (fato documentado) | **4 h** contínuas por sessão (reiniciável) | Bom via navegador (VS Code web) | Egress normal; sem exposição pública obrigatória | Workspace **privado por padrão** | **🥈 Alternativa interativa** caso deseje terminal manual no navegador |
| **GitHub Codespaces (Free)** | 2-core (8 GB RAM) ou 4-core (16 GB RAM) (fato oficial) | **15 GB/mês** (parados ainda consomem cota!) | **120 core-hours/mês** (~60 h em 2-core ou ~30 h em 4-core) | Bom via navegador mobile/tablet | Egress normal; forwarding privado por conta GitHub | Privado da conta; cuidado com cota de storage e consumo em 4-core | **🥈 Alternativa interativa**, mas consome cota mensal mesmo parado |
| **Kaggle (`notebook47bff6217d`)** | **30 GB RAM / 4 vCPU** (CPU) ou **29 GB + 2×T4** (GPU ~30 h/semana) (fato oficial) | **20 GB** `/kaggle/working` | Máx. **12 h** (idle 20–60 min) | Razoável via navegador | **Travado (`enable_internet: false`)** no manifesto oficial! | Privado; exige verificação telefônica para Internet/GPU | **Bloqueado hoje pelas travas oficiais** (offline). Só viável com Dataset privado pré-empacotado ou decisão para habilitar Internet |
| **Google Colab (Free)** | ~**12–13 GB RAM** (estimativa típica), T4 **não garantida** (fato oficial: limites dinâmicos) | ~100 GB efêmero (perdido ao encerrar) | Máx. **12 h** (idle 60–90 min; limites não publicados) | Razoável via navegador | Egress normal | ToS proíbe serviços de fundo; garantias limitadas em conta gratuita | **Não recomendado como base principal** (limites opacos e ToS restritivo) |
| **Hugging Face Spaces (CPU Basic)** | **16 GB RAM / 2 vCPU** (fato documentado) | 50 GB efêmero | Dorme após 48 h; Spaces dinâmicos/Docker passaram a exigir plano pago em vários cenários | Bom | Egress normal | **Público por padrão** (privado exige plano pago) | **Descartado** por risco de exposição pública e restrição gratuita |

### Análise específica do Kaggle (`claudiorobertomelo/notebook47bff6217d`)

Mantendo intactas as travas oficiais (`enable_internet: false`, `enable_gpu: false`, `--no-run`, `allow_create_new_notebook: false`), o Kaggle **não consegue** baixar `ollama`, `opencode` nem os pesos de `qwen3:1.7b` dentro da sessão. Ele **não foi alterado**. O único modo offline futuro seria criar/anexar um Dataset privado contendo binários Linux + blobs do modelo (complexo e pesado no celular), enquanto habilitar Internet/GPU exigiria autorização formal do fundador e verificação telefônica na conta Kaggle.

---

## 3. Ambiente recomendado e justificativa

**Recomendação principal (Objetivo A):** **GitHub Actions `ubuntu-latest`** via workflow manual e efêmero (`brain/lab/homologate_brain_ephemeral.workflow.yml`).

- **Zero PC pessoal:** acionável 100% pelo celular/navegador no GitHub.
- **Folga real de RAM:** **16 GB RAM** contra **~5,0–5,4 GB** estimados para Qwen3-1.7B (`num_ctx=32768`, Q4_K_M + KV cache FP16) — e ainda reduzível usando `OLLAMA_KV_CACHE_TYPE=q8_0`.
- **Custo zero:** roda em ~5–15 min dentro dos **2.000 min/mês gratuitos** em repositório privado (mantendo o repositório privado!).
- **Isolamento máximo:** `permissions: contents: read`, `persist-credentials: false`, actions fixadas por SHA-256 (mesmos hashes de `validate_kaggle_worker.yml`), senha efêmera mascarada com `::add-mask::`, loopback `127.0.0.1` exclusivo e VM destruída ao final.
- **Nenhuma alteração automática ao oficial:** o template permanece em `brain/lab/`, **fora** de `.github/workflows/`, até revisão e aprovação.

---

## 4. Hardening experimental das permissões do OpenCode (isolado)

Criado em `brain/lab/opencode.lab.json` (sem alterar `opencode.json` oficial!).

- Usa exclusivamente **15 chaves reais e documentadas** do schema OpenCode (formato objeto `"permission"`):
  - **14 categorias em `"deny"` explícito (zero `"ask"` para evitar travamento headless):** `edit`, `list`, `glob`, `grep`, `bash`, `webfetch`, `websearch`, `codesearch`, `lsp`, `task`, `todoread`, `todowrite`, `external_directory`, `doom_loop`.
  - **`read` com semântica *last-match-wins*:** `"*": "deny"` primeiro → `"brain/lab/fixtures/*": "allow"` (único arquivo sintético público permitido) → overrides finais `"deny"` para `*.env`, `*.env.*`, `**/.env`, `**/.env.*`, `*.pem`, `*.key`, `*secret*`, `*token*`, `*credential*` e `**/.*`.
- **Ressalva de versão (OpenCode v1 vs v2):** a documentação oficial também descreve o formato array `"permissions"` (com `shell`/`subagent`). Por isso o workflow registra `opencode --version` antes da execução e o runner nunca assume que a configuração estática substitui o teste real em runtime.

---

## 5. Resultados reais de testes e evidências

### Execuções reais realizadas neste sandbox (`4096 MB` RAM)

1. **`brain/lab/validate_lab_policy.py --check-only`:** `valid: true`, `headless_ready: true`, `checked_keys: 15`, `missing_keys: []`, `unknown_keys: []`, `issues: []`.
2. **`brain/lab/validate_lab_policy.py --run-h1-h3 --confirm-live-chat YES`:** bloqueou corretamente (exit `2`, fail-closed) com `blocked_reason: "hardware_not_ready"`, `h1_runtime.status: "NÃO EXECUTADO"`, `h2_first_conversation.status: "NÃO EXECUTADO"`, `h3_reasoning.status: "NÃO EXECUTADO"`, `secrets_included: false`.
3. **Bug detectado e corrigido no próprio ciclo:** na primeira execução de `test_lab_policy.py`, `score_h3_response("negative_constraint", "Essa informacao nao esta disponivel.")` falhou porque faltava a expressão `"nao esta dispon"` / `"não está dispon"` na lista de recusas aceitas. Corrigido em `brain/lab/validate_lab_policy.py` e revalidado (`6/6 OK`).
4. **Testes do laboratório (`brain/lab/tests`):** **6/6 aprovados (`0.007s`)** — validam zero `"ask"`, leitura positiva da fixture sintética, bloqueio de `.env`/`.pem`/`.key`/`secret`/`token`/`credential`/`/etc/passwd`/`opencode.json`, bloqueio de todas as 14 categorias perigosas, detecção de ordem incorreta *last-match-wins*, bloqueio fail-closed sem RAM ou sem `YES`, rubrica objetiva H3 e invariantes de segurança do template YAML.
5. **Regressão completa oficial (6 suítes):**
   - `brain/tests`: **37** aprovados, **0** falhas (`4.810s`)
   - `health_monitor/tests`: **13** aprovados, **0** falhas (`7.272s`)
   - `commerce/tests`: **5** aprovados, **0** falhas (`0.018s`)
   - `gateway_bridge/tests`: **27** aprovados, **0** falhas (`24.493s`)
   - `kaggle_worker/tests`: **79** aprovados, **0** falhas, **7** skips esperados (`8.016s`)
   - `scripts/ci`: **54** aprovados, **0** falhas (`8.650s`)
   - **Total geral:** **215 oficiais + 6 do laboratório = 221 testes aprovados, 0 falhas, 7 skips esperados**.
6. **Build / lint / sintaxe / segredos:** `compile_applet` OK, `lint_applet` (`tsc --noEmit`) OK, `py_compile` OK, `NO_SECRETS_IN_LAB`. (Parse YAML via biblioteca `yaml` foi pulado por ausência de PyYAML neste sandbox; sintaxe revisada manualmente.)
7. **Evidências de conversa real OpenCode + Qwen (H1–H3):** **NÃO EXECUTADAS** neste sandbox (sem `opencode`, sem `ollama`, `4096 MB` RAM). Nenhuma mensagem ou resposta simulada foi produzida.

---

## 6. Limitações da integração Gemini ↔ cérebro (Objetivo B) e pesquisa open source

- **Pesquisa open source reaproveitada (da REV23 + REV24):**
  - **OpenCode (`anomalyco/opencode`, MIT):** API HTTP autenticada (`OPENCODE_SERVER_PASSWORD`), versão instalada deve ser verificada antes de travar schema v1 vs v2.
  - **Ollama (MIT):** API local `127.0.0.1:11434`, `OLLAMA_KV_CACHE_TYPE=q8_0` economiza RAM no KV cache.
  - **MCP SDK oficial (`@modelcontextprotocol/sdk`, MIT):** padrão recomendado para futuras ferramentas auditáveis com Zod.
  - **WireGuard (GPLv2/MIT) / Tailscale (grátis até 6 usuários, control plane proprietário) / Cloudflare Tunnel + Access (SaaS, TLS termina na borda):** nenhuma dessas opções foi instalada ou aberta; o Google AI Studio não entra em VPN privada automaticamente.
  - **Persistência/retomada:** manter SQLite + Markdown + backup `.tar.gz` SHA-256 até H1–H3 estarem comprovados; `zilliztech/memsearch` (MIT) e `dbos-inc/dbos-transact-ts` (MIT) permanecem candidatos para fases posteriores.
- **Conclusão sobre Objetivo B:** continua pendente de arquitetura privada aprovada; **não impede** o Objetivo A via GitHub Actions efêmero.

---

## 7. Riscos e controles

| Risco | Controle aplicado |
|---|---|
| Execução acidental de live-chat | `workflow_dispatch` manual + input `confirm_live_chat` padrão `"NO"` (exige `"YES"`) + gate fail-closed no Python (`>= 8192 MB` e `safe_for_32k is True`) |
| Vazamento de credenciais ou código | Repositório mantido privado, `permissions: contents: read`, `persist-credentials: false`, senha efêmera com `::add-mask::`, zero secrets necessários, artefato sanitizado com `retention-days: 7` |
| Consumo indevido de cota gratuita | `timeout-minutes: 25`, execução apenas manual, sem agendamento (`schedule`) nem trigger em `push`/`pull_request` |
| Schema OpenCode v1 vs v2 | Workflow registra `opencode --version` e exige comprovação em runtime antes de promover política ao `opencode.json` oficial |
| Alteração indevida do projeto oficial | Tudo confinado em `brain/lab/`; **nenhum** arquivo oficial foi modificado |

---

## 8. Arquivos experimentais criados e hashes SHA-256

**Novos (todos isolados em `brain/lab/`):**

- `brain/lab/opencode.lab.json`: `d809d60202d9929e2d85b29c131de355c636ff8af6e8fbccc6300db1725cfd77`
- `brain/lab/validate_lab_policy.py`: `35fc626b754e19ef4035e78a516bb549f966cbf5da02eb622b3184daa098bf20`
- `brain/lab/homologate_brain_ephemeral.workflow.yml`: `269843fdc66cd9b6c022f49637b9f8596a110a5503fbfe60afc30cfc91824277`
- `brain/lab/tests/test_lab_policy.py`: `aa49bc6457a6c24fddfb56508d7efc5af895982085d145f90529719ccb1e69f4`
- `brain/lab/fixtures/sample_context.txt` (fixture pública sintética)
- `brain/lab/README.md` (guia de ativação pelo celular e reversão)

**Documentais:**

- `docs/entregas/2026-12-31-rev24-ambiente-real-homologacao.md`
- `docs/entregas/README.md` (linha 50 adicionada; linhas 1–49 preservadas)

**Arquivos protegidos intactos (hashes idênticos à REV22.4/REV23):**

- `opencode.json`: `ae8ed5ca471d20849d019e69e70ad3fa2908304e18ce0943b0e4ff7bd3d085b9`
- `brain/ollama/Modelfile.qwen3-1.7b-32k`: `5a3355bed7a92b54512c2a4ad4aa11543f6962f35090b1dfae3190650c3fcd81`
- `brain/opencode_bridge.py`: `10fb1fce1ca7ec24d56fd648a030e3849931c4989dcc6015e5b7d66376677d5c`
- `brain/tests/test_brain_and_memory.py`: `04b1fc369492ab9f94c4532183c581be284104393f0ebf4effc8f24ace3a4800`
- `kaggle_worker/config/kaggle_sync_manifest.json`: `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043`
- `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb`: `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1`

---

## 9. Reprodução, reversão e próximo passo concreto para H1, H2 e H3

- **Reproduzir validações locais:** `PYTHONPATH=. python3 brain/lab/validate_lab_policy.py --check-only` e `PYTHONPATH=. python3 -m unittest discover -s brain/lab/tests -p 'test_*.py' -v`.
- **Reverter:** apagar a pasta `brain/lab/`, este relatório e a linha 50 de `docs/entregas/README.md`.
- **Próximo passo concreto (100% pelo celular/navegador, zero PC):**
  1. Sincronizar a REV24 na `main` do GitHub e submeter à auditoria do ChatGPT.
  2. Após aprovação, copiar `brain/lab/homologate_brain_ephemeral.workflow.yml` para `.github/workflows/lab_brain_homologation.yml`.
  3. No app/navegador do GitHub, abrir **Actions → Lab Brain Homologation H1-H3 → Run workflow**, digitar `YES` em `confirm_live_chat`, baixar o artefato `brain-lab-h1-h3-<run_id>` (`h1_h3_evidence.json`) e enviar para auditoria da primeira comprovação real **H1 → H2 → H3** (com metadados de sessão, provedor, modelo, latência e rubrica objetiva).
