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

is_valid_git_sha() {
  [[ "$1" =~ ^[0-9a-f]{40}([0-9a-f]{24})?$ ]]
}

# Valida JSON de PR (`gh pr list` ou `gh pr view`) e confirma que `headRefOid`
# coincide exatamente com o SHA real da branch remota. Falha fechada em qualquer
# ausência, ambiguidade ou divergência.
verify_pr_json_and_sha() {
  local pr_json="$1"
  local expected_sha="$2"
  local context="$3"
  PR_JSON="${pr_json}" python3 - "${expected_sha}" "${context}" <<'PY'
import json, os, re, sys

expected_sha, context = sys.argv[1], sys.argv[2]
raw = os.environ.get("PR_JSON", "").strip()
if not raw:
    print(f"[erro] ({context}) Resposta JSON da PR vazia; não é possível confirmar headRefOid.", file=sys.stderr)
    sys.exit(1)

try:
    data = json.loads(raw)
except json.JSONDecodeError as exc:
    print(f"[erro] ({context}) Resposta JSON da PR inválida: {exc}.", file=sys.stderr)
    sys.exit(1)

if isinstance(data, list):
    if len(data) == 0:
        print(f"[erro] ({context}) Nenhuma PR encontrada para confirmar SHA.", file=sys.stderr)
        sys.exit(1)
    if len(data) > 1:
        nums = [p.get("number") for p in data if isinstance(p, dict)]
        print(f"[erro] ({context}) Múltiplas PRs abertas encontradas para a branch ({nums}); abortando de forma segura.", file=sys.stderr)
        sys.exit(1)
    pr = data[0]
elif isinstance(data, dict):
    pr = data
else:
    print(f"[erro] ({context}) Formato inesperado de JSON da PR ({type(data).__name__}).", file=sys.stderr)
    sys.exit(1)

if not isinstance(pr, dict):
    print(f"[erro] ({context}) Registro de PR inválido.", file=sys.stderr)
    sys.exit(1)

number = pr.get("number")
url = pr.get("url")
head_ref_oid = pr.get("headRefOid")

if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
    print(f"[erro] ({context}) Campo 'number' inválido ou ausente na PR: {number!r}.", file=sys.stderr)
    sys.exit(1)
if not isinstance(url, str) or not url.strip():
    print(f"[erro] ({context}) Campo 'url' inválido ou ausente na PR #{number}.", file=sys.stderr)
    sys.exit(1)
if not isinstance(head_ref_oid, str) or not re.fullmatch(r"[0-9a-f]{40}([0-9a-f]{24})?", head_ref_oid):
    print(f"[erro] ({context}) Campo 'headRefOid' ausente ou inválido na PR #{number}: {head_ref_oid!r}.", file=sys.stderr)
    sys.exit(1)
if head_ref_oid != expected_sha:
    print(
        f"[erro] ({context}) Divergência de SHA na PR #{number}: "
        f"headRefOid={head_ref_oid} != branch_remota={expected_sha}. "
        f"Homologação interrompida (fail-closed).",
        file=sys.stderr,
    )
    sys.exit(1)

print(f"{number}\t{url.strip()}\t{head_ref_oid}")
PY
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
    emit_output head_sha ""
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
  LOCAL_HEAD_SHA="$(git rev-parse HEAD)"
  if ! is_valid_git_sha "${LOCAL_HEAD_SHA}"; then
    echo "[erro] SHA local inválido após commit: '${LOCAL_HEAD_SHA}'." >&2
    exit 1
  fi
  POST_PUSH_OUT="$(git ls-remote --exit-code --heads origin "refs/heads/${BRANCH}" 2>&1)"
  POST_PUSH_SHA="$(printf '%s\n' "${POST_PUSH_OUT}" | awk 'NR==1 {print $1}')"
  if ! is_valid_git_sha "${POST_PUSH_SHA}" || [[ "${POST_PUSH_SHA}" != "${LOCAL_HEAD_SHA}" ]]; then
    echo "[erro] SHA remoto após push (${POST_PUSH_SHA}) diverge do commit local (${LOCAL_HEAD_SHA})." >&2
    exit 1
  fi
  REMOTE_SHA="${POST_PUSH_SHA}"
  BRANCH_ACTION="created_and_pushed"
elif [[ "${LS_REMOTE_RC}" -eq 0 ]]; then
  REMOTE_SHA="$(printf '%s\n' "${LS_REMOTE_OUT}" | awk 'NR==1 {print $1}')"
  if ! is_valid_git_sha "${REMOTE_SHA}"; then
    echo "[erro] SHA remoto inválido para '${BRANCH}': '${REMOTE_SHA}'." >&2
    exit 1
  fi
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

EXPECTED_HEAD_SHA="${REMOTE_SHA}"
if ! is_valid_git_sha "${EXPECTED_HEAD_SHA}"; then
  echo "[erro] EXPECTED_HEAD_SHA inválido antes de consultar/criar PR: '${EXPECTED_HEAD_SHA}'." >&2
  exit 1
fi

# 4) Verifica se já existe Pull Request aberta para a branch (idempotência + confirmação de headRefOid).
OPEN_PRS_JSON="$(gh pr list --repo "${REPO}" --head "${BRANCH}" --state open --json number,url,headRefOid)"
OPEN_PR_COUNT="$(OPEN_PRS_JSON="${OPEN_PRS_JSON}" python3 - <<'PY'
import json, os, sys
raw = os.environ.get("OPEN_PRS_JSON", "").strip()
if not raw:
    print("[erro] Resposta vazia de 'gh pr list'.", file=sys.stderr)
    sys.exit(1)
try:
    prs = json.loads(raw)
except json.JSONDecodeError as exc:
    print(f"[erro] JSON inválido de 'gh pr list': {exc}.", file=sys.stderr)
    sys.exit(1)
if not isinstance(prs, list):
    print("[erro] Formato inesperado de 'gh pr list' (esperada lista).", file=sys.stderr)
    sys.exit(1)
print(len(prs))
PY
)"

if [[ "${OPEN_PR_COUNT}" -gt 0 ]]; then
  OPEN_PR_VERIFIED="$(verify_pr_json_and_sha "${OPEN_PRS_JSON}" "${EXPECTED_HEAD_SHA}" "pr_reused")"
  IFS=$'\t' read -r PR_NUMBER PR_URL CONFIRMED_HEAD_SHA <<< "${OPEN_PR_VERIFIED}"
  echo "[ok] Pull Request aberta já existe para '${BRANCH}': #${PR_NUMBER} (${PR_URL}) com headRefOid confirmado ${CONFIRMED_HEAD_SHA}. Nenhuma PR duplicada criada."
  append_summary \
    "### Resultado da Promoção" \
    "- Status: \`pr_reused\`" \
    "- Ação na branch: \`${BRANCH_ACTION}\` (\`${BRANCH}\`)" \
    "- Pull Request reutilizada: #${PR_NUMBER} (${PR_URL})" \
    "- \`head_sha\` confirmado: \`${CONFIRMED_HEAD_SHA}\`" \
    "- SHA-256: \`${LOCK_SHA256}\`" \
    "- Merge automático: \`não realizado\`"
  emit_output status "pr_reused"
  emit_output branch "${BRANCH}"
  emit_output pr_number "${PR_NUMBER}"
  emit_output head_sha "${CONFIRMED_HEAD_SHA}"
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

# Extrai referência explícita da PR criada e consulta seu headRefOid real via `gh pr view`.
PR_REF="$(PR_CREATE_OUT="${PR_CREATE_OUT}" python3 - <<'PY'
import os, re
raw = os.environ.get("PR_CREATE_OUT", "")
lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
for ln in reversed(lines):
    if re.search(r"/pull/[0-9]+", ln):
        print(ln)
        raise SystemExit(0)
if lines:
    print(lines[-1])
PY
)"
if [[ -z "${PR_REF}" ]]; then
  echo "[erro] 'gh pr create' não retornou URL/identificador da PR criada; abortando sem emitir head_sha." >&2
  exit 1
fi

set +e
CREATED_PR_JSON="$(gh pr view "${PR_REF}" --repo "${REPO}" --json number,url,headRefOid 2>&1)"
CREATED_PR_RC=$?
set -e

if [[ "${CREATED_PR_RC}" -ne 0 ]]; then
  echo "[erro] Falha ao consultar a PR criada ('${PR_REF}') para confirmar headRefOid (rc=${CREATED_PR_RC}):" >&2
  echo "${CREATED_PR_JSON}" >&2
  exit "${CREATED_PR_RC}"
fi

CREATED_PR_VERIFIED="$(verify_pr_json_and_sha "${CREATED_PR_JSON}" "${EXPECTED_HEAD_SHA}" "pr_created")"
IFS=$'\t' read -r PR_NUMBER PR_URL CONFIRMED_HEAD_SHA <<< "${CREATED_PR_VERIFIED}"

echo "[ok] Pull Request criada com sucesso: #${PR_NUMBER} (${PR_URL}) com headRefOid confirmado ${CONFIRMED_HEAD_SHA}."
append_summary \
  "### Resultado da Promoção" \
  "- Status: \`pr_created\`" \
  "- Ação na branch: \`${BRANCH_ACTION}\` (\`${BRANCH}\`)" \
  "- Pull Request criada: #${PR_NUMBER} (${PR_URL})" \
  "- \`head_sha\` confirmado: \`${CONFIRMED_HEAD_SHA}\`" \
  "- SHA-256: \`${LOCK_SHA256}\` (\`${LOCK_BYTES}\` bytes, \`${LOCK_PKGS}\` pacotes, \`${LOCK_HASHES}\` hashes)" \
  "- Merge automático: \`não realizado\`"

emit_output status "pr_created"
emit_output branch "${BRANCH}"
emit_output pr_number "${PR_NUMBER}"
emit_output head_sha "${CONFIRMED_HEAD_SHA}"
