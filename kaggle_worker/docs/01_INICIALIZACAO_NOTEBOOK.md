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
| 1 | Preflight do ambiente | Valida Linux e Python 3.11 (preferencial) ou 3.12 (rejeita 3.10 e >=3.13) |
| 2 | Dependências de sistema (APT) | Não instala (`RUN_SYSTEM_INSTALL=False`) |
| 3 | Dependências Python (`--require-hashes`) | Não instala (`RUN_PYTHON_INSTALL=False`) |
| 4 | Xvfb + PyVirtualDisplay (1920×1080) | Apenas exibe configuração |
| 5 | Chromium headed no mesmo `DISPLAY` | Apenas exibe configuração |
| 6 | Adaptador tipado do Agent S3 (`0.3.2`) | Checagem de versão/imports (`AgentS3`/`OSWorldACI`); assinatura real pendente da instalação |
| 7 | Endpoints separados e fábrica real (`UI-TARS-1.5-7B`) | Não abre rede; em modo real chama `build_agent_s3_adapter_from_config` (`from_installed_sdk` → `create_agent_s3_sdk_client`) e falha fechado como `dependency_unavailable` |
| 8 | Executor restrito (7 ações autorizadas) | Valida carregamento da política imutável |
| 9 | Smoke tests | Valida rejeições localmente; `validate_page_url` p/ página pública |
| 10 | Gateway HTTPS (6 rotas oficiais) + backend e provedores | `dry_run=True`; instancia `PlaywrightActionBackend`, `snapshot_provider` e `capture_png_from_active_browser` na MESMA `browser_session` |
| 11 | Orquestração (`run_task`), checkpoint e encerramento | `run_orchestrated_task()` conecta os 8 componentes (`HeadedChromiumSession`, `PlaywrightActionBackend`, `snapshot_provider`, `screenshot_bytes_provider`, `AgentS3SessionAdapter`, `AllowlistExecutor`, `EpisodicWorkerRunner`, `GatewayClient`); só executa com `not SAFE_PREP_MODE` e `RUN_GATEWAY_LIVE=True`. Libera tudo em `finally` |

## Ativação gradual recomendada (somente quando autorizado)

1. Execute Etapa 1 para confirmar versão minor do Python e espaço em disco no Kaggle.
2. Ative `SAFE_PREP_MODE=False` e `RUN_SYSTEM_INSTALL=True` para validar `scripts/install_system_deps.sh`.
3. Ative `RUN_PYTHON_INSTALL=True` somente após `requirements.lock` existir e passar em `scripts/verify_lock.sh`.
4. Valide ambiente Linux e orquestração sem ações mutáveis (`KW_RUN_INTEGRATION_TESTS=1`).
5. Configure os dois endpoints HTTPS reais (`main_model` e `grounding_model`) e os respectivos Kaggle Secrets; em seguida execute o teste real sem mocks (`KW_RUN_REAL_SDK_TEST=1 python3 -m unittest tests/test_environment_integration.py -v`).
6. Só então habilite `RUN_PUBLIC_SMOKE=True` para validar navegação em `https://example.com`.
7. Por último, com gateway HTTPS pronto e Secrets configurados, habilite `RUN_GATEWAY_LIVE=True`.
