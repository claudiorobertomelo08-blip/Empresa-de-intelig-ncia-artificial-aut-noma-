#!/usr/bin/env bash
# Verifica a integridade básica de requirements.lock antes de uso no Kaggle.
# - Garante que não é um template.
# - Garante que todos os pacotes têm versão exata (==) e ao menos um --hash=sha256:.
# - Opcionalmente executa dry-run do pip com --require-hashes quando RUN_PIP_DRY_RUN=1.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
REQ_LOCK="${ROOT_DIR}/requirements.lock"
RUN_PIP_DRY_RUN="${RUN_PIP_DRY_RUN:-0}"

if [[ ! -f "${REQ_LOCK}" ]]; then
  echo "[erro] requirements.lock ainda não foi gerado." >&2
  echo "       Consulte requirements.lock.TEMPLATE e execute scripts/generate_lock.sh em ambiente autorizado." >&2
  exit 1
fi

if grep -q "NÃO É UM LOCKFILE VÁLIDO" "${REQ_LOCK}"; then
  echo "[erro] requirements.lock ainda contém o aviso de template inválido." >&2
  exit 1
fi

if grep -q "WARNING: The following packages were not pinned" "${REQ_LOCK}"; then
  echo "[erro] requirements.lock contém pacotes não fixados (aviso do pip-compile); regenere com generate_lock.sh (--allow-unsafe)." >&2
  exit 1
fi

python3 - "${REQ_LOCK}" <<'PY'
import re
import sys
from pathlib import Path

path = Path(sys.argv[1])
lines = path.read_text(encoding="utf-8").splitlines()

pkgs = []
current = None
hashes_for_current = 0

for raw in lines:
    line = raw.strip()
    if not line or line.startswith("#"):
        continue
    if line.startswith("--hash=sha256:"):
        digest = line.split(":", 1)[1].rstrip("\\").strip()
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            print(f"[erro] Hash SHA-256 inválido: {line}", file=sys.stderr)
            sys.exit(1)
        hashes_for_current += 1
        continue
    if line.startswith("--"):
        continue

    if current is not None:
        pkgs.append((current, hashes_for_current))
    clean = line.rstrip("\\").strip()
    if "==" not in clean:
        print(f"[erro] Dependência sem versão exata (==): {clean}", file=sys.stderr)
        sys.exit(1)
    current = clean
    hashes_for_current = 0

if current is not None:
    pkgs.append((current, hashes_for_current))

if not pkgs:
    print("[erro] Nenhum pacote encontrado em requirements.lock.", file=sys.stderr)
    sys.exit(1)

missing_hashes = [p for p, count in pkgs if count == 0]
if missing_hashes:
    print(f"[erro] Pacotes sem --hash=sha256: {missing_hashes}", file=sys.stderr)
    sys.exit(1)

required_pins = {"gui-agents==0.3.2", "playwright==1.66.1", "pyvirtualdisplay==3.0"}
found_lower = {p.lower() for p, _ in pkgs}
missing_pins = required_pins - found_lower
if missing_pins:
    print(f"[erro] Pins obrigatórios ausentes: {sorted(missing_pins)}", file=sys.stderr)
    sys.exit(1)

found_names = {re.sub(r"[-_.]+", "-", p.split("==", 1)[0]).lower() for p, _ in pkgs}
if "modelscope" in found_names and "setuptools" not in found_names:
    print(
        "[erro] modelscope está fixado no lockfile sem setuptools fixado com hashes "
        "(regenere com scripts/generate_lock.sh usando --allow-unsafe).",
        file=sys.stderr,
    )
    sys.exit(1)

print(f"[ok] {len(pkgs)} pacotes fixados com hashes SHA-256 sintaticamente válidos.")
PY

if [[ "${RUN_PIP_DRY_RUN}" == "1" ]]; then
  python3 - <<'PY'
import sys
maj, min_ = sys.version_info[:2]
if (maj, min_) not in ((3, 11), (3, 12)):
    print(
        f"[erro] Python {maj}.{min_} incompatível com a política (3.11/3.12) para dry-run.",
        file=sys.stderr,
    )
    sys.exit(1)
PY
  if ! python3 -m pip --version >/dev/null 2>&1; then
    echo "[erro] 'pip' indisponível neste ambiente; não é possível executar dry-run." >&2
    exit 1
  fi
  echo "[lock] Executando dry-run do pip com --require-hashes --no-deps..."
  python3 -m pip install --dry-run --require-hashes --no-deps -r "${REQ_LOCK}"
  echo "[lock] Executando dry-run de resolução completa com --require-hashes (sem --no-deps)..."
  python3 -m pip install --dry-run --require-hashes -r "${REQ_LOCK}"
  echo "[ok] Dry-run concluído."
else
  echo "[info] Dry-run do pip não executado (defina RUN_PIP_DRY_RUN=1 em ambiente autorizado)."
fi
