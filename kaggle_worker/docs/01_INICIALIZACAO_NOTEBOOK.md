# 01. Inicialização do notebook-base no Kaggle

> Este guia descreve o procedimento **futuro**. Nenhuma instalação ou execução foi realizada nesta etapa.

## Pré-requisitos antes da primeira execução

1. Confirmar com o fundador os detalhes finais dos Testes 17–20 (endpoints do gateway e modelos).
2. Gerar e validar `requirements.lock` com hashes em ambiente Linux compatível (`scripts/generate_lock.sh` e `scripts/verify_lock.sh`).
3. Preencher os placeholders não secretos em `config/worker.config.json`.
4. Cadastrar apenas os Secrets necessários no painel **Kaggle Secrets** (ver `04_SECRETS_FUTUROS.md`).

## Ordem das células em `notebooks/kaggle_worker_base.ipynb`

| Etapa | Finalidade | Comportamento padrão (`SAFE_PREP_MODE=True`) |
| --- | --- | --- |
| 0 | Flags de controle e paths | Mantém instalações, rede e smoke desabilitados |
| 1 | Preflight do ambiente | Somente leitura do ambiente local |
| 2 | Dependências de sistema (APT) | Não instala (`RUN_SYSTEM_INSTALL=False`) |
| 3 | Dependências Python (`--require-hashes`) | Não instala (`RUN_PYTHON_INSTALL=False`) |
| 4 | Xvfb + PyVirtualDisplay (1920×1080) | Apenas exibe configuração |
| 5 | Chromium headed no mesmo `DISPLAY` | Apenas exibe configuração |
| 6 | Import check do Agent S3 (`0.3.2`) | Checagem segura sem ações |
| 7 | Endpoints principal e grounding (`UI-TARS-1.5-7B`) | Não abre rede; falha controlada se placeholder |
| 8 | Executor restrito por allowlist | Valida carregamento da política imutável |
| 9 | Smoke tests | Valida rejeições localmente; página pública desabilitada |
| 10 | Cliente HTTPS do gateway | `dry_run=True` (preview de payload redigido) |
| 11 | Checkpoint e encerramento controlado | Fecha browser e Xvfb em `finally` |

## Ativação gradual recomendada (somente quando autorizado)

1. Execute Etapa 1 para confirmar versão minor do Python e espaço em disco no Kaggle.
2. Ative `SAFE_PREP_MODE=False` e `RUN_SYSTEM_INSTALL=True` para validar `scripts/install_system_deps.sh`.
3. Ative `RUN_PYTHON_INSTALL=True` somente após `requirements.lock` existir e passar em `scripts/verify_lock.sh`.
4. Valide Etapas 4, 5 e 6 com `KW_RUN_INTEGRATION_TESTS=1`.
5. Só então habilite `RUN_PUBLIC_SMOKE=True` para validar navegação em `https://example.com`.
6. Por último, com gateway HTTPS pronto e Secrets configurados, habilite `RUN_GATEWAY_LIVE=True`.
