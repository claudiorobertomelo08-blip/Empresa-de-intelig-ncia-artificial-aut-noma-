# Gateway HTTPS mínimo e durável — OpenCode ↔ Gateway ↔ Kaggle Worker

Implementação mínima e segura do fluxo de comunicação ponta a ponta usando apenas biblioteca padrão Python e reaproveitando diretamente `kaggle_worker` (`OFFICIAL_GATEWAY_ENDPOINTS`, `REQUIRED_CONTRACT_FIELDS`, `GatewayClient`, `EpisodicWorkerRunner`, `CheckpointStore`, `AgentS3SessionAdapter` e `safety.py`).

> **Escopo:** apenas demonstração inofensiva (`task_kind="demo_noop"`, domínio `example.com`). Sem publicação, mensagens, gastos, execução arbitrária, `subprocess`/`eval`/`exec` ou conexão direta do Worker ao banco.

## Componentes

- `gateway_bridge/protocol.py` — validação estrita de payload, allowlist demonstrativa e auditoria sanitizada.
- `gateway_bridge/sqlite_store.py` — **adaptador persistente padrão** via SQLite (`WAL`, `synchronous=FULL`, `BEGIN IMMEDIATE`, queries 100% parametrizadas, permissão `0600`, integridade SHA-256 de checkpoints e recuperação de leases expiradas ao reiniciar).
- `gateway_bridge/store.py` — modelo `TaskRecord`, exceções e `InMemoryTaskStore` (mantido apenas como alternativa leve para testes isolados em memória).
- `gateway_bridge/server.py` — servidor HTTPS (`TLS 1.2+`, `127.0.0.1`), separação de papéis (`OPENCODE_GATEWAY_TOKEN` vs `KW_GATEWAY_WORKER_TOKEN`, comparação em tempo constante). Somente o Gateway acessa o `SQLiteTaskStore`.
- `gateway_bridge/opencode_client.py` — cliente HTTPS do OpenCode (`POST /v1/opencode/tasks`, `GET /v1/opencode/tasks/<task_id>`).
- `gateway_bridge/demo_worker.py` — executor episódico mínimo que reivindica a tarefa via `GatewayClient.claim()`, valida `task_kind=="demo_noop"`, roda `EpisodicWorkerRunner` (retornando `DONE` com PNG 1×1 válido e checkpoint atômico) e conclui via Gateway.
- `gateway_bridge/cli.py` — comandos `serve` e `demo-e2e` (segredos exclusivamente por variáveis de ambiente; banco persistente via `--db-path` ou `GATEWAY_DB_PATH`).

## Incompatibilidade concreta encontrada (DBOS Transact / PostgreSQL)

- O repositório e este sandbox **não possuem** código `DBOS Transact`, pacote `dbos`, driver `psycopg`/`psycopg2` nem servidor PostgreSQL em execução.
- **Solução mínima adotada sem reconstruir o DBOS:** `SQLiteTaskStore` implementa o mesmo contrato (`TaskStore`) atrás do Gateway com durabilidade real em disco (`WAL` + `FULL`) e zero dependências externas. Quando o DBOS/PostgreSQL real estiver provisionado, basta plugar um adaptador PostgreSQL/DBOS com o mesmo contrato no `create_gateway_server(..., store=...)` — sem alterar OpenCode, Worker ou rotas.

## Rotas

| Papel | Método e rota |
| --- | --- |
| Liveness (público mínimo) | `GET /healthz` |
| OpenCode | `GET /v1/opencode/health` |
| OpenCode | `POST /v1/opencode/tasks` |
| OpenCode | `GET /v1/opencode/tasks/<task_id>` |
| Kaggle Worker (6 rotas oficiais) | `POST /v1/worker/{claim,heartbeat,checkpoint,complete,fail,release}` |

## Como testar e iniciar localmente

1. Executar as três suítes (incluídas também no workflow `.github/workflows/validate_kaggle_worker.yml`):

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s gateway_bridge/tests -v
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s kaggle_worker/tests -v
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/ci -p "test_*.py" -v
```

2. Rodar o fluxo demonstrativo manual (`demo-e2e`):

```bash
openssl req -x509 -newkey rsa:2048 -nodes \
  -keyout /tmp/eda_gw_key.pem -out /tmp/eda_gw_cert.pem \
  -days 1 -subj "/CN=127.0.0.1" \
  -addext "subjectAltName=IP:127.0.0.1,DNS:localhost"

python3 -m gateway_bridge.cli demo-e2e \
  --cert /tmp/eda_gw_cert.pem \
  --key /tmp/eda_gw_key.pem
```

3. Iniciar o servidor HTTPS persistente em loopback (`serve`):

```bash
export OPENCODE_GATEWAY_TOKEN="<token_aleatorio_min_12_chars>"
export KW_GATEWAY_WORKER_TOKEN="<outro_token_aleatorio_distinto>"
export GATEWAY_TLS_CERT="/tmp/eda_gw_cert.pem"
export GATEWAY_TLS_KEY="/tmp/eda_gw_key.pem"
export GATEWAY_DB_PATH="/tmp/eda_gateway_state.sqlite3"
python3 -m gateway_bridge.cli serve --host 127.0.0.1 --port 8443
```

## Limitações reais restantes

- **DBOS Transact / PostgreSQL ausentes:** persistência durável atual é local em arquivo único SQLite (`WAL`); adequada para instância única e validação contínua, mas não substitui DBOS/PostgreSQL distribuído em produção multi-réplica.
- **Exposição de rede e TLS de produção:** o servidor escuta apenas `127.0.0.1` com certificado local; operação com Kaggle real exige endpoint HTTPS público com certificado válido (ou túnel seguro autorizado) e rotação de tokens via Secrets.
- **Execução demonstrativa:** `demo_worker.py` usa stub `DONE` sem abrir Chromium/Xvfb/Agent S3 real; a integração real com `gui-agents==0.3.2` e `UI-TARS-1.5-7B` permanece dependente de endpoints HTTPS de modelos, GPU Kaggle e autorização formal.
