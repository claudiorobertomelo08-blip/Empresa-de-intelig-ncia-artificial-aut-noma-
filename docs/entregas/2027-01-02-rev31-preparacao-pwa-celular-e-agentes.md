# Entrega REV31 (Preparação) — Chat Mobile PWA para Android e Arquitetura Inicial de Funcionários Digitais

## 1. Identificação

- **Data:** 2027-01-02
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Commit base sincronizado:** `ee408fc4c73f4801d8e4ef1083ace5a3b0566d3b` (REV29)
- **Notebook Kaggle oficial preservado:** `claudiorobertomelo/eda-kaggle-worker-live-demo` (ID numérico `155766090`, alias histórico `notebook47bff6217d`, privado)
- **Status real:** **Preparação concluída localmente (PWA + backend autenticado + blueprint de agentes).** Acesso remoto 24/7 pelo celular do fundador permanece **aguardando decisão humana** (nenhum serviço pago alugado, nenhuma URL pública criada e nenhuma exposição direta do Gateway).

---

## 2. Objetivo

O fundador opera principalmente por **celular Android**, sem PC pessoal. Esta preparação entrega:

1. Uma interface de chat mobile-first em português simples, instalável como **PWA (Progressive Web App)** no Android.
2. Rotas autenticadas (`/api/brain-chat/*`) protegidas por sessão administrativa (`requireAdmin`) e sem respostas simuladas.
3. Um comparativo honesto de opções gratuitas e de baixo custo para manter o acesso remoto privado sempre disponível no celular.
4. A arquitetura inicial e evolutiva de **funcionários digitais especializados** (`blueprint_only`, sem ativar departamentos completos antes da hora).

---

## 3. O que foi construído (arquivos e SHA-256)

| Arquivo | Função | SHA-256 |
|---|---|---|
| `src/components/BrainChatView.tsx` | Chat mobile-first em português com modos (`Conversa`, `Planejamento`, `Proposta`), estados claros (`Cérebro online`, `Sessão Kaggle em execução`, `Aguardando sessão ativa`, `Indisponível no momento`, `Trabalhando...`, `Respondeu`, `Salva para retomada`, `Falha`), retomada de histórico salvo, confirmação antes de limpar e alvos de toque ≥ 44 px. | `a564d29a7981abb5ee78958dd24ee6ee10b5a133ed98977ba77abff013af1c9a` |
| `src/components/PWAInstallButton.tsx` | Captura `beforeinstallprompt` no Chrome/Android e exibe passo a passo manual claro para Android/Safari quando o navegador não dispara instalação automática. | `b06f0ba00b3389dc27eb6490682756a2789e66b468e7aa834c128400e74dfd20` |
| `src/components/OfflineIndicator.tsx` | Avisa com clareza quando o aparelho está sem internet, mantendo a interface acessível. | `db53dd12fc66f5d6e1b980f84c114e8022a229d2a0d2457811352face29fb012` |
| `src/App.tsx` | Adiciona a aba principal **Chat** (padrão de abertura), ajusta o cabeçalho compacto no celular e garante botões de navegação mobile com altura mínima de 44 px. | `2873e5b2b5930f45322078b93fa3e295b468c6dabdf1150263602b8f6d777b58` |
| `server.ts` | Rotas autenticadas `GET /api/brain-chat/status`, `GET /api/brain-chat/messages`, `POST /api/brain-chat/send`, `POST /api/brain-chat/clear` (`requireAdmin`, bloqueio de tokens/senhas, persistência `0o600` em `.runtime/brain_chat_state.json`, fila privada `.runtime/brain_chat_inbox.jsonl` quando offline, zero resposta fictícia) e correção do erro `.splitlines?.()` em `probeBrainChatAvailability()`. | `6e256db282bb49e58b8d6d229205aec3372d09c601a346647ddf6e76385f852d` |
| `vite.config.ts` | Integração `vite-plugin-pwa` com `manifest.webmanifest`, `display: 'standalone'`, `lang: 'pt-BR'`, `start_url: '/'`, `NetworkOnly` para `/api/*` e `devOptions.enabled: true`. | `d3e0e62d10f738ee0b69bc219ad338a957c142821d747f824192af7a3858c797` |
| `tsconfig.json` | Adiciona tipos `vite-plugin-pwa/client`. | `01a54f95b49f1c648548c6981076e6d100a542bf420a5c08cd9244db91adddd6` |
| `index.html` | Adiciona `viewport-fit=cover`, `theme-color: #0f4c5c`, `apple-touch-icon` e metadados mobile PWA. | `8f0ba690c1e97b0f89f70d09ccb5f7eccf34a1fcdbd22a33202c683e461fe5d7` |
| `public/icon.svg` | Ícone vetorial principal da marca (`EDA Cérebro`). | `f35fe623605d51a55bd2948ac2ecf27b81e48ffe8d37bdeb529914e8b46fc911` |
| `public/pwa-192x192.png` | Ícone PNG 192×192 (`purpose: any`). | `ccde2fe5fe3644bef1c91c57d1b409ff8907392f2378c8ce986561ba286b98fa` |
| `public/pwa-512x512.png` | Ícone PNG 512×512 (`purpose: any`). | `04f324adf3701346d3732c762031e536b76d727273f7dc5ec302cc93110cbbe9` |
| `public/pwa-maskable-512x512.png` | Ícone PNG 512×512 (`purpose: maskable`, margem de segurança para ícones adaptativos do Android). | `49805e307a1ecd00c3edec08e26c8e532c4ee5aa5b927e54b53e66036d9e1d80` |
| `public/apple-touch-icon.png` | Ícone PNG 180×180 para atalho em tela inicial. | `88cb381c3408bbc42af2bc57c5a06c809573945292503948c944bb1df68a579a` |
| `kaggle_brain/agents_blueprint.py` | Contratos `AgentRoleSpec`, 5 papéis iniciais (`blueprint_only`) e `DigitalEmployeeQueue` (prioridades, idempotência, checkpoint, retomada, escalonamento sem chamada paga automática e `learnings_ledger.jsonl`). | `561d5fffabed65cfb68e2c54f0047eb23bdffc7efcdee17d58d4e9a027c40b04` |

---

## 4. Segurança e privacidade aplicadas

- **Autenticação obrigatória:** todas as rotas `/api/brain-chat/*` exigem sessão administrativa (`requireAdmin`) e cabeçalho anti-CSRF `X-Requested-With: eda-console`, isoladas das credenciais do Worker.
- **Token apenas em memória:** o token de sessão não é gravado em `localStorage` ou `sessionStorage`.
- **Bloqueio de segredos no chat:** mensagens que parecem conter tokens, senhas ou chaves são recusadas antes de ir ao histórico ou à fila privada.
- **Sem cache de API no service worker:** chamadas `/api/*` usam estratégia `NetworkOnly`, evitando vazar mensagens ou sessões no cache do navegador.
- **Sem respostas inventadas:** quando o cérebro está desligado ou em sessão batch do Kaggle, a interface informa isso honestamente e salva a mensagem na fila privada (`0o600`).

---

## 5. Verificação local real

- **`npm run build` (`compile_applet`):** aprovado.
- **`tsc --noEmit` (`lint_applet`):** aprovado (0 erros).
- **Artefatos PWA gerados em `dist/`:** `manifest.webmanifest`, `sw.js`, `icon.svg`, `pwa-192x192.png`, `pwa-512x512.png`, `pwa-maskable-512x512.png`, `apple-touch-icon.png`.
- **`bun audit`:** 5 avisos transitivos apenas de tempo de build (`glob@11.1.0` e `minimatch` dentro de `vite-plugin-pwa > workbox-build`, 4 moderados e 1 baixo; zero dependência adicionada em runtime).
- **Suíte Python de agentes (`test_rev30_consolidation.py`):** aprovada (prioridade `critical > high > normal > low`, modo restrito por papel, idempotência, checkpoint/retomada, escalonamento com `paid_escalation_executed=False` e registro no ledger).

---

## 6. Opções honestas para manter o cérebro acessível no Android (sem contratar nada ainda)

O **Kaggle** é excelente para testes, validação e execuções em lote (batch), mas **não é um servidor sempre ligado (always-on)**: sessões têm limite de tempo, encerram quando terminam e não oferecem endpoint HTTPS permanente sem abrir túnel externo.

| Opção | Custo estimado | Prós | Limitações / riscos | Indicação |
|---|---|---|---|---|
| **A. Manter Kaggle (batch) + Fila privada (atual)** | **R$ 0** | Já funciona, 32 GB RAM, privado, zero servidor para manter. | Não responde instantaneamente 24/7; depende de disparar/acompanhar sessão. | **Fase atual (homologação).** |
| **B. Oracle Cloud Always Free (ARM Ampere 24 GB) ou mini-VPS + Tailscale privado** | **R$ 0** (Oracle Free, sujeito a vaga/cartão) ou **~US$ 5–12/mês** (VPS 4–8 GB) | Servidor ligado 24/7; Tailscale cria rede privada criptografada entre seu Android e o servidor **sem abrir porta pública na internet**. | Oracle Free exige cadastro com cartão para verificação e disponibilidade regional; VPS barata roda bem `qwen2.5:1.5b`/`qwen3-1.7b` (CPU lenta para modelos maiores). | **Melhor custo-benefício para chat 24/7 no Android.** |
| **C. Cloudflare Tunnel + Cloudflare Access (Zero Trust Free)** | **R$ 0** (até 50 usuários) | Permite abrir o PWA em HTTPS direto no Chrome do Android com autenticação por e-mail/PIN antes de chegar ao servidor. | Precisa de um host sempre ligado atrás do túnel (não resolve sozinho o limite batch do Kaggle). | **Ótimo complemento para acesso HTTPS privado no celular.** |
| **D. Fly.io / Render / Railway (sob demanda)** | **Grátis limitado a ~US$ 5–15/mês** | Deploy simples a partir do GitHub com HTTPS pronto. | Planos gratuitos hibernam ou têm pouca RAM para Ollama local; rodar modelo local exige RAM dedicada. | **Bom para hospedar só a interface PWA + Gateway + fila**, deixando inferência pesada em worker separado. |

> **Recomendação honesta (pendente de aprovação):** para o fundador usar pelo Android com segurança e gasto mínimo, o caminho mais limpo é separar **interface PWA + Gateway + fila** (host leve com HTTPS privado via Cloudflare Access ou Tailscale) do **motor de IA** (Kaggle batch para testes pesados agora; mini-VPS/Oracle Free ou GPU sob demanda depois).

---

## 7. Arquitetura inicial de Funcionários Digitais (Fase 3 — proposta evolutiva)

Todos os 5 papéis em `kaggle_brain/agents_blueprint.py` estão em **`blueprint_only`** e **`can_execute_actions=False`**:

1. **Coordenador Central (`coordenador_central`):** recebe pedidos do fundador, divide em tarefas menores e acompanha estado. Escala em risco jurídico/financeiro, contradição ou 2 falhas.
2. **Especialista em Pesquisa (`especialista_pesquisa`):** coleta/resume referências verificáveis usando memória `operational`. Escala se precisar de fonte paga ou não verificável.
3. **Especialista em Planejamento (`especialista_planejamento`):** transforma metas em planos por etapas com riscos e critérios. Escala em decisões de custo/infraestrutura.
4. **Auditor de Qualidade e Segurança (`auditor_qualidade_seguranca`):** revisa saídas contra rubricas, privacidade e menor privilégio. Escala em risco de vazamento ou falha crítica.
5. **Operador de Missões (`operador_missoes_gateway`):** único papel que prepara `execution_proposal` para o Gateway/Worker; qualquer ação mutável externa continua exigindo aprovação humana (`W05`/`W06`/`W07`).

**Etapas open source recomendadas (quando aprovado):**
- **Etapa 1 (atual):** fila local JSONL com prioridades, checkpoints, retomada e ledger (`learnings_ledger.jsonl`).
- **Etapa 2:** persistir fila e ledger no mesmo SQLite do Gateway (ou PostgreSQL/DBOS no futuro) para múltiplos workers.
- **Etapa 3:** integrar roteamento leve para modelos locais especializados (`qwen2.5:1.5b` rápido para triagem/JSON; `qwen3-1.7b` ou `qwen3:4b` com GPU para planejamento).
- **Etapa 4:** painel de aprovação humana no PWA para itens `escalated_pending_approval` (nunca disparar API paga automaticamente).

---

## 8. O que falta para o fundador conversar em tempo real pelo Android

1. Decidir onde hospedar o servidor sempre ligado (ex.: Oracle Free, VPS de baixo custo ou manter Kaggle batch por enquanto).
2. Configurar uma rede/acesso privado (Tailscale ou Cloudflare Access) para abrir o PWA em HTTPS fora do AI Studio.
3. Definir `CONSOLE_ADMIN_PASSWORD` no servidor privado (separada das chaves do Worker/OpenCode).
4. Instalar o ícone **"EDA Cérebro"** na tela inicial do Chrome no Android e autenticar com sua senha administrativa.

---

## 9. Itens que dependem de decisão humana

- Escolha e eventual contratação de servidor sempre ligado (R$ 0 Oracle Free vs VPS paga vs manter Kaggle batch).
- Criação de conta/configuração de Tailscale ou Cloudflare Access para acesso HTTPS privado no celular.
- Aprovação para avançar os funcionários digitais de `blueprint_only` para execução assistida controlada.
- Sincronização manual deste conjunto de arquivos para o GitHub.

---

## 10. Limitações e próximo passo objetivo

- O PWA está pronto e compilado localmente, mas ainda não foi aberto em um dispositivo Android real via HTTPS privado externo (por proibição de publicar URL pública ou alugar servidor sem autorização).
- Enquanto o cérebro estiver rodando apenas em sessões batch do Kaggle, mensagens enviadas pelo chat ficam salvas na fila privada (`0o600`) sem inventar resposta.
- **Próximo passo objetivo:** concluir a leitura da execução real REV30 (Versão 9 no Kaggle `155766090`), sincronizar os arquivos no GitHub e o fundador escolher a opção de hospedagem privada da Seção 6.
