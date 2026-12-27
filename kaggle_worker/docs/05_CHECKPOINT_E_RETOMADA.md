# 05. Checkpoint, evidências e retomada em nova sessão

## Fonte de verdade durável

- **DBOS/Postgres** permanecem como fonte de verdade do estado durável.
- O diretório local (`/kaggle/working/kw_checkpoints`) é apenas um buffer episódico resiliente com escrita atômica e manifesto SHA-256.

## Como funciona o checkpoint (`checkpoint.py`)

1. A cada passo concluído (e sempre no bloco `finally`), o worker monta um `TaskCheckpoint` preservando os **6 campos obrigatórios do contrato**:
   - `task_id`, `workflow_id`, `idempotency_key`, `attempt`, `lease_id`, `lease_generation`
   - `step_index`, `max_steps`, `status` (`running`, `paused`, `blocked`, `completed`, `failed`, `released`)
   - `current_url` (já redigida de query params sensíveis)
   - `last_action`, `classification` (`blocked_authorization`, `needs_reconciliation`, etc.), `reason`
   - `executed_action_keys` (controle de idempotência por passo)
   - timestamps, `elapsed_seconds` e lista de artefatos com `sha256`
2. O `CheckpointStore.save()` bloqueia sobrescrita por qualquer tentativa ou `lease_generation` anterior (`StaleCheckpointError`) e grava arquivos separados por tentativa (`attempt_XXX_gen_YYYY_step_ZZZZ.json`).
3. O payload recebe um `payload_sha256` calculado sobre o JSON canônico (`sort_keys=True`) e usa gravação atômica (`.tmp` + `fsync` + `os.replace`).
4. Apenas os últimos `local_retention_checkpoints` arquivos de passo permanecem em disco (além de `latest.json` e `attempt_XXX_latest.json`).
5. Se `upload_to_gateway=true`, o mesmo resumo sanitizado é enviado para `POST /v1/worker/checkpoint`.

## Como recuperar uma tarefa em nova sessão Kaggle

1. O novo notebook-base inicia do zero (preflight Python 3.11/3.12 → Xvfb → Chromium efêmero → novo `AgentS3SessionAdapter`).
2. Ao chamar `POST /v1/worker/claim`, o gateway HTTPS devolve um novo par `(attempt, lease_id, lease_generation)` preservando `task_id`, `workflow_id` e `idempotency_key`.
3. `CheckpointStore.build_resume_context(task_id)` valida o SHA-256 e reconstrói apenas o estado mínimo (`resume_from_step`, `last_known_url`, `executed_action_keys`, `requires_reconciliation`), com `reused_live_session=False` — nunca presume sessão gráfica ou objeto `AgentS3` vivos.
4. Resultados de leases antigas são rejeitados (`StaleLeaseError` / HTTP 409).
5. Ações de navegador **não** garantem execução exatamente uma vez: falhas ou timeouts após o despacho de ações mutáveis são classificados como `needs_reconciliation`, impedindo repetição automática até reconciliação explícita.
6. Se o motivo da parada anterior foi `blocked_authorization` (login, MFA, CAPTCHA ou sessão expirada), a tarefa **não** deve ser retomada automaticamente.
