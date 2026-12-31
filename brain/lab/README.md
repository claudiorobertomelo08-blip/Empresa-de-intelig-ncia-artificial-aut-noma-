# Laboratório Isolado REV24 — Homologação H1–H3 sem PC Pessoal

Esta pasta contém artefatos **experimentais e isolados**. Nada aqui altera o `opencode.json` oficial, o manifesto/notebook Kaggle, o `brain/opencode_bridge.py` ou os workflows ativos em `.github/workflows/`.

## Arquivos

- `opencode.lab.json`: perfil experimental de menor privilégio para operação headless (`bash`, `edit`, `list`, `glob`, `grep`, `webfetch`, `websearch`, `codesearch`, `lsp`, `task`, `todoread`, `todowrite`, `external_directory`, `doom_loop` em `"deny"`; `read` liberado **apenas** em `brain/lab/fixtures/*`, com padrões de segredos `.env`/`.pem`/`.key`/`secret`/`token`/`credential` negados por último — regra *last-match-wins*).
- `fixtures/sample_context.txt`: arquivo sintético público para teste positivo de leitura.
- `validate_lab_policy.py`: valida a política experimental e, somente com `--run-h1-h3 --confirm-live-chat YES` e RAM `>= 8192 MB`, executa H1 → H2 → H3 em loopback (`127.0.0.1`) com evidência JSON sanitizada.
- `homologate_brain_ephemeral.workflow.yml`: modelo de workflow manual para **GitHub Actions `ubuntu-latest` (4 vCPU, 16 GB RAM, 14 GB SSD)** — acionável diretamente pelo navegador do celular, sem PC pessoal e sem custos dentro da cota gratuita.
- `tests/test_lab_policy.py`: testes positivos, negativos e de segurança do laboratório.

## Como executar pelo celular (zero PC necessário)

1. Após revisar e aprovar na auditoria, copie `brain/lab/homologate_brain_ephemeral.workflow.yml` para `.github/workflows/lab_brain_homologation.yml`.
2. No app ou navegador do GitHub, abra **Actions → Lab Brain Homologation H1-H3 → Run workflow**.
3. Digite `YES` em `confirm_live_chat` e execute. Ao terminar (~5–15 min), baixe o artefato `brain-lab-h1-h3-<run_id>` (retido por 7 dias) e compartilhe `h1_h3_evidence.json` para auditoria.

## Nota de compatibilidade de versão

A configuração usa o formato objeto `"permission"` compatível com o `opencode.json` oficial atual. Como o OpenCode v2 também documenta o formato array `"permissions"` (com `shell`/`subagent`), o workflow captura `opencode --version` antes da execução para confirmar a versão real instalada e validar o enforcement em runtime.

## Reversão

Basta remover a pasta `brain/lab/` (e, se tiver sido copiado, o arquivo `.github/workflows/lab_brain_homologation.yml`).
