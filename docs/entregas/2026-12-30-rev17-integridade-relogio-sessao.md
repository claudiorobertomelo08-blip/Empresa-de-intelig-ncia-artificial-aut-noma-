# Entrega — Revisão 17: Integridade Fail-Closed do Relógio de Sessão Kaggle

## 1. Identificação

- **Data:** 2026-12-30
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch de referência:** `main` (commit observado nos workflows remotos: `1b47b6e42b0bd52f5aa0f61410da0342031a6511`)
- **Notebook oficial confirmado (nenhum notebook novo criado):** `claudiorobertomelo/notebook47bff6217d`
- **Restrições preservadas:** `enable_internet: false`, `enable_gpu: false`, `is_private: true`, `push_mode: "no_run"`, `auto_run_enabled: false`, `allow_create_new_notebook: false`. Nenhuma execução remota no Kaggle, nenhum commit/push/merge/PR, nenhum gasto/publicação/mensagem e zero exposição de segredos.

## 2. Causa da inconsistência identificada na REV16

Em `kaggle_worker/scripts/kaggle_session_helper.py`:

1. `_load_clock()` retornava `None` silenciosamente se `session_clock.json` estivesse corrompido, ilegível ou sem `session_id` válido.
2. `_cmd_start_session()` só verificava idempotência quando `existing["session_id"] == args.session_id`; caso já existisse relógio de **outra** sessão, sobrescrevia o arquivo automaticamente mesmo sem `--reset`.
3. `_cmd_status()`, `_cmd_maybe_backup()` e `_cmd_backup()` não validavam se `clock_data["session_id"]` coincidia com `--session-id`, podendo herdar o tempo decorrido de outra sessão (e, em `backup`/`maybe-backup`, gravar metadados do backup no relógio da sessão errada).

## 3. Correção implementada (fail-closed)

Em `kaggle_worker/scripts/kaggle_session_helper.py`:

- Adicionada exceção estruturada `SessionIdentityMismatchError(SessionBackupError)` com `error_code: "session_clock_identity_mismatch"`, `command`, `clock_session_id`, `requested_session_id` e `clock_path` (retorno JSON e código de saída `1`).
- Adicionada validação `_require_non_empty_session_id()` (rejeita `session_id` vazio/whitespace).
- Endurecido `_load_clock(path, allow_corrupt=False)`: se `session_clock.json` existir e estiver corrompido, não for objeto JSON ou não tiver `session_id` string não vazia, falha de forma fechada (`SessionBackupError`). Somente `start-session --reset` autoriza recuperação explícita (`allow_corrupt=True`).
- Adicionado `_validate_clock_identity()` e aplicado **antes** de qualquer cálculo de tempo, leitura de ledger, geração de backup ou gravação em `start-session`, `status`, `maybe-backup` e `backup` (inclusive quando `--elapsed-seconds` é informado explicitamente).
- `start-session`:
  - mesmo `session_id` sem `--reset`: idempotente (`already_started: true`, `reset_performed: false`);
  - `session_id` divergente sem `--reset`: interrompe em modo fail-closed sem tocar no arquivo;
  - com `--reset` explícito: reinicializa o relógio e retorna `reset_performed: true` + `previous_session_id`, preservando checkpoints, histórico e backups.
- Documentada a garantia fail-closed em `kaggle_worker/docs/09_SESSAO_KAGGLE_BACKUP_E_RETOMADA.md`.

## 4. Arquivos alterados e rastreabilidade SHA-256

| Arquivo | Alteração | SHA-256 anterior (REV16) | SHA-256 atual (REV17) |
|---|---|---|---|
| `kaggle_worker/scripts/kaggle_session_helper.py` | Validação fail-closed de identidade e leitura estrita do relógio em `start-session`, `status`, `maybe-backup` e `backup` | `130d5e554af3713883af17f9ea81d4366322c2f78324988d8a13a167919386b8` | `206f431c7101c13547a659ce576bd72d8c3dc80972e78cc383a8a477391a15a5` |
| `kaggle_worker/tests/test_session_backup_resume.py` | +2 testes (`test_session_clock_identity_fail_closed_guards_rev17` e `test_corrupt_session_clock_fails_closed_until_explicit_reset`) | `8d19577f3577b0f2a17f409e01e277005d70e5782621a2b08c71249919a9323e` | `2a8253f5a93ec15ffc4998b2a6dfc81ebe9b258ad76fbeb9c7673f500421ca41` |
| `kaggle_worker/docs/09_SESSAO_KAGGLE_BACKUP_E_RETOMADA.md` | Nota de modo fail-closed de identidade e `--reset` explícito | `2c0d8e97a1279520014b578cc3aabbe3a7c77ab078d9e31de7cf108a4c382b01` | `85c5c69e5d73b6d09a95573045339ccfeb03160da806ed64c544fecb087951e2` |

**Arquivos preservados intactos (hashes confirmados via `sha256sum`):**
- `kaggle_worker/config/kaggle_sync_manifest.json` — `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043`
- `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb` — `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1`
- `kaggle_worker/config/session_lifecycle.config.json` — `c72ca43c94e9f87cfd5b96ccb7ba7a97295d85b6d89116975c3b46c4f7cc0fa0`
- `kaggle_worker/src/kaggle_worker/session_backup.py` — `d7c305ef737a4135f33ec378f5103bd42d410535f15b8885da6d3392aa579271`

## 5. Testes locais antes e depois

- **Antes (REV16 auditada):** `171` testes locais OK (`kaggle_worker`: `76 / 7 skipped`, `scripts/ci`: `54`, `gateway_bridge`: `27`, `brain`: `9`, `commerce`: `5`).
- **Depois (REV17):** **`173` testes locais aprovados, `0` falhas, `7` skipped**.

| Suíte / Verificação | Resultado real |
|---|---|
| `kaggle_worker/tests` | `Ran 78 tests in 8.463s — OK (skipped=7)` (+2 novos testes de regressão) |
| `scripts/ci` | `Ran 54 tests in 7.826s — OK` |
| `gateway_bridge/tests` | `Ran 27 tests in 23.486s — OK` |
| `brain/tests` | `Ran 9 tests in 3.113s — OK` |
| `commerce/tests` | `Ran 5 tests in 0.021s — OK` |
| `kaggle_worker.homologation` | `total: 8`, `passed: 4` (`H5–H8`), `passed_with_pending: 4` (`H1–H4`), `failed: 0` (`remote_kaggle_execution: false`, `kaggle_internet_enabled: false`, `external_missions_started: false`) |
| `py_compile` / `bash -n` / secret scan | `PY_COMPILE_OK`, `BASH_OK`, `NO_SECRETS` |

Cobertura dos 10 cenários obrigatórios em `test_session_clock_identity_fail_closed_guards_rev17` (+ teste de relógio corrompido): início normal da sessão A; tentativa de iniciar sessão B com relógio existente; rejeição sem `--reset`; reinicialização somente com `--reset` explícito (preservando checkpoints e backups); rejeição de `status` divergente (mesmo com `--elapsed-seconds`); rejeição de `maybe-backup` e `backup` divergentes; hash byte a byte provando zero modificação em relógio, checkpoints, ledger e backups nas rejeições; continuidade normal com `sess-A`; preservação de `check-resume` (`skip_already_completed`); preservação de restauração monotônica e arquivamento de `previous_session_clock.json`.

## 6. Evidências dos workflows remotos (GitHub Actions API, leitura)

| Run ID | Workflow | Commit (`head_sha`) | Evento | Status / Conclusão | Atualizado (UTC) |
|---|---|---|---|---|---|
| [`52762386725`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52762386725) | `Homologate Kaggle Worker (Auto, Offline & Safe)` | `1b47b6e42b0bd52f5aa0f61410da0342031a6511` | `push` | `completed` / **`success`** | `2026-12-30T13:44:29Z` |
| [`52762386783`](https://github.com/claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-/actions/runs/52762386783) | `Homologate Kaggle Worker Runtime (H2 Lock, H3 GUI, H4 Controlled S3)` | `1b47b6e42b0bd52f5aa0f61410da0342031a6511` | `push` | `completed` / **`success`** (job `163306152505`: `completed` / **`success`**) | `2026-12-30T13:47:26Z` |

*(Observação: esses workflows validaram o commit `1b47b6e4` — estado anterior às 3 alterações locais da REV17; após a sincronização manual do fundador, os novos workflows de CI precisarão rodar sobre o novo commit.)*

## 7. Limitações restantes e confirmação de segurança

- **Sem execução remota no Kaggle:** nenhuma execução do notebook `claudiorobertomelo/notebook47bff6217d` ocorreu; `enable_internet: false`, `enable_gpu: false` e `--no-run` permanecem intactos.
- **Plataforma Kaggle:** não garante cron/daemons em segundo plano e `/kaggle/working` continua efêmero (exportar `.tar.gz` + `.manifest.json` para Output de versão, Dataset privado ou Gateway HTTPS).
- **Pendências externas:** sincronização manual desta REV17 pelo fundador, endpoint HTTPS público para o Gateway, configuração de Secrets no Kaggle, decisão sobre DBOS/PostgreSQL e validação de OpenCode + Qwen3-1.7B/Ollama na máquina do fundador.
