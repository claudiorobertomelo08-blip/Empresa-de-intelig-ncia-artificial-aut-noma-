# Pacote Kaggle Worker — Empresa Digital Autônoma

Pacote de arquivos estruturado para o **Kaggle Worker** com base nas decisões informadas na ordem de construção (referência declarada: **Testes 17, 18, 19 e 20**).

> **Aviso de transparência — Acesso ao Notion:**
> A página privada do Notion (`https://app.notion.com/p/442e4cae41fb81bd8e5cd919f77536d5`) **não estava acessível** no ambiente isolado de preparação. Nenhuma decisão ausente foi inventada: endpoints específicos, nomes exatos de secrets e campos finais de contrato com o gateway estão marcados como placeholders (`CONFIGURE_*`) até confirmação pelo fundador.

> **Status de execução:**
> Este pacote **não declara o Kaggle Worker operacional**. Ele foi preparado e validado estaticamente (sintaxe, contratos, políticas de segurança e testes unitários em biblioteca padrão). Instalação no Kaggle, geração de `requirements.lock` com hashes, testes de Xvfb/Chromium/Agent S3 e validação de `UI-TARS-1.5-7B` na GPU permanecem pendentes de execução futura autorizada.

## Arquitetura consolidada

- **OpenCode** permanece como único cérebro central.
- **Agent S3 (`gui-agents==0.3.2`)** atua apenas como executor visual subordinado.
- **Kaggle** é worker episódico, nunca servidor permanente.
- **DBOS/Postgres** continuam sendo a fonte de verdade durável.
- Comunicação exclusiva com o **gateway HTTPS próprio** (zero acesso direto ao Postgres).
- **`--enable_local_env`** permanece desabilitado; nenhuma resposta do modelo é executada via `exec`, `eval`, shell ou `subprocess`.

## Estrutura

```text
kaggle_worker/
├── README.md
├── requirements.in
├── requirements.lock.TEMPLATE
├── config/
│   ├── worker.config.json
│   └── allowlist.policy.json
├── scripts/
│   ├── install_system_deps.sh
│   ├── generate_lock.sh
│   └── verify_lock.sh
├── src/
│   └── kaggle_worker/
│       ├── __init__.py
│       ├── config.py
│       ├── secrets_loader.py
│       ├── preflight.py
│       ├── display.py
│       ├── browser.py
│       ├── agent_s3_adapter.py
│       ├── model_endpoints.py
│       ├── safety.py
│       ├── allowlist_executor.py
│       ├── checkpoint.py
│       ├── gateway_client.py
│       └── worker_runner.py
├── notebooks/
│   └── kaggle_worker_base.ipynb
├── tests/
│   ├── test_allowlist_executor.py
│   ├── test_safety_and_auth.py
│   ├── test_checkpoint_resume.py
│   ├── test_config_and_contracts.py
│   ├── test_environment_integration.py
│   └── test_smoke_public_page.py
└── docs/
    ├── 01_INICIALIZACAO_NOTEBOOK.md
    ├── 02_DEPENDENCIAS_E_VERSOES.md
    ├── 03_CONFIGURACAO_NAO_SECRETA.md
    ├── 04_SECRETS_FUTUROS.md
    ├── 05_CHECKPOINT_E_RETOMADA.md
    ├── 06_LIMITACOES_E_CRITERIOS_ACEITE.md
    └── 07_TRANSFERENCIA_GITHUB.md
```

## Testes estáticos / unitários locais

```bash
cd kaggle_worker
python3 -m unittest discover -s tests -v
```

Os testes de integração real (`test_environment_integration.py` e `test_smoke_public_page.py`) permanecem explicitamente marcados como `skip` até execução autorizada em sessão Kaggle Linux configurada.
