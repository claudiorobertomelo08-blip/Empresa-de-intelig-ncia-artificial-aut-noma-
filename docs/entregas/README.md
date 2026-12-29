# Índice de Entregas — Empresa Digital Autônoma

Esta pasta armazena registros técnicos permanentes de cada entrega concluída, em ordem cronológica e com evidências verificáveis. Nenhum arquivo de entrega contém tokens, senhas, Secrets ou valores sensíveis.

## Convenção de nomes

- Cada nova entrega deve usar um **arquivo próprio** com nome descritivo em `kebab-case` (por exemplo: `kaggle-sync-automation.md`).
- **Nunca sobrescreva** relatórios de entregas anteriores: atualizações posteriores de uma mesma frente devem criar um novo arquivo com sufixo de revisão ou data (`YYYY-MM-DD-<tema>.md`).

## Estrutura mínima recomendada

1. Identificação (data, repositório, branch, commit de referência).
2. Diagnóstico / objetivo.
3. Solução implementada e arquivos criados/modificados (com SHA-256).
4. Resultados reais de testes locais/simulados (separados de execuções remotas reais).
5. Limitações concretas e próximo passo objetivo.

## Entregas registradas

| Entrega | Arquivo | Status real |
|---|---|---|
| Automação idempotente da sincronização do notebook Kaggle (`--no-run`, sem inputs manuais) | [`kaggle-sync-automation.md`](./kaggle-sync-automation.md) | Código e testes locais concluídos; push real `--no-run` confirmado posteriormente no Run `52530659386` (`47e97086043098a070dc6c27fdbfb17e8e40f826`). |
| Homologação técnica do Kaggle Worker (auditoria, 6 correções, 8 testes independentes e workflow automático offline) | [`kaggle-worker-homologacao.md`](./kaggle-worker-homologacao.md) | Testes locais: `passed_with_pending` (4 aprovados, 4 com pendência externa, 0 falhas); regressão local aprovada (`scripts/ci`: 39, `gateway_bridge`: 27, `kaggle_worker`: 56 / 6 skipped); **CI remoto Run `52534189472` (`5cc52a91`): `failure` por ausência de `tsx`** (corrigido na rev2). |
| Revisão 2 — Correção do workflow de homologação (`setup-node` 22, `npm install --no-package-lock`, `tsx` no `PATH` e etapas separadas) | [`2026-12-29-kaggle-worker-homologacao-rev2.md`](./2026-12-29-kaggle-worker-homologacao-rev2.md) | Testes locais aprovados; **CI remoto Run `52535274747` (`0fe87217`): `failure` por `ERESOLVE` (`vite@8.4.6` vs `esbuild@^0.25.0`)** (resolvido na rev3). |
| Revisão 3 — Resolução do `ERESOLVE` no runner descartável (`--legacy-peer-deps`, sem `--force`, sem alterar `package.json`/lockfile) | [`2026-12-29-kaggle-worker-homologacao-rev3.md`](./2026-12-29-kaggle-worker-homologacao-rev3.md) | **CI remoto oficial aprovado:** Run [`52536058476`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52536058476) (`fed7c8f6ab910ada1ca90f8ea7fc596c9c8a1867`) = **`SUCCESS`** (`scripts/ci`: 39, `gateway_bridge`: 27, `kaggle_worker`: 56 / 6 skipped; artefato `18150756667`). |
| Revisão 4 — Fechamento do Run `52536058476`, workflow automático H2/H3/H4 (`requirements.lock` real, Xvfb/Chromium reais, Agent S3 HTTPS local controlado) e plano H1 (Kaggle GPU) | [`2026-12-29-kaggle-worker-homologacao-rev4.md`](./2026-12-29-kaggle-worker-homologacao-rev4.md) | **CI oficial (`04271040`):** Run `52537729160` = `SUCCESS`; Run `52537729173` = **H2 `success`**, **H3 `success`**, **H4 `failure`** (artefato `18152745032`). |
| Revisão 5 — Correção do protocolo real H4 (`gui-agents==0.3.2`: `agent.click`/`agent.done` + grounding), bloqueio de saída global no Kaggle e status de `requirements.lock` | [`2026-12-29-kaggle-worker-homologacao-rev5.md`](./2026-12-29-kaggle-worker-homologacao-rev5.md) | **CI oficial (`9941f173`):** Run [`52540736459`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52540736459) = **`success`**; Run [`52540736493`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52540736493) = **H2 `success`**, **H3 `success`**, **H4 `failure`** (apenas isolamento TLS de `res_untrusted`; protocolo Agent S3 exercitado com sucesso; artefato `18152738076`, `245812` B). |
| Revisão 6 — Isolamento TLS de `res_untrusted` em H4 e workflow manual PR-only para promover `requirements.lock` exato | [`2026-12-29-kaggle-worker-homologacao-rev6.md`](./2026-12-29-kaggle-worker-homologacao-rev6.md) | **CI oficial (`b874f6e9`):** Run [`52542285632`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52542285632) = **`success`** (offline geral, artefato `18154075736`); Run [`52542285653`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52542285653) = **`success`** (**H2 `success`**, **H3 `success`**, **H4 `success`**, artefato `18153926102`). |
| Revisão 7 — Auditoria final pós-aprovação H2/H3/H4 (`b874f6e9`), correção de `actions: read` em `promote_requirements_lock.yml` e diagnóstico de promoção do lockfile | [`2026-12-29-kaggle-worker-homologacao-rev7.md`](./2026-12-29-kaggle-worker-homologacao-rev7.md) | **CI oficial (`4985650`):** Run [`52544521113`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52544521113) = **`success`** (etapas 1–13, artefato `18153629591`, `10462` B); H2/H3/H4 preservados no Run `52542285653`. |
| Revisão 8 — Confirmação oficial de `4985650` (Run `52544521113`) e diagnóstico comprovado de bloqueio de disparo remoto (`HTTP 401`) | [`2026-12-29-kaggle-worker-homologacao-rev8.md`](./2026-12-29-kaggle-worker-homologacao-rev8.md) | Nenhum código alterado (aprovados preservados); `POST .../dispatches` em `promote_requirements_lock.yml` retornou `HTTP 401` (zero tokens/credenciais neste ambiente); `requirements.lock` ausente na `main` (`HTTP 404`, `0` PRs); **Kaggle Internet/GPU bloqueados** (`enable_internet: false`, sem execução remota). |
