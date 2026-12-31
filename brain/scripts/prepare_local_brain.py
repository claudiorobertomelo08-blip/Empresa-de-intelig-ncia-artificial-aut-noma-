#!/usr/bin/env python3
"""Assistente local multiplataforma de preparacao do cerebro (Windows, Linux e macOS).

Garantias obrigatorias:
- NAO instala programas, NAO baixa modelos e NAO altera arquivos protegidos (`opencode.json`).
- NAO executa `--live-chat`, NAO cria sessoes OpenCode e NAO envia mensagens ao Qwen.
- NAO executa comandos destrutivos, shell arbitrario, subprocessos, eval ou exec.
- NAO expoe senhas ou tokens; grava evidencia sanitizada somente com `--save-evidence`.
- Classifica cada componente estritamente nos 5 estados oficiais:
  PRONTO, AUSENTE, INDISPONÍVEL, CONFIGURAÇÃO INVÁLIDA e NÃO COMPROVADO.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from brain.memory import build_memory_overview  # noqa: E402
from brain.opencode_bridge import (  # noqa: E402
    READINESS_INVALID,
    READINESS_MISSING,
    READINESS_READY,
    READINESS_UNAVAILABLE,
    READINESS_UNPROVEN,
    run_brain_diagnostics,
    save_sanitized_h3_evidence,
)

_DEFAULT_EPISODES_DIR = REPO_ROOT / ".runtime" / "memsearch_episodes"


def _os_family(os_name: str) -> str:
    lowered = (os_name or "").strip().lower()
    if lowered == "windows":
        return "windows"
    if lowered == "darwin":
        return "macos"
    return "linux"


def _official_remediation_steps(report: dict[str, Any]) -> list[dict[str, str]]:
    """Gera orientacoes oficiais e gratuitas conforme SO e pendencias reais."""
    pre = report.get("prerequisites") if isinstance(report.get("prerequisites"), dict) else {}
    hw = pre.get("hardware_profile") if isinstance(pre.get("hardware_profile"), dict) else {}
    items = report.get("component_readiness") or []
    by_id = {str(i.get("id")): str(i.get("status")) for i in items if isinstance(i, dict)}
    os_fam = _os_family(str(pre.get("os") or ""))
    steps: list[dict[str, str]] = []

    if by_id.get("python_and_dependencies") != READINESS_READY:
        cmd = (
            "Instale Python 3.11+ pelo site oficial python.org (marque 'Add Python to PATH')."
            if os_fam == "windows"
            else "Instale Python 3.11+ pelo gerenciador oficial do sistema (ex.: sudo apt install python3)."
        )
        steps.append({"component": "Python 3.11+", "status": by_id.get("python_and_dependencies", READINESS_INVALID), "action": cmd})

    profile_id = str(hw.get("profile_id") or "unknown")
    if profile_id in ("insufficient_for_local_llm", "insufficient_disk"):
        steps.append(
            {
                "component": "Hardware / RAM / Disco",
                "status": by_id.get("hardware_and_context", READINESS_INVALID),
                "action": str(hw.get("guidance") or "Verifique RAM e espaco livre antes de prosseguir."),
            }
        )
        return steps

    if by_id.get("ollama_service") == READINESS_MISSING:
        install = (
            "Baixe o instalador oficial gratuito em https://ollama.com/download/windows e conclua a instalacao. Depois feche e reabra o PowerShell."
            if os_fam == "windows"
            else "Siga a instalacao oficial gratuita em https://ollama.com/download e depois reabra o Terminal."
        )
        steps.append({"component": "Instalar Ollama", "status": READINESS_MISSING, "action": install})
    elif by_id.get("ollama_service") == READINESS_UNAVAILABLE:
        steps.append(
            {
                "component": "Iniciar Ollama",
                "status": READINESS_UNAVAILABLE,
                "action": "Abra um Terminal/PowerShell dedicado e execute: ollama serve",
            }
        )

    if by_id.get("qwen_model") in (READINESS_MISSING, READINESS_UNAVAILABLE):
        if hw.get("safe_for_32k"):
            modelfile_path = "brain\\ollama\\Modelfile.qwen3-1.7b-32k" if os_fam == "windows" else "brain/ollama/Modelfile.qwen3-1.7b-32k"
            steps.append(
                {
                    "component": "Preparar modelo Qwen3-1.7B (32K)",
                    "status": by_id.get("qwen_model", READINESS_MISSING),
                    "action": f"Em outro Terminal/PowerShell (com Ollama ligado): ollama pull qwen3:1.7b && ollama create qwen3-1.7b-32k -f {modelfile_path}",
                }
            )
        else:
            steps.append(
                {
                    "component": "Preparar modelo Qwen3-1.7B (perfil 8K seguro)",
                    "status": by_id.get("qwen_model", READINESS_MISSING),
                    "action": (
                        "Sua RAM esta abaixo de 8 GB: NAO crie a variante 32K aqui. "
                        "Feche programas pesados e baixe apenas a base experimental: ollama pull qwen3:1.7b "
                        "(ou use uma maquina com >= 8 GB de RAM para o modo 32K completo)."
                    ),
                }
            )

    if by_id.get("opencode_cli") == READINESS_MISSING:
        install_oc = (
            "Instale o OpenCode oficial gratuito conforme a documentacao em https://opencode.ai/docs e depois feche e reabra o PowerShell."
            if os_fam == "windows"
            else "Instale o OpenCode oficial gratuito conforme https://opencode.ai/docs e depois reabra o Terminal."
        )
        steps.append({"component": "Instalar OpenCode CLI", "status": READINESS_MISSING, "action": install_oc})

    oc_state = str((report.get("status") or {}).get("opencode", {}).get("healthy"))
    if oc_state != "True" and by_id.get("opencode_cli") == READINESS_READY:
        steps.append(
            {
                "component": "Iniciar OpenCode (somente loopback)",
                "status": READINESS_UNAVAILABLE,
                "action": "Abra um Terminal/PowerShell dedicado na pasta do projeto e execute: opencode serve --hostname 127.0.0.1 --port 4096",
            }
        )

    if by_id.get("provider_configuration") != READINESS_READY:
        steps.append(
            {
                "component": "Configuracao do provedor (opencode.json)",
                "status": by_id.get("provider_configuration", READINESS_INVALID),
                "action": "Nao edite manualmente sem orientacao; envie este relatorio para revisao.",
            }
        )

    if by_id.get("local_endpoints_and_ports") == READINESS_INVALID:
        steps.append(
            {
                "component": "Endpoints locais",
                "status": READINESS_INVALID,
                "action": "Use apenas enderecos locais (127.0.0.1 / localhost) ou HTTPS valido. HTTP remoto e bloqueado por seguranca.",
            }
        )

    if by_id.get("opencode_to_ollama_link") == READINESS_UNPROVEN:
        h3_cmd = (
            "powershell -ExecutionPolicy Bypass -File brain\\scripts\\check_brain_runtime.ps1 -LiveChat"
            if os_fam == "windows"
            else "bash brain/scripts/check_brain_runtime.sh --live-chat"
        )
        steps.append(
            {
                "component": "Futura homologacao H3 (somente com autorizacao expressa)",
                "status": READINESS_UNPROVEN,
                "action": f"Apos todos os servicos estarem ativos e permissoes revisadas, execute: {h3_cmd}",
            }
        )

    return steps


def build_preparation_plan(*, include_evidence_path: Path | None = None) -> dict[str, Any]:
    """Executa diagnostico somente leitura e monta plano guiado para Windows/Linux/macOS."""
    mem = build_memory_overview(_DEFAULT_EPISODES_DIR)
    report = run_brain_diagnostics(include_live_chat=False, memory_overview=mem)
    report["memory"] = mem
    pre = report.get("prerequisites") if isinstance(report.get("prerequisites"), dict) else {}
    hw = pre.get("hardware_profile") if isinstance(pre.get("hardware_profile"), dict) else {}
    remediation = _official_remediation_steps(report)
    os_fam = _os_family(str(pre.get("os") or ""))
    ready_for_future_h3 = bool(
        report.get("overall_state") == "services_available_unverified"
        and (report.get("opencode_config_check") or {}).get("valid") is True
        and bool(hw.get("safe_for_8k_experimental"))
    )
    out: dict[str, Any] = {
        "schema_version": "1",
        "assistant_mode": "read_only_preparation",
        "live_chat_executed": False,
        "opencode_json_modified": False,
        "os_family": os_fam,
        "overall_state": report.get("overall_state"),
        "ready_for_future_h3_authorization": ready_for_future_h3,
        "hardware_profile": hw,
        "component_readiness": report.get("component_readiness", []),
        "remediation_steps": remediation,
        "safe_shutdown_note": "Para parar com seguranca, pressione Ctrl+C no terminal do OpenCode e no terminal do Ollama.",
        "report": report,
    }
    if include_evidence_path is not None:
        out["evidence_file"] = str(include_evidence_path)
    return out


def format_plan_text(plan: dict[str, Any]) -> str:
    rep = plan.get("report", {})
    pre = rep.get("prerequisites", {})
    hw = plan.get("hardware_profile", {})
    lines = [
        "=== ASSISTENTE DE PREPARACAO DO CEREBRO (SOMENTE LEITURA) ===",
        f"Sistema detectado   : {pre.get('os')} {pre.get('os_release')} ({pre.get('arch')}) [perfil={plan.get('os_family')}]",
        f"Python              : {pre.get('python_version')}",
        f"RAM / Disco livre   : {pre.get('ram_total_mb')} MB / {pre.get('disk_free_mb')} MB",
        f"Capacidade local    : {hw.get('label')} ({hw.get('profile_id')})",
        f"Orientacao hardware : {hw.get('guidance')}",
        f"Estado geral        : {plan.get('overall_state')}",
        f"Pronto p/ pedir H3? : {'SIM (aguarda autorizacao expressa e revisao de permissoes)' if plan.get('ready_for_future_h3_authorization') else 'NAO (resolva as pendencias abaixo)'}",
        "Conversa real H3    : NAO executada por este assistente",
        "",
        "Status dos componentes (5 estados oficiais):",
    ]
    for item in plan.get("component_readiness", []):
        lines.append(f"  - [{item.get('status')}] {item.get('component')}: {item.get('detail')}")

    steps = plan.get("remediation_steps") or []
    if steps:
        lines.append("")
        lines.append("Proximos passos recomendados (sem alterar opencode.json):")
        for idx, step in enumerate(steps, start=1):
            lines.append(f"  {idx}. [{step['status']}] {step['component']}: {step['action']}")

    if plan.get("evidence_file"):
        lines.append("")
        lines.append(f"Evidencia sanitizada salva em: {plan['evidence_file']}")

    lines.append("")
    lines.append(f"Encerramento seguro : {plan.get('safe_shutdown_note')}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Assistente somente leitura de preparacao local do cerebro (Windows/Linux/macOS). Nunca executa --live-chat."
    )
    parser.add_argument("--json", action="store_true", help="Exibe resultado em JSON.")
    parser.add_argument("--interactive", action="store_true", help="Permite repetir o diagnostico apos instalar/iniciar componentes.")
    parser.add_argument(
        "--save-evidence",
        action="store_true",
        help="Salva evidencia sanitizada em .runtime/h3_evidence/ (zero segredos).",
    )
    args = parser.parse_args(argv)

    while True:
        plan = build_preparation_plan()
        if args.save_evidence:
            evidence_path = save_sanitized_h3_evidence(plan["report"])
            plan["evidence_file"] = str(evidence_path)

        if args.json:
            print(json.dumps(plan, indent=2, ensure_ascii=False))
        else:
            print(format_plan_text(plan))

        if not args.interactive:
            return 0 if plan["ready_for_future_h3_authorization"] else 10

        try:
            choice = input("\nPressione ENTER para verificar novamente ou digite 's' para sair: ").strip().lower()
        except EOFError:
            return 0 if plan["ready_for_future_h3_authorization"] else 10
        if choice in ("s", "q", "sair", "quit"):
            return 0 if plan["ready_for_future_h3_authorization"] else 10


if __name__ == "__main__":
    raise SystemExit(main())
