# 05. Checkpoint, evidências e retomada em nova sessão

## Fonte de verdade durável

- **DBOS/Postgres** permanecem como fonte de verdade do estado durável.
- O diretório local (`/kaggle/working/kw_checkpoints`) é apenas um buffer episódico resiliente com escrita atômica e manifesto SHA-256.

## Como funciona o checkpoint (`checkpoint.py`)

1. A cada passo concluído (e sempre no bloco `finally`), o worker monta um `TaskCheckpoint` com:
   - `task_id`, `lease_id`, `step_index`, `max_steps`
   - `status` (`running`, `paused`, `blocked`, `completed`, `failed`, `released`)
   - `current_url` (já redigida de query params sensíveis)
   - `last_action`, `classification`, `reason`
   - timestamps, `elapsed_seconds` e lista de artefatos com `sha256`
2. O payload recebe um `payload_sha256` calculado sobre o JSON canônico (`sort_keys=True`).
3. A gravação usa arquivo temporário (`.tmp`), `flush()` + `os.fsync()` e troca atômica `os.replace()`.
4. Apenas os últimos `local_retention_checkpoints` arquivos `step_*.json` permanecem em disco (além de `latest.json`).
5. Se `upload_to_gateway=true`, o mesmo resumo sanitizado é enviado ao endpoint `/v1/worker/tasks/{task_id}/checkpoint`.

## Como recuperar uma tarefa em nova sessão Kaggle

1. O novo notebook-base inicia do zero (preflight → Xvfb → Chromium efêmero → Agent S3 → endpoints).
2. Ao chamar `claim_task`, o **gateway HTTPS** (consultando o DBOS/Postgres) devolve um novo `lease_id` e `resume_from_step` correspondente ao último checkpoint confirmado.
3. Caso o checkpoint local da sessão anterior tenha sido preservado como dataset/output privado, `CheckpointStore.load_latest(task_id)` valida o `payload_sha256` antes de aceitar qualquer dado.
4. O `EpisodicWorkerRunner` retoma exatamente a partir de `step_index = resume_from_step`, respeitando os limites restantes de passos e duração.
5. Se o motivo da parada anterior foi `blocked_authorization` (login, MFA, CAPTCHA ou sessão expirada), a tarefa **não** deve ser retomada automaticamente até intervenção humana ou liberação explícita pelo OpenCode.
