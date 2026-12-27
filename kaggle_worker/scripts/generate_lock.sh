#!/usr/bin/env bash
# Gera requirements.lock com versões transitivas fixadas e hashes SHA-256.
#
# ATENÇÃO:
# - Execute SOMENTE em um ambiente Linux x86_64 com a mesma versão minor de Python
#   da imagem Kaggle (confirmada pelo preflight.py).
# - Requer `pip-tools` instalado apenas no ambiente de build (não no runtime).
# - NÃO execute se não houver autorização explícita para acessar o PyPI.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
REQ_IN="${ROOT_DIR}/requirements.in"
REQ_LOCK="${ROOT_DIR}/requirements.lock"

if [[ ! -f "${REQ_IN}" ]]; then
  echo "[erro] Arquivo não encontrado: ${REQ_IN}" >&2
  exit 1
fi

if ! command -v pip-compile >/dev/null 2>&1; then
  echo "[erro] 'pip-compile' não encontrado. Instale pip-tools em um venv de build autorizado:" >&2
  echo "       python3 -m venv .venv-lock && .venv-lock/bin/pip install pip-tools" >&2
  exit 1
fi

echo "[lock] Python: $(python3 --version)"
echo "[lock] pip:    $(python3 -m pip --version)"
echo "[lock] Gerando ${REQ_LOCK} com --generate-hashes..."

pip-compile \
  --generate-hashes \
  --strip-extras \
  --no-emit-index-url \
  --output-file="${REQ_LOCK}" \
  "${REQ_IN}"

echo "[lock] Arquivo gerado: ${REQ_LOCK}"
echo "[lock] Execute agora: bash scripts/verify_lock.sh"
