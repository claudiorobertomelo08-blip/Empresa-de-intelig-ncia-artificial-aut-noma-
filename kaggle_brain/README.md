# Kaggle Brain — Runtime Real da Empresa Digital Autônoma (REV24)

Pacote executável que transforma o notebook Kaggle existente **`claudiorobertomelo/notebook47bff6217d`** (sem criar outro notebook!) no ambiente real do cérebro **OpenCode + Ollama + Qwen3-1.7B**, reaproveitando os módulos oficiais `brain/`, `gateway_bridge/` e `kaggle_worker/src/kaggle_worker/session_backup.py`.

## Preservação do projeto oficial

- `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb`, `kaggle_worker/config/kaggle_sync_manifest.json` e `opencode.json` **não foram alterados**.
- A política dedicada do cérebro no Kaggle fica isolada em `kaggle_brain/opencode.kaggle.json` (15 chaves reais, zero `"ask"`, segredos negados por último — *last-match-wins*).

## Como iniciar o cérebro em uma nova sessão do Kaggle (sem reconstrução manual)

1. Abra o notebook existente **`claudiorobertomelo/notebook47bff6217d`** no Kaggle.
2. Em **Settings**, ligue **Internet: ON** (para baixar Ollama, OpenCode e `qwen3:1.7b`). Se quiser testar aceleração, avalie **GPU T4 x2** (respeitando a cota gratuita semanal de ~30 h).
3. Clone ou atualize o repositório oficial em `/kaggle/working/eda_repo`.
4. Execute **uma única célula**:
   ```python
   ENABLE_INTERNET_INSTALL = True
   ENABLE_START_SERVICES = True
   ENABLE_LIVE_CHAT = True
   SESSION_ID = "kaggle-brain-h1-h9-001"
   exec(open("/kaggle/working/eda_repo/kaggle_brain/run_kaggle_brain_cell.py").read())
   ```

## Persistência e recuperação entre sessões

- Tudo que precisa sobreviver ao fim da sessão fica em `/kaggle/working/eda_brain_state/` (`checkpoints/`, `artifacts/`, `memory/`, `logs/`, `session_state/environment_manifest.json`, `session_state/missions/mission_ledger.jsonl`).
- Ao final da célula, um arquivo **`.tar.gz` + manifesto SHA-256** é salvo em `/kaggle/working/eda_brain_backups/`.
- Salve a versão do Output do Kaggle (ou anexe como **Dataset privado** em `/kaggle/input`). Na sessão seguinte, `restore_latest_backup()` valida o SHA-256 e restaura tudo com **merge monotônico** e **ledger anti-duplicação** antes de iniciar os serviços.

## Como a Gemini trabalha com o cérebro (segurança)

- Nenhuma porta pública ou túnel inseguro é aberto: Ollama (`11434`) e OpenCode (`4096`) escutam apenas em `127.0.0.1` com senha efêmera em memória.
- Missões são registradas pelo `MissionLedger` (apenas modos permitidos: `conversation`, `reasoning`, `memory_test`, `permission_probe`, `healthcheck`, com SHA-256 do payload e redação de segredos).
- Enquanto não houver uma ponte HTTPS privada/autenticada entre AI Studio e a sessão ativa do Kaggle, o canal seguro é compartilhar o JSON sanitizado `artifacts/<SESSION_ID>_h1_h9_evidence.json` para auditoria.

## Reversão

Basta remover a pasta `kaggle_brain/`. Nenhum arquivo oficial anterior foi modificado.
