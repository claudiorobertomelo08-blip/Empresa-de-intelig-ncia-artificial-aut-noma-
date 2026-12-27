#!/usr/bin/env bash
# Instalação declarativa de dependências de sistema para o Kaggle Worker (Debian/Ubuntu).
# NÃO executar fora de um ambiente Linux autorizado (ex.: sessão Kaggle).
# Não executa comandos de rede além do APT oficial do ambiente.

set -euo pipefail

# Fail-closed: por padrão executa apenas verificação (DRY_RUN=1).
# O notebook-base passa DRY_RUN=0 explicitamente quando RUN_SYSTEM_INSTALL=True e SAFE_PREP_MODE=False.
DRY_RUN="${DRY_RUN:-1}"

SYSTEM_PACKAGES=(
  "xvfb"
  "x11-utils"
  "xauth"
  "scrot"
  "gnome-screenshot"
  "python3-tk"
  "python3-dev"
  "libglib2.0-0"
  "libnss3"
  "libnspr4"
  "libatk1.0-0"
  "libatk-bridge2.0-0"
  "libcups2"
  "libdrm2"
  "libxkbcommon0"
  "libxcomposite1"
  "libxdamage1"
  "libxfixes3"
  "libxrandr2"
  "libgbm1"
  "libasound2"
  "libpango-1.0-0"
  "libcairo2"
  "libx11-xcb1"
  "fonts-liberation"
)

echo "[kaggle-worker] Verificando dependências de sistema (${#SYSTEM_PACKAGES[@]} pacotes)..."

MISSING=()
for pkg in "${SYSTEM_PACKAGES[@]}"; do
  if ! dpkg -s "${pkg}" >/dev/null 2>&1; then
    MISSING+=("${pkg}")
  fi
done

if [[ ${#MISSING[@]} -eq 0 ]]; then
  echo "[kaggle-worker] Todas as dependências de sistema já estão presentes."
  exit 0
fi

echo "[kaggle-worker] Pacotes ausentes (${#MISSING[@]}): ${MISSING[*]}"

if [[ "${DRY_RUN}" == "1" ]]; then
  echo "[kaggle-worker] DRY_RUN=1 — nenhuma instalação executada."
  exit 0
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y --no-install-recommends "${MISSING[@]}"

echo "[kaggle-worker] Dependências de sistema instaladas com sucesso."
echo "[kaggle-worker] Próximo passo: instalar requirements.lock e executar 'python3 -m playwright install chromium'."
