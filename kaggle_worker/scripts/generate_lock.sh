#!/usr/bin/env bash
# Gera requirements.lock com versões transitivas fixadas e hashes SHA-256.
#
# ATENÇÃO:
# - Execute SOMENTE em um ambiente Linux x86_64 com Python 3.11 (preferencial) ou 3.12
#   (alternativa aceita). Python 3.10 NÃO é aceito; gui-agents==0.3.2 exige Python < 3.13.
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

python3 - <<'PY'
import sys
maj, min_ = sys.version_info[:2]
if (maj, min_) not in ((3, 11), (3, 12)):
    print(
        f"[erro] Python {maj}.{min_} não aceito pela política (3.11 preferencial, 3.12 aceito; 3.10 e >=3.13 rejeitados).",
        file=sys.stderr,
    )
    sys.exit(1)
PY

if ! python3 -m pip --version >/dev/null 2>&1; then
  echo "[erro] 'pip' não disponível neste Python ($(python3 --version))." >&2
  echo "       Instale pip / venv em ambiente Linux autorizado antes de gerar requirements.lock." >&2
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

# `--allow-unsafe` é obrigatório aqui porque `modelscope==1.40.3` declara
# dependência de runtime incondicional em `setuptools` (e `paddlepaddle==3.3.1`
# declara `setuptools; python_version >= "3.12"`). Sem `--allow-unsafe`, o
# pip-compile omite `setuptools` e emite aviso, quebrando instalações limpas
# com `--require-hashes` sem pacotes pré-instalados por acidente.
pip-compile \
  --allow-unsafe \
  --generate-hashes \
  --strip-extras \
  --no-emit-index-url \
  --output-file="${REQ_LOCK}" \
  "${REQ_IN}"

echo "[lock] Arquivo gerado: ${REQ_LOCK}"
echo "[lock] Execute agora: bash scripts/verify_lock.sh"
