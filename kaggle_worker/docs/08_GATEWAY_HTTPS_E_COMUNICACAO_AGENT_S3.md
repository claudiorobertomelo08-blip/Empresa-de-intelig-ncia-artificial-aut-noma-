# 08. Planejamento: Gateway HTTPS e Comunicação Segura com Agent S3

> **Escopo deste documento:** planejamento técnico apenas. Nenhuma execução real, chamada de rede, alteração de Secret ou ativação de serviço foi realizada.

## 1. Arquitetura de comunicação

```text
OpenCode (cérebro central) <-> DBOS/Postgres (fonte durável)
                                    ^
                                    | HTTPS TLS (Bearer por worker, zero acesso direto ao DB)
                                    v
                     Gateway HTTPS (/v1/worker/*)
                                    ^
                                    | GatewayClient (src/kaggle_worker/gateway_client.py)
                                    v
          Kaggle Worker episódico (Xvfb + Chromium headed)
            |-> AgentS3SessionAdapter (env=None, AST allowlist)
            |-> main_model endpoint (HTTPS separado)
            |-> grounding_model endpoint (UI-TARS-1.5-7B, HTTPS separado)
```

- **Sem acesso direto ao banco:** `direct_db_access_allowed=false`; URLs contendo `postgres` são rejeitadas por `GatewayClient`.
- **Somente as 6 rotas oficiais (POST):** `/v1/worker/claim`, `/v1/worker/heartbeat`, `/v1/worker/checkpoint`, `/v1/worker/complete`, `/v1/worker/fail`, `/v1/worker/release`.
- **Contrato de lease obrigatório em todas as operações (6 campos):** `task_id`, `workflow_id`, `idempotency_key`, `attempt`, `lease_id`, `lease_generation`.
- **Respostas de lease antiga:** rejeitadas localmente (`StaleLeaseError`) e no gateway (HTTP `409` / `accepted: false`).

## 2. Pré-requisitos de configuração (placeholders ainda pendentes)

Antes de qualquer teste real, o fundador precisa definir (sem gravar segredos no Git):

| Item | Onde configurar | Estado atual |
| --- | --- | --- |
| URL base HTTPS do gateway | `config/worker.config.json` → `gateway.base_url` | Placeholder `CONFIGURE_GATEWAY_HTTPS_URL` |
| Token Bearer do worker | Kaggle Secret `KW_GATEWAY_WORKER_TOKEN` | Não configurado |
| ID do worker | Env `KW_WORKER_ID` | Não configurado |
| Modelo principal (`model_id` + HTTPS) | `models.main_model` + Secret `KW_MAIN_MODEL_API_KEY` (se exigido) | Placeholder `CONFIGURE_MAIN_MODEL_*` |
| Grounding (`UI-TARS-1.5-7B` + HTTPS) | `models.grounding_model` + Secret `KW_GROUNDING_API_KEY` (se exigido) | Placeholder `CONFIGURE_GROUNDING_HTTPS_ENDPOINT` (`kaggle_gpu_validated=false`) |

Regras obrigatórias:
- Nenhum provedor pago é exigido (`require_paid_provider=false`).
- Se qualquer modelo obrigatório estiver em placeholder ou inacessível, o worker para de forma controlada (`dependency_unavailable`).

## 3. Pontos de endurecimento identificados antes da ativação real

Observações da revisão estática de `gateway_client.py` e `model_endpoints.py` (para implementar em etapa futura autorizada):

1. **Bloqueio de redirecionamentos (`_NoRedirectHandler`):** impedir que `urlopen()` encaminhe `Authorization: Bearer <token>` ou payloads sensíveis em respostas HTTP `30x` tanto no `GatewayClient` quanto em `probe_model_endpoint()`.
2. **Política de retries em `GatewayClient._request_json()`:** atualmente qualquer `HTTPError` diferente de `409` sofre retry até `max_retries`; ajustar para falhar imediatamente em `400`, `401`, `403`, `404` e `422`, reservando retry exponencial apenas para `429`, `502`, `503`, `504` e falhas transitórias de rede/timeout.
3. **Verificação estrita de Content-Type e schema de resposta no gateway:** confirmar `application/json`, rejeitar payloads HTML/texto inesperado (HTTP 200 de proxy/portal) e validar explicitamente os 6 campos de lease devolvidos por `claim`.
4. **Limites de resposta e redação:** ler resposta com teto de bytes, validar `redact_mapping()` antes do envio e garantir que `X-Worker-Id` e `Authorization` nunca apareçam em exceções, logs ou checkpoints.
5. **Cabeçalho e método na sonda de modelos (`model_endpoints.py`):** alguns endpoints HTTPS de inferência retornam `405` para `HEAD`; prever fallback somente leitura seguro e sem custo (ex.: endpoint de saúde explícito configurável) sem enviar prompts pagos.
6. **Contenção de tamanho de payload:** garantir que `checkpoint` envie apenas metadados/manifestos SHA-256 (nunca screenshots binários brutos fora do limite configurado).

## 4. Segurança da integração `AgentS3` + `OSWorldACI`

- `enable_local_env=false` e `execute_model_code=false` (imutáveis).
- Instanciação com `env=None` e dois dicionários separados (`engine_params` e `engine_params_for_grounding`).
- Toda observação exige PNG válido (`IHDR` + `IEND` dentro de `max_screenshot_bytes`); ausência/corrupção interrompe com `screenshot_capture_invalid`.
- Toda saída textual do modelo passa pelo tradutor `ast.parse` (sem `exec`/`eval`), aceitando apenas as 7 ações permitidas e sentinelas (`DONE`, `FAIL`, `WAIT`), com teto `max_raw_action_chars=2048`.
- Qualquer detecção de login, MFA, CAPTCHA ou sessão expirada interrompe imediatamente como `blocked_authorization`.
- Falha ou timeout após despacho de ação mutável é registrado como `needs_reconciliation` (nunca repetido automaticamente).
- Conteúdo web não confiável nunca pode alterar `allowlist.policy.json`, URLs de gateway ou permissões.

## 5. Sequência recomendada de validação (quando autorizada)

1. **Revalidação da sonda Kaggle (execução #9):** confirmar `status=authenticated_read_only_ok` com `response_format=json_array`, `result_kind=empty` (ou `non_empty`).
2. **Revalidação GUI Linux no CI:** confirmar `test_xvfb_resolution_and_pyautogui_capture` passando com `gnome-screenshot` + `xauth`.
3. **Endurecimento local de `gateway_client.py` + `model_endpoints.py`:** adicionar `_NoRedirectHandler`, política seletiva de retry, validação de `Content-Type`/schema e testes unitários com servidor HTTPS simulado/mocks em memória (zero rede real).
4. **Contrato do servidor gateway (lado OpenCode/DBOS):** validar em staging as 6 rotas `POST /v1/worker/*`, rejeição de lease antiga (`HTTP 409`) e persistência de checkpoints com manifesto SHA-256.
5. **Teste real ponta a ponta do Agent S3:** somente após os itens acima + endpoints HTTPS ativos + confirmação de `platform` (`linux` vs `ubuntu`) + validação de VRAM/quantização de `UI-TARS-1.5-7B` (sem custos não aprovados).
