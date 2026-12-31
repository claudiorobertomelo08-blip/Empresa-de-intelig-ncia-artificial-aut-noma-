# Revisão 19 — Fechamento do GX IA Health Monitor (Estado de Sessão, Confirmação Real de Renderização e Badge Mobile)

## 1. Identificação e baseline

- **Data:** 2026-12-30
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch de referência:** `main`
- **Baseline REV18:** `231478a54084374212a4d7b6ac6a2dcc85a71f03` (CI Run `52765764292` — `SUCCESS`)
- **Relatório anterior:** `docs/entregas/2026-12-30-rev18-health-monitor-e-plano-h1-h6.md`
- **Escopo:** fechar as lacunas da auditoria REV18 no **GX IA Health Monitor** (Frentes A, B, C e D), sem alterar `opencode.json`, manifesto ou notebook Kaggle.

---

## 2. Arquitetura escolhida para preservar estado (Frente A)

Em vez de duplicar regras de negócio Python em TypeScript ou adicionar banco de dados, `server.ts` agora gerencia um único worker Python sob demanda em memória (`python3 -m health_monitor.cli serve`) por sessão do servidor:

- **Comunicação:** JSON-lines estrito via `stdin`/`stdout` (zero sockets de rede, zero threads de fundo, zero timers, zero polling, zero escrita em disco).
- **Segurança:** `shell: false`, ambiente sanitizado (`buildSanitizedChildEnv({})`), fila sequencial serializada para evitar race conditions entre chamadas HTTP concorrentes, limites de tamanho (`262 KB` por linha de entrada / `2 MB` de buffer de saída), timeout por requisição (`12 s`) e encerramento limpo em `SIGTERM`/`SIGINT`.
- **Estado preservado em memória durante a vida do servidor:** incidentes ativos, fingerprints de deduplicação, `occurrence_count` (sincronizado no inbox via `sync_duplicate`), estado e cooldown dos Circuit Breakers, decisões de fallback, eventos de recuperação, falhas de entrega e `SanitizedAuditLedger`.
- **Compatibilidade mantida:** comandos avulsos `health_monitor.cli status` e `evaluate` continuam disponíveis para uso CLI.

---

## 3. Ciclo real de 5 estados e confirmação na interface (Frente B)

Os 5 estados foram separados explicitamente em `health_monitor/models.py`, `health_monitor/monitor.py`, `server.ts` e `src/components/HealthMonitorSection.tsx`:

1. **`event_generated`:** evento criado pelo motor `GXHealthMonitor`.
2. **`received_by_inbox`:** aceito no `SovereignPanelInbox` com `receipt_id` único (falhas via `_SimulatedFailingSink` ou erro real ficam em `delivery_failed` com `inbox_received: false`, `notification_delivered: false`).
3. **`delivered_to_ui`:** atribuído automaticamente quando `GET /api/health-monitor/overview` responde a um administrador autenticado — **não** marca `rendered_in_ui` nem `notification_delivered`.
4. **`rendered_in_ui`:** atribuído **apenas** quando `POST /api/health-monitor/confirm-rendered` recebe `{ alert_id, receipt_id }` correspondentes ao registro no servidor (rejeita `receipt_id` divergente, alertas ainda não entregues à UI e alertas com `delivery_failed`). Na interface React (`HealthMonitorSection.tsx`), um `useEffect` pós-commit verifica a presença real no DOM de `[data-health-alert-id][data-receipt-id]` (usando `CSS.escape`) antes de enviar a confirmação — mantendo `acknowledged: false`.
5. **`acknowledged`:** atribuído apenas quando o fundador clica em **Dar ciência** (`POST /api/health-monitor/acknowledge`), preservando os timestamps `delivered_to_ui_at_epoch` e `rendered_in_ui_at_epoch`.

**Validação em navegador real (Chromium headless via `playwright-core`):** após localizar `chrome-headless-shell` (`chromium_headless_shell-1247`) e `playwright-core` em `/usr/local/share/bun-global/node_modules/playwright-core`, o fluxo completo foi executado em navegador real servindo o build de produção (`dist/` + `tsx server.ts` + worker `health_monitor.cli serve`). Esse teste real detectou e motivou **duas melhorias aplicadas e revalidadas no mesmo ciclo**:
- o botão **Simular falha de entrega** passou a usar `provider_id: 'delivery_fail_sim'` para não recuperar implicitamente os incidentes simulados de `external_llm_sim` no componente `gateway`;
- os cards de alerta passaram a expor `data-acknowledged="true|false"` para distinguir explicitamente ciência do fundador em alertas `delivery_failed` sem apagar o status honesto de falha de entrega.

Resultados comprovados no Chromium headless (desktop `1280×800` e mobile `390×844`):
- **Passo 1 (`Simular indisponibilidade`):** 3 alertas gerados (`availability`, `latency`, `error_rate`), confirmação automática do navegador via `POST /api/health-monitor/confirm-rendered` (`200`, `count: 3`, `rejected: []`), todos em `rendered_in_ui` (`acknowledged=false`), badge desktop `Saúde (3)`.
- **Passo 2 (deduplicação):** 2º clique manteve os mesmos 3 cards com `ocorrências=2`.
- **Passo 3 (viewport mobile `390×844`):** badge mobile exibiu `Saúde (3)`, idêntico ao desktop.
- **Passo 4 (`Simular cota/custo/qualidade`):** 3 novas dimensões distintas adicionadas (total `6`, todos `rendered_in_ui`), badge mobile `Saúde (6)`.
- **Passo 5 (`Simular falha de entrega`):** 7 cards totais sem limpar os 6 anteriores; falha permaneceu `delivery_failed` (`inbox_received=false`, `rendered_in_ui=false`, `notification_delivered=false`), badge mobile `Saúde (7)`.
- **Passo 6a (`Dar ciência` em `rendered_in_ui`):** card mudou para `acknowledged` e badge caiu de `7` para `6`.
- **Passo 6b (`Dar ciência` em `delivery_failed`):** status `delivery_failed` preservado, `data-acknowledged="true"` e badge caiu de `6` para `5`.
- **Passo 7 (sem loop):** contagem de `confirm-rendered` permaneceu estável (`2` chamadas totais).
- **Passo 8 (`Simular recuperação`):** 3 cards de recuperação gerados e confirmados como `rendered_in_ui`, badge final desktop e mobile `Saúde (8)`.
- **Erros no navegador:** `CONSOLE_ERRORS: 0`, `PAGE_ERRORS: 0`.

---

## 4. Navegação mobile (Frente D)

Em `src/App.tsx`, a barra de navegação mobile passou a exibir o mesmo contador de avisos não reconhecidos da navegação desktop (`Saúde (N)` quando `healthUnackCount > 0`), mantendo legibilidade e consistência entre desktop e mobile. Em `HealthMonitorSection.tsx`, foi adicionado também o botão **Simular recuperação** para exercitar o ciclo completo manualmente e a exibição de `ocorrências=N` e do rótulo textual exato de cada estágio.

---

## 5. Evidências de testes de integração HTTP, deduplicação e segurança (Frente C)

Nova suíte `health_monitor/tests/test_health_monitor_integration.py` (executada contra processo real `tsx server.ts` em porta efêmera `127.0.0.1` com `CONSOLE_ADMIN_PASSWORD`, `KW_GATEWAY_WORKER_TOKEN` e `OPENCODE_GATEWAY_TOKEN` aleatórios):

- **Autenticação, CSRF e separação de papéis (`test_auth_csrf_and_role_separation`):** `OK`
  - Sem autenticação → `401` em todas as 4 rotas (`/overview`, `/evaluate`, `/confirm-rendered`, `/acknowledge`).
  - `WORKER_TOKEN` e `OPENCODE_TOKEN` → `403 forbidden_role` em todas as 4 rotas.
  - Mutações `POST` sem `X-Requested-With: eda-console` → `403 csrf_rejected`.
- **Ciclo completo com estado entre chamadas HTTP (`test_full_stateful_lifecycle_dedup_recovery_recurrence_and_render_ack`):** `OK`
  - 1ª avaliação gera 1 alerta em `received_by_inbox` (`rendered_in_ui=False`, `notification_delivered=False`).
  - 2ª avaliação do mesmo incidente incrementa `occurrence_count` para `2` sem duplicar alerta.
  - 3ª avaliação com latência + cota crítica incrementa latência para `3` e emite novo alerta de cota (`active_incidents_count=2`), abrindo Circuit Breaker (`open`).
  - Avaliação com `simulate_delivery_failure=true` grava `delivery_failed` (`inbox_received=False`, `rendered_in_ui=False`, `notification_delivered=False`, `all_inbox_received=False`, `all_notifications_delivered=False`).
  - `GET /api/health-monitor/overview` move alertas válidos para `delivered_to_ui`, mantendo `rendered_in_ui=False` e `render_pending_count >= 2` até confirmação.
  - `POST /confirm-rendered` com `receipt_id` inválido ou alerta `delivery_failed` é rejeitado (`confirmed_count=0`, `rejected=2`) e mantém o alerta pendente.
  - `POST /confirm-rendered` válido move para `rendered_in_ui` (`notification_delivered=True`, `acknowledged=False`).
  - `POST /acknowledge` registra `acknowledged` preservando timestamps de entrega à UI e renderização.
  - Recuperação antes do cooldown (`1020 → 1040`) encerra incidentes anteriores e leva Circuit Breaker a `half_open`; após cooldown (`1150`) fecha para `closed`.
  - Reincidência (`1200`) gera novo alerta (`occurrence_count=1`, novo `alert_id`).
  - `Audit Ledger` contém `alert_received_by_inbox`, `alert_deduplicated`, `alert_delivery_failed`, `alert_delivered_to_ui`, `alert_rendered_in_ui`, `alert_acknowledged` e `incident_recovered`.
- **Contratos de UI (`test_ui_contracts_render_confirmation_and_mobile_badge`):** `OK`
  - `HealthMonitorSection.tsx` contém `/api/health-monitor/confirm-rendered`, `data-health-alert-id`, `data-receipt-id` e `listContainerRef`.
  - `src/App.tsx` contém a expressão do contador nas duas barras de navegação (desktop e mobile).

---

## 6. Resultados de lint, build e regressões

- `health_monitor/tests`: **13 OK** (10 unitários + 3 integração HTTP real)
- `brain/tests`: **17 OK**
- `commerce/tests`: **5 OK**
- `gateway_bridge/tests`: **27 OK**
- `kaggle_worker/tests`: **78 OK (`skipped=7`)**
- `scripts/ci`: **54 OK**
- **Total Python:** **194 testes aprovados, 0 falhas (`7 skipped` esperados)**
- `python3 -m kaggle_worker.homologation`: **`4 passed / 4 passed_with_pending / 0 failed`**
- `compile_applet` (`vite build`): **Build succeeded**
- `lint_applet` (`tsc --noEmit`): **Linting completed successfully**
- `py_compile`: **`PY_COMPILE_OK`**
- `bash -n`: **`BASH_OK`**
- Varredura de segredos: **`NO_SECRETS`**

---

## 7. Hashes SHA-256

| Arquivo | Status | SHA-256 |
|---|---|---|
| `health_monitor/__init__.py` | preservado | `b24763953fd7be3d938a8c8ce16e7a984ea011e55ef9b34fb17a3657aa426ed0` |
| `health_monitor/models.py` | modificado | `c4f80161194b7fd029ac420cc882e225f9b7df0ce41e0b73d49cdc1bb96780d1` |
| `health_monitor/monitor.py` | modificado | `810ad9c8a1e6c95e0ca8fc22580a6569b813e291419fe387f18b21a46f8543c3` |
| `health_monitor/cli.py` | modificado | `98d51bdac3849c6f5be9e177c2bb390bee0ed60cfd6675ec7c271f4242713bb5` |
| `health_monitor/tests/test_health_monitor.py` | modificado | `113363ab240a04e912c4340bb5bdad8d13801b5e90656f194bdeba9a3ec2f266` |
| `health_monitor/tests/test_health_monitor_integration.py` | criado | `39d73b4860da698a64720e12b6708d2a5d852ef470bec4e1e2d9f2269da00d1a` |
| `server.ts` | modificado | `84cbed08fa47cbadf2017aa135cd27f4cdd45849a1afd6f1e7ab846bdb9ee497` |
| `src/App.tsx` | modificado | `8fa3b18d729fab9eb3a04a3f42a13bf30cdd97bc22e458a60f01823d2e5c0059` |
| `src/components/HealthMonitorSection.tsx` | modificado | `7bb8a8af39921e0a2ce1a229eff5652df8242052bfc61911e1e22d4c16ce6315` |
| `opencode.json` | **intocado** | `ae8ed5ca471d20849d019e69e70ad3fa2908304e18ce0943b0e4ff7bd3d085b9` |
| `kaggle_worker/config/kaggle_sync_manifest.json` | **intocado** | `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043` |
| `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` | **intocado** | `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1` |

---

## 8. Limites preservados e pendências

- Estritamente sob demanda (zero polling contínuo, zero monitoramento autônomo em background, zero push/notificações externas, zero persistência durável, zero troca automática real de provedor, zero custos externos, zero publicação/ações comerciais).
- `opencode.json`, manifesto e notebook Kaggle preservados sem alteração; sem `--live-chat`, sem execução remota Kaggle, `enable_internet: false`, `enable_gpu: false`, `--no-run`.
- Nenhum commit, push, merge, aprovação de PR ou publicação executado.
- Pendência objetiva externa: sincronização manual pelo fundador para acionar o CI no GitHub Actions. (A verificação E2E em navegador Chromium headless foi concluída localmente neste ciclo com `0` erros de console/página.)
