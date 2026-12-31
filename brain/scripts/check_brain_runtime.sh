#!/usr/bin/env bash
# Verificacao SOMENTE LEITURA e nao destrutiva do runtime OpenCode + Ollama (Qwen3-1.7B).
#
# Garantias:
# - NAO instala programas.
# - NAO baixa modelos.
# - NAO inicia servicos.
# - NAO altera configuracoes do sistema nem expoe segredos.
#
# Uso:
#   bash brain/scripts/check_brain_runtime.sh             # apenas verifica pre-requisitos e servicos
#   bash brain/scripts/check_brain_runtime.sh --live-chat # tambem envia 1 mensagem segura ao OpenCode

set -euo pipefail

LIVE_CHAT="false"
SAVE_EVIDENCE="false"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --help|-h)
      cat <<'HELP'
Uso seguro (somente leitura):
  bash brain/scripts/check_brain_runtime.sh                 # diagnostico sem enviar conversa
  bash brain/scripts/check_brain_runtime.sh --save-evidence # salva evidencia sanitizada em .runtime/h3_evidence/
  bash brain/scripts/check_brain_runtime.sh --live-chat     # futura homologacao H3 (1 mensagem segura)

Codigos de saida:
  0  = conversa real verificada com Ollama + Qwen e sem ferramentas acionadas
  10 = pendencia, servico offline, modelo nao verificado ou falha de comunicacao
  2  = argumento invalido
HELP
      exit 0
      ;;
    --live-chat)
      LIVE_CHAT="true"
      ;;
    --save-evidence)
      SAVE_EVIDENCE="true"
      ;;
    *)
      echo "[uso] bash brain/scripts/check_brain_runtime.sh [--live-chat] [--save-evidence] [--help]" >&2
      exit 2
      ;;
  esac
  shift
done

if ! command -v python3 >/dev/null 2>&1; then
  echo "[erro] python3 nao encontrado no PATH." >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${REPO_ROOT}"

echo "[brain-check] Modo somente leitura | live_chat=${LIVE_CHAT} | save_evidence=${SAVE_EVIDENCE}"
echo "[brain-check] Repositorio: ${REPO_ROOT}"

PAYLOAD="{\"include_live_chat\": ${LIVE_CHAT}, \"save_evidence\": ${SAVE_EVIDENCE}}"
if ! REPORT="$(printf '%s' "${PAYLOAD}" | python3 -m brain.cli diagnose)"; then
  echo "[erro] Falha ao executar diagnostico (brain.cli diagnose). Verifique variaveis de ambiente ou instalacao Python." >&2
  exit 1
fi

python3 - 3<<<"${REPORT}" <<'PY'
import json
import os
import sys

with os.fdopen(3, "r", encoding="utf-8") as fh:
    data = json.load(fh)
pre = data.get("prerequisites", {})
oc = data.get("status", {}).get("opencode", {})
ol = data.get("status", {}).get("ollama", {})
probe = data.get("probe", {})
mem = data.get("memory", {})

print("\n=== DIAGNOSTICO DO CEREBRO (OpenCode + Ollama + Qwen3-1.7B) ===")
print(f"Estado geral       : {data.get('overall_state')}")
print(f"Resumo             : {data.get('diagnostic_summary')}")
print(f"SO / Arquitetura   : {pre.get('os')} {pre.get('os_release')} ({pre.get('arch')})")
print(f"Python             : {pre.get('python_version')}")
hw = pre.get("hardware_profile") or {}
print(f"RAM total (MB)     : {pre.get('ram_total_mb')} (recomendado >= {pre.get('ram_recommended_mb')})")
print(f"Disco livre (MB)   : {pre.get('disk_free_mb')} (recomendado >= {pre.get('disk_recommended_mb')})")
if hw:
    print(f"Perfil hardware    : {hw.get('label')} ({hw.get('profile_id')})")
print(f"Binario ollama     : {'encontrado' if pre.get('ollama_binary_found') else 'ausente'}")
print(f"Binario opencode   : {'encontrado' if pre.get('opencode_binary_found') else 'ausente'}")
print(f"opencode.json      : {'ok' if pre.get('opencode_config_exists') else 'ausente'}")
print(f"Modelfile 32k      : {'ok' if pre.get('modelfile_exists') else 'ausente'}")
print(f"Ollama acessivel   : {ol.get('reachable')} ({ol.get('url')})")
print(f"Qwen no Ollama     : {data.get('qwen_confirmed_in_ollama')} (alvo={ol.get('target_model')}, base={ol.get('fallback_model')})")
print(f"OpenCode saudavel  : {oc.get('healthy')} ({oc.get('url')})")
print(f"Conversa verificada: {data.get('end_to_end_verified')}")
print(f"Modelo verificado  : {data.get('model_verified')} ({probe.get('model_check_outcome')})")
if mem:
    print(f"Memoria no chat    : {'integrada' if mem.get('brain_chat_auto_memory_integrated') else 'separada (manual)'} | episodios Markdown={mem.get('markdown_episodes_count', 0)}")

if probe.get("attempted"):
    print(f"Provedor reportado : {probe.get('provider_reported')}")
    print(f"Modelo reportado   : {probe.get('model_reported')}")
    if probe.get("latency_ms") is not None:
        print(f"Latencia (ms)      : {probe.get('latency_ms')}")
    if probe.get("tool_calls_detected"):
        print(f"Ferramentas usadas : SIM ({', '.join(probe.get('tool_call_names') or [])})")
    else:
        print("Ferramentas usadas : nao detectado")
    if probe.get("reply_preview"):
        print(f"Trecho da resposta : {probe.get('reply_preview')}")
    if probe.get("error_code"):
        print(f"Codigo de erro     : {probe.get('error_code')}")

if data.get("evidence_file"):
    print(f"Evidencia salva em : {data.get('evidence_file')}")

readiness = data.get("component_readiness") or []
if readiness:
    print("\nProntidao por componente (5 estados oficiais):")
    for item in readiness:
        print(f"  - [{item.get('status')}] {item.get('component')}: {item.get('detail')}")

warnings = pre.get("warnings") or []
if warnings:
    print("\nAvisos de pre-requisitos:")
    for w in warnings:
        print(f"  - {w}")

steps = data.get("next_steps") or []
if steps:
    print("\nProximos passos:")
    for s in steps:
        print(f"  - {s}")

if data.get("overall_state") == "conversation_verified_qwen" and not probe.get("tool_calls_detected"):
    sys.exit(0)
sys.exit(10)
PY
