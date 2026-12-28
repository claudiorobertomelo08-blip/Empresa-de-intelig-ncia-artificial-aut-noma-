# Gateway HTTPS mínimo — OpenCode ↔ Gateway ↔ Kaggle Worker

Implementação mínima e segura do primeiro fluxo de comunicação ponta a ponta usando apenas biblioteca padrão Python e reutilizando diretamente `kaggle_worker` (`OFFICIAL_GATEWAY_ENDPOINTS`, `REQUIRED_CONTRACT_FIELDS`, `GatewayClient`, `EpisodicWorkerRunner`, `CheckpointStore`, `AgentS3SessionAdapter` e `safety.py`).

> **Escopo:** apenas demonstração inofensiva (`task_kind="demo_noop"`, domínio `example.com`). Sem publicação, mensagens, gastos, execução arbitrária, `subprocess`/`eval`/`exec` ou conexão direta do Worker ao PostgreSQL.

## Componentes

- `gateway_bridge/protocol.py` — validação estrita de payload, allowlist demonstrativa e auditoria sanitizada.
- `gateway_bridge/store.py` — fila/leases em memória (protótipo local; DBOS/Postgres segue como fonte durável real).
- `gateway_bridge/server.py` — servidor HTTPS (`TLS 1.2+`, `127.0.0.1`), separação de papéis (`OPENCODE_GATEWAY_TOKEN` vs `KW_GATEWAY_WORKER_TOKEN`, comparação em tempo constante).
- `gateway_bridge/opencode_client.py` — cliente HTTPS do OpenCode (`POST /v1/opencode/tasks`, `GET /v1/opencode/tasks/<task_id>`).
- `gateway_bridge/demo_worker.py` — executor episódico mínimo que reivindica a tarefa via `GatewayClient.claim()`, valida `task_kind=="demo_noop"`, roda `EpisodicWorkerRunner` (retornando `DONE` com PNG 1×1 válido e checkpoint atômico) e conclui via Gateway.
- `gateway_bridge/cli.py` — comandos `serve` e `demo-e2e` (segredos exclusivamente por variáveis de ambiente).

## Rotas

| Papel | Método e rota |
| --- | --- |
| Liveness (público mínimo) | `GET /healthz` |
| OpenCode | `GET /v1/opencode/health` |
| OpenCode | `POST /v1/opencode/tasks` |
| OpenCode | `GET /v1/opencode/tasks/<task_id>` |
| Kaggle Worker (6 rotas oficiais) | `POST /v1/worker/{claim,heartbeat,checkpoint,complete,fail,release}` |

## Como testar localmente

1. Executar a suíte completa (gera certificado TLS efêmero em diretório temporário e o descarta ao final):

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s gateway_bridge/tests -v
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s kaggle_worker/tests -v
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/ci -p "test_*.py" -v
```

2. Rodar o fluxo demonstrativo manual (`demo-e2e`):

```bash
# Gere um certificado TLS local temporário (nunca versione chave privada no Git):
openssl req -x509 -newkey rsa:2048 -nodes \
  -keyout /tmp/eda_gw_key.pem -out /tmp/eda_gw_cert.pem \
  -days 1 -subj "/CN=127.0.0.1" \
  -addext "subjectAltName=IP:127.0.0.1,DNS:localhost"

python3 -m gateway_bridge.cli demo-e2e \
  --cert /tmp/eda_gw_cert.pem \
  --key /tmp/eda_gw_key.pem
```

3. Iniciar o servidor HTTPS em loopback (`serve`):

```bash
export OPENCODE_GATEWAY_TOKEN="<token_aleatorio_min_12_chars>"
export KW_GATEWAY_WORKER_TOKEN="<outro_token_aleatorio_distinto>"
export GATEWAY_TLS_CERT="/tmp/eda_gw_cert.pem"
export GATEWAY_TLS_KEY="/tmp/eda_gw_key.pem"
python3 -m gateway_bridge.cli serve --host 127.0.0.1 --port 8443
```

## Limitações reais atuais

- **Persistência em memória:** `InMemoryTaskStore` perde o estado ao reiniciar o processo. Para operação real, precisa ser substituído por adaptador DBOS/PostgreSQL atrás do Gateway (nunca acessado diretamente pelo Worker).
- **Exposição de rede e TLS de produção:** o servidor escuta apenas `127.0.0.1` com certificado local; operação com Kaggle real exige domínio HTTPS público com certificado válido (ou túnel seguro autorizado) e rotação de tokens via Secrets.
- **Execução demonstrativa:** `demo_worker.py` usa stub `DONE` sem abrir Chromium/Xvfb/Agent S3 real; a integração real com `gui-agents==0.3.2` e `UI-TARS-1.5-7B` permanece dependente de endpoints HTTPS de modelos, GPU Kaggle e autorização formal.
