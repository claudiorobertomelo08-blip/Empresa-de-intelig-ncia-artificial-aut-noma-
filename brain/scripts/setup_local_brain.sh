#!/usr/bin/env bash
# Prepara o ambiente local do cerebro OpenCode + Ollama (Qwen3-1.7B).
# Seguro por padrao: DRY_RUN=1 apenas inspeciona e imprime os comandos sem alterar o sistema.
# Para executar instalacao de modelo/criacao da variante 32k em maquina local com RAM >= 8 GB:
#   DRY_RUN=0 bash brain/scripts/setup_local_brain.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${REPO_ROOT}"

DRY_RUN="${DRY_RUN:-1}"
BASE_MODEL="${OLLAMA_BASE_MODEL:-qwen3:1.7b}"
TARGET_MODEL="${OLLAMA_MODEL:-qwen3-1.7b-32k}"
OLLAMA_URL="${OLLAMA_BASE_URL:-http://127.0.0.1:11434}"
OPENCODE_URL="${OPENCODE_SERVER_URL:-http://127.0.0.1:4096}"
MODELFILE="brain/ollama/Modelfile.qwen3-1.7b-32k"

echo "[brain] DRY_RUN=${DRY_RUN} | base=${BASE_MODEL} | target=${TARGET_MODEL}"
echo "[brain] ollama_url=${OLLAMA_URL} | opencode_url=${OPENCODE_URL}"

if [[ ! -f "${MODELFILE}" ]]; then
  echo "[erro] Modelfile ausente: ${MODELFILE}" >&2
  exit 1
fi

check_cmd() {
  local name="$1"
  if command -v "${name}" >/dev/null 2>&1; then
    echo "[ok] ${name}=$(command -v "${name}")"
    return 0
  fi
  echo "[ausente] ${name} nao encontrado no PATH."
  return 1
}

HAS_OLLAMA=0
HAS_OPENCODE=0
check_cmd ollama && HAS_OLLAMA=1 || true
check_cmd opencode && HAS_OPENCODE=1 || true

if [[ -r /proc/meminfo ]]; then
  MEM_MB="$(awk '/MemTotal:/ {print int($2/1024)}' /proc/meminfo)"
  echo "[info] RAM total detectada: ${MEM_MB} MB (recomendado >= 8192 MB para 32K num_ctx)."
fi

if [[ "${DRY_RUN}" == "1" ]]; then
  echo "[dry-run] Comandos para preparar localmente (zero provedores pagos):"
  echo "  1) ollama serve"
  echo "  2) ollama pull ${BASE_MODEL}"
  echo "  3) ollama create ${TARGET_MODEL} -f ${MODELFILE}"
  echo "  4) opencode serve --hostname 127.0.0.1 --port 4096"
  echo "  5) Conferir com: bash brain/scripts/check_brain_runtime.sh (sem enviar conversa; se usar senha no OpenCode, configure OPENCODE_SERVER_PASSWORD no ambiente privado)"
  exit 0
fi

if [[ "${HAS_OLLAMA}" -ne 1 ]]; then
  echo "[erro] Instale Ollama localmente antes de executar com DRY_RUN=0." >&2
  exit 1
fi

if ! curl -sf --max-time 3 "${OLLAMA_URL}/api/tags" >/dev/null 2>&1; then
  echo "[erro] Ollama nao responde em ${OLLAMA_URL}. Inicie 'ollama serve' em outro terminal." >&2
  exit 1
fi

ollama pull "${BASE_MODEL}"
ollama create "${TARGET_MODEL}" -f "${MODELFILE}"
echo "[ok] Modelo ${TARGET_MODEL} pronto no Ollama local."

if [[ "${HAS_OPENCODE}" -ne 1 ]]; then
  echo "[aviso] OpenCode CLI ausente. Instale opencode e inicie: opencode serve --hostname 127.0.0.1 --port 4096"
fi
