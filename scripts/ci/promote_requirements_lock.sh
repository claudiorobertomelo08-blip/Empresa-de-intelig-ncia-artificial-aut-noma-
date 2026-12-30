#!/usr/bin/env bash
# Promove byte-a-byte o `kaggle_worker/requirements.lock` validado para uma branch
# dedicada e abre (ou reutiliza) uma Pull Request revisável para `main`.
#
# Garantias de segurança e idempotência:
# - Apenas `git push` normal, sem sobrescrita forçada de histórico remoto.
# - Nunca faz push direto para `main` / `master`.
# - Se a branch remota não existe: cria commit local e executa `git push` normal.
# - Se a branch remota já existe: busca a ref real, compara SHA-256 byte-a-byte do
#   `requirements.lock` e verifica via GitHub Compare API que apenas esse arquivo
#   foi alterado desde o merge-base com `main`.
#   - Idêntico e escopo limpo -> reutiliza a branch sem sobrescrever.
#   - Divergente ou com arquivos extras -> interrompe (fail-closed) com diagnóstico.
# - Antes de criar uma PR, verifica se já existe PR aberta para a branch.
# - Nunca faz merge automático da PR.

set -euo pipefail

RUN_ID="${RUN_ID:-}"
REPO="${REPO:-}"
LOCK_SHA256="${LOCK_SHA256:-}"
LOCK_BYTES="${LOCK_BYTES:-0}"
LOCK_PKGS="${LOCK_PKGS:-0}"
LOCK_HASHES="${LOCK_HASHES:-0}"
ARTIFACT_NAME="${ARTIFACT_NAME:-}"
TARGET_PATH="${TARGET_PATH:-kaggle_worker/requirements.lock}"
BASE_BRANCH="${BASE_BRANCH:-main}"

if [[ ! "${RUN_ID}" =~ ^[0-9]+$ ]]; then
  echo "[erro] RUN_ID inválido: '${RUN_ID}' (esperado apenas dígitos)." >&2
  exit 1
fi
if [[ -z "${REPO}" || "${REPO}" != */* ]]; then
  echo "[erro] REPO inválido: '${REPO}' (esperado 'owner/repo')." >&2
  exit 1
fi
if [[ ! "${LOCK_SHA256}" =~ ^[0-9a-f]{64}$ ]]; then
  echo "[erro] LOCK_SHA256 inválido: '${LOCK_SHA256}' (esperado SHA-256 hexadecimal de 64 caracteres)." >&2
  exit 1
fi
if [[ "${TARGET_PATH}" != "kaggle_worker/requirements.lock" ]]; then
  echo "[erro] TARGET_PATH não autorizado: '${TARGET_PATH}'." >&2
  exit 1
fi
if [[ -z "${ARTIFACT_NAME}" ]]; then
  ARTIFACT_NAME="kaggle-worker-runtime-h2-h3-h4-${RUN_ID}"
fi

BRANCH="chore/promote-requirements-lock-${RUN_ID}"
if [[ "${BRANCH}" == "${BASE_BRANCH}" || "${BRANCH}" == "main" || "${BRANCH}" == "master" ]]; then
  echo "[erro] Nome de branch de destino inválido: '${BRANCH}'." >&2
  exit 1
fi

sha256_file() {
  python3 - "$1" <<'PY'
import hashlib, pathlib, sys
print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())
PY
}

sha256_git_blob() {
  git show "$1" | python3 -c 'import hashlib, sys; print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())'
}

emit_output() {
  if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
    printf '%s=%s\n' "$1" "$2" >> "${GITHUB_OUTPUT}"
  fi
}

append_summary() {
  if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    printf '%s\n' "$@" >> "${GITHUB_STEP_SUMMARY}"
  fi
}

# 1) Confirma integridade local exata do artefato antes de qualquer operação git.
if [[ ! -f "${TARGET_PATH}" ]]; then
  echo "[erro] Arquivo validado ausente localmente: ${TARGET_PATH}." >&2
  exit 1
fi
LOCAL_SHA256="$(sha256_file "${TARGET_PATH}")"
if [[ "${LOCAL_SHA256}" != "${LOCK_SHA256}" ]]; then
  echo "[erro] SHA-256 local (${LOCAL_SHA256}) diverge do esperado (${LOCK_SHA256})." >&2
  exit 1
fi

# 2) Se a branch base (HEAD) já contém exatamente o mesmo arquivo, encerra de forma idempotente.
if git cat-file -e "HEAD:${TARGET_PATH}" 2>/dev/null; then
  HEAD_LOCK_SHA256="$(sha256_git_blob "HEAD:${TARGET_PATH}")"
  if [[ "${HEAD_LOCK_SHA256}" == "${LOCK_SHA256}" ]]; then
    echo "[ok] ${BASE_BRANCH} já contém exatamente ${TARGET_PATH} (SHA-256 ${LOCK_SHA256}). Nenhuma PR necessária."
    append_summary \
      "### Resultado da Promoção" \
      "- Status: \`already_on_${BASE_BRANCH}\`" \
      "- SHA-256: \`${LOCK_SHA256}\`"
    emit_output status "already_on_base"
    emit_output branch "${BASE_BRANCH}"
    emit_output head_sha "$(git rev-parse HEAD)"
    emit_output pr_number ""
    exit 0
  fi
fi

# 3) Inspeciona o estado REAL da branch remota (nunca pressupõe tracking ref local em checkout shallow).
set +e
LS_REMOTE_OUT="$(git ls-remote --exit-code --heads origin "refs/heads/${BRANCH}" 2>&1)"
LS_REMOTE_RC=$?
set -e

BRANCH_ACTION=""
REMOTE_SHA=""

if [[ "${LS_REMOTE_RC}" -eq 2 ]]; then
  echo "[info] Branch remota '${BRANCH}' não existe. Criando e publicando com git push normal (sem --force)."
  if git rev-parse --verify --quiet "refs/heads/${BRANCH}" >/dev/null; then
    echo "[erro] Branch local '${BRANCH}' já existe inesperadamente antes da criação. Interrompendo sem sobrescrever." >&2
    exit 1
  fi
  git config user.name "github-actions[bot]"
  git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
  git checkout -b "${BRANCH}"
  git add -- "${TARGET_PATH}"
  git commit -m "chore(kaggle-worker): promote verified requirements.lock from Run ${RUN_ID}"
  git push -u origin "HEAD:refs/heads/${BRANCH}"
  BRANCH_ACTION="created_and_pushed"
elif [[ "${LS_REMOTE_RC}" -eq 0 ]]; then
  REMOTE_SHA="$(printf '%s\n' "${LS_REMOTE_OUT}" | awk 'NR==1 {print $1}')"
  echo "[info] Branch remota '${BRANCH}' já existe em ${REMOTE_SHA}. Validando conteúdo e histórico antes de reutilizar..."
  git fetch --no-tags --depth=1 origin "refs/heads/${BRANCH}:refs/remotes/origin/${BRANCH}"
  if ! git cat-file -e "refs/remotes/origin/${BRANCH}:${TARGET_PATH}" 2>/dev/null; then
    echo "[erro] Branch remota '${BRANCH}' (${REMOTE_SHA}) existe, mas NÃO contém '${TARGET_PATH}'. Branch preservada sem sobrescrita." >&2
    exit 1
  fi
  REMOTE_LOCK_SHA256="$(sha256_git_blob "refs/remotes/origin/${BRANCH}:${TARGET_PATH}")"
  if [[ "${REMOTE_LOCK_SHA256}" != "${LOCK_SHA256}" ]]; then
    echo "[erro] Branch remota '${BRANCH}' (${REMOTE_SHA}) contém '${TARGET_PATH}' com SHA-256 diferente!" >&2
    echo "       Esperado: ${LOCK_SHA256}" >&2
    echo "       Remoto:   ${REMOTE_LOCK_SHA256}" >&2
    echo "       Ação: interrompido sem sobrescrever nem executar force push." >&2
    exit 1
  fi
  COMPARE_JSON="$(gh api "repos/${REPO}/compare/${BASE_BRANCH}...${BRANCH}")"
  COMPARE_JSON="${COMPARE_JSON}" python3 - "${TARGET_PATH}" "${BRANCH}" "${REMOTE_SHA}" <<'PY'
import json, os, sys

target_path, branch, remote_sha = sys.argv[1], sys.argv[2], sys.argv[3]
data = json.loads(os.environ["COMPARE_JSON"])
status = data.get("status")
ahead_by = data.get("ahead_by", 0)
behind_by = data.get("behind_by", 0)
files = [f.get("filename") for f in data.get("files", [])]
print(f"[info] compare {branch} ({remote_sha}): status={status} ahead_by={ahead_by} behind_by={behind_by} files={files}")
if status in ("behind", "identical") or ahead_by < 1:
    print(f"[erro] Branch remota '{branch}' não possui commits à frente da base (status={status}, ahead_by={ahead_by}). Branch preservada sem sobrescrita.", file=sys.stderr)
    sys.exit(1)
if files != [target_path]:
    print(f"[erro] Branch remota '{branch}' altera arquivos além de '{target_path}': {files}. Branch preservada sem sobrescrita.", file=sys.stderr)
    sys.exit(1)
PY
  echo "[ok] Branch remota '${BRANCH}' (${REMOTE_SHA}) contém exatamente o requirements.lock validado e nenhum arquivo extra. Reutilizando branch."
  BRANCH_ACTION="reused_existing"
else
  echo "[erro] Falha ao consultar branch remota '${BRANCH}' (git ls-remote exit=${LS_REMOTE_RC}): ${LS_REMOTE_OUT}" >&2
  exit "${LS_REMOTE_RC}"
fi

if [[ "${BRANCH_ACTION}" == "reused_existing" ]]; then
  HEAD_SHA="${REMOTE_SHA}"
else
  HEAD_SHA="$(git rev-parse HEAD)"
fi
emit_output branch "${BRANCH}"
emit_output head_sha "${HEAD_SHA}"

# 4) Verifica se já existe Pull Request aberta para a branch (idempotência).
OPEN_PRS_JSON="$(gh pr list --repo "${REPO}" --head "${BRANCH}" --state open --json number,url)"
OPEN_PR_INFO="$(OPEN_PRS_JSON="${OPEN_PRS_JSON}" python3 - <<'PY'
import json, os
prs = json.loads(os.environ["OPEN_PRS_JSON"])
if prs:
    pr = prs[0]
    print(f"{pr.get('number')}\t{pr.get('url')}")
PY
)"

if [[ -n "${OPEN_PR_INFO}" ]]; then
  IFS=$'\t' read -r PR_NUMBER PR_URL <<< "${OPEN_PR_INFO}"
  echo "[ok] Pull Request aberta já existe para '${BRANCH}': #${PR_NUMBER} (${PR_URL}). Nenhuma PR duplicada criada."
  append_summary \
    "### Resultado da Promoção" \
    "- Ação na branch: \`${BRANCH_ACTION}\` (\`${BRANCH}\`)" \
    "- Pull Request reutilizada: #${PR_NUMBER} (${PR_URL})" \
    "- SHA-256: \`${LOCK_SHA256}\`" \
    "- Merge automático: \`não realizado\`"
  emit_output status "pr_reused"
  emit_output pr_number "${PR_NUMBER}"
  exit 0
fi

# Registra eventuais PRs fechadas anteriormente apenas como contexto diagnóstico.
CLOSED_PRS_JSON="$(gh pr list --repo "${REPO}" --head "${BRANCH}" --state closed --json number,url,state)"
CLOSED_NOTE="$(CLOSED_PRS_JSON="${CLOSED_PRS_JSON}" python3 - <<'PY'
import json, os
prs = json.loads(os.environ["CLOSED_PRS_JSON"])
if prs:
    print(", ".join(f"#{p.get('number')} ({p.get('url')})" for p in prs[:5]))
PY
)"
if [[ -n "${CLOSED_NOTE}" ]]; then
  echo "[info] PR(s) fechada(s) anteriormente para '${BRANCH}': ${CLOSED_NOTE}"
fi

# 5) Cria a Pull Request revisável (nunca realiza merge automático).
PR_BODY="$(printf 'Promoção exata (byte-a-byte, sem regenerar nem alterar hashes) de `%s` a partir do Run oficial `%s`.\n\n- **Run oficial:** https://github.com/%s/actions/runs/%s\n- **Artefato:** `%s`\n- **Branch:** `%s` (`%s`)\n- **SHA-256:** `%s`\n- **Tamanho:** `%s` bytes\n- **Pacotes fixados:** `%s`\n- **Entradas `--hash=sha256:`:** `%s`\n- **Validação:** `RUN_PIP_DRY_RUN=1 bash kaggle_worker/scripts/verify_lock.sh` aprovado.\n- **Merge automático:** não realizado (revisão obrigatória).\n' "${TARGET_PATH}" "${RUN_ID}" "${REPO}" "${RUN_ID}" "${ARTIFACT_NAME}" "${BRANCH}" "${BRANCH_ACTION}" "${LOCK_SHA256}" "${LOCK_BYTES}" "${LOCK_PKGS}" "${LOCK_HASHES}")"

set +e
PR_CREATE_OUT="$(gh pr create --repo "${REPO}" --base "${BASE_BRANCH}" --head "${BRANCH}" \
  --title "chore(kaggle-worker): include verified requirements.lock (Run ${RUN_ID})" \
  --body "${PR_BODY}" 2>&1)"
PR_CREATE_RC=$?
set -e

if [[ "${PR_CREATE_RC}" -ne 0 ]]; then
  echo "[erro] Falha ao criar Pull Request para '${BRANCH}' (rc=${PR_CREATE_RC}):" >&2
  echo "${PR_CREATE_OUT}" >&2
  echo "[dica] Se o erro mencionar permissão do GitHub Actions, verifique Settings -> Actions -> General -> Workflow permissions -> 'Allow GitHub Actions to create and approve pull requests'." >&2
  exit "${PR_CREATE_RC}"
fi

echo "[ok] Pull Request criada com sucesso: ${PR_CREATE_OUT}"
append_summary \
  "### Resultado da Promoção" \
  "- Ação na branch: \`${BRANCH_ACTION}\` (\`${BRANCH}\`)" \
  "- Pull Request criada: ${PR_CREATE_OUT}" \
  "- SHA-256: \`${LOCK_SHA256}\` (\`${LOCK_BYTES}\` bytes, \`${LOCK_PKGS}\` pacotes, \`${LOCK_HASHES}\` hashes)" \
  "- Merge automático: \`não realizado\`"

emit_output status "pr_created"
emit_output pr_number "$(printf '%s' "${PR_CREATE_OUT}" | sed -n 's#.*/pull/\([0-9][0-9]*\).*#\1#p')"
