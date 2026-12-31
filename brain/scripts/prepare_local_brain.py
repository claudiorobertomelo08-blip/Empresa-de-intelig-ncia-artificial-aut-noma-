#!/usr/bin/env python3
"""Assistente local multiplataforma de preparacao do cerebro (Windows, Linux e macOS).

Garantias obrigatorias:
- NAO instala programas, NAO baixa modelos, NAO inicia servicos e NAO altera `opencode.json`.
- NAO modifica a inicializacao do Windows e NAO cria processos.
- NAO executa `--live-chat`, NAO cria sessoes OpenCode e NAO envia mensagens ao Qwen.
- NAO executa comandos destrutivos, shell arbitrario, subprocessos, eval ou exec.
- NAO gera comandos com `&&` (compativel com Windows PowerShell 5.1 e PowerShell 7).
- NAO presume que baixar `qwen3:1.7b` resolve `opencode.json` (`ollama/qwen3-1.7b-32k`).
- NAO declara que `limit.context` do provider comprova o `num_ctx` real do Ollama.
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
    DEFAULT_FALLBACK_MODEL,
    DEFAULT_TARGET_MODEL,
    READINESS_INVALID,
    READINESS_MISSING,
    READINESS_READY,
    READINESS_UNAVAILABLE,
    READINESS_UNPROVEN,
    run_brain_diagnostics,
    save_sanitized_h3_evidence,
)

_DEFAULT_EPISODES_DIR = REPO_ROOT / ".runtime" / "memsearch_episodes"

HARDWARE_PROFILES_SUMMARY: dict[str, dict[str, Any]] = {
    "insufficient_for_local_llm": {
        "ram_range": "< 3500 MB",
        "model": None,
        "status": "NÃO PRONTO",
        "safe_to_proceed_with_official_opencode_json": False,
        "note": "RAM insuficiente para Qwen3-1.7B local (risco de travamento).",
    },
    "experimental_8k_only": {
        "ram_range": "3500 MB a 8191 MB",
        "model": "qwen3:1.7b (base)",
        "status": "NÃO PRONTO",
        "safe_to_proceed_with_official_opencode_json": False,
        "note": (
            "opencode.json seleciona globalmente 'ollama/qwen3-1.7b-32k'. Instalar apenas 'qwen3:1.7b' "
            "nao garante selecao pelo OpenCode nem comprova o num_ctx real do Ollama. Nao ha perfil 8K "
            "separado autorizado/comprovado."
        ),
    },
    "recommended_32k_ready": {
        "ram_range": ">= 8192 MB (e >= 4096 MB disco livre)",
        "model": "qwen3-1.7b-32k",
        "status": "RECOMENDADO PARA PREPARAÇÃO (NÃO COMPROVADO)",
        "safe_to_proceed_with_official_opencode_json": True,
        "note": (
            "Hardware recomendado para preparar 'qwen3-1.7b-32k'. A conexao OpenCode -> Ollama e o "
            "num_ctx=32768 real no Ollama continuam NAO COMPROVADOS ate futura verificacao autorizada."
        ),
    },
}


def _os_family(os_name: str) -> str:
    lowered = (os_name or "").strip().lower()
    if lowered == "windows":
        return "windows"
    if lowered == "darwin":
        return "macos"
    return "linux"


def _detect_model_alignment(report: dict[str, Any]) -> dict[str, Any]:
    """Avalia alinhamento entre modelos instalados no Ollama e modelo global em opencode.json."""
    ol = (report.get("status") or {}).get("ollama") or {}
    cfg = report.get("opencode_config_check") or {}
    cfg_model = str(cfg.get("model") or "").strip()
    target_model = str(ol.get("target_model") or DEFAULT_TARGET_MODEL).strip()
    fallback_model = str(ol.get("fallback_model") or DEFAULT_FALLBACK_MODEL).strip()
    target_installed = bool(ol.get("model_available"))
    base_installed = bool(ol.get("fallback_model_available"))
    cfg_selects_32k = cfg_model.lower() == f"ollama/{target_model}".lower()
    cfg_selects_base = cfg_model.lower() == f"ollama/{fallback_model}".lower()
    base_only_mismatch = bool(
        ol.get("reachable")
        and not target_installed
        and base_installed
        and cfg_selects_32k
    )
    return {
        "opencode_selected_model": cfg_model or None,
        "ollama_target_model": target_model,
        "ollama_fallback_model": fallback_model,
        "target_model_installed": target_installed,
        "base_model_installed": base_installed,
        "config_selects_target_32k": cfg_selects_32k,
        "config_selects_base_8k": cfg_selects_base,
        "base_only_mismatch": base_only_mismatch,
        "declared_context_limit": cfg.get("context_limit"),
        "declared_context_proves_ollama_runtime": False,
        "official_model_satisfied": bool(
            (cfg_selects_32k and target_installed)
            or (cfg_selects_base and base_installed)
        ),
    }


def _build_windows_ps51_model_pull_action(modelfile_path: str, *, include_pull: bool) -> str:
    """Comandos compativeis com Windows PowerShell 5.1 e PowerShell 7 (sem `&&`)."""
    if include_pull:
        return (
            "Em outro PowerShell (somente quando Ollama ja responder em 127.0.0.1:11434), "
            "execute um comando por vez (compativel com PowerShell 5.1 e 7): "
            "Passo 1: ollama pull qwen3:1.7b | "
            "Passo 2 (somente se Passo 1 funcionar): if ($LASTEXITCODE -ne 0) { throw 'Falha ao baixar qwen3:1.7b' } | "
            f"Passo 3: ollama create qwen3-1.7b-32k -f {modelfile_path} | "
            "Passo 4: if ($LASTEXITCODE -ne 0) { throw 'Falha ao criar qwen3-1.7b-32k' }"
        )
    return (
        "Em outro PowerShell (somente quando Ollama ja responder em 127.0.0.1:11434), "
        "execute (compativel com PowerShell 5.1 e 7): "
        f"Passo 1: ollama create qwen3-1.7b-32k -f {modelfile_path} | "
        "Passo 2: if ($LASTEXITCODE -ne 0) { throw 'Falha ao criar qwen3-1.7b-32k' }"
    )


def _build_posix_model_pull_action(modelfile_path: str, *, include_pull: bool) -> str:
    """Comandos separados (sem `&&`) para Linux/macOS."""
    if include_pull:
        return (
            "Em outro Terminal (somente quando Ollama ja responder em 127.0.0.1:11434), "
            "execute um comando por vez: "
            "Passo 1: ollama pull qwen3:1.7b | "
            "Verifique o codigo de saida: echo $? (so continue se for 0) | "
            f"Passo 2: ollama create qwen3-1.7b-32k -f {modelfile_path} | "
            "Verifique o codigo de saida: echo $?"
        )
    return (
        "Em outro Terminal (somente quando Ollama ja responder em 127.0.0.1:11434), "
        f"execute: Passo 1: ollama create qwen3-1.7b-32k -f {modelfile_path} | "
        "Verifique o codigo de saida: echo $?"
    )


def _official_remediation_steps(
    report: dict[str, Any],
    *,
    powershell_version: str = "5.1",
) -> list[dict[str, str]]:
    """Gera orientacoes oficiais e gratuitas conforme SO, RAM, estado do Ollama e alinhamento de modelo."""
    pre = report.get("prerequisites") if isinstance(report.get("prerequisites"), dict) else {}
    hw = pre.get("hardware_profile") if isinstance(pre.get("hardware_profile"), dict) else {}
    ol = (report.get("status") or {}).get("ollama") or {}
    items = report.get("component_readiness") or []
    by_id = {str(i.get("id")): str(i.get("status")) for i in items if isinstance(i, dict)}
    os_fam = _os_family(str(pre.get("os") or ""))
    alignment = _detect_model_alignment(report)
    steps: list[dict[str, str]] = []

    if by_id.get("python_and_dependencies") != READINESS_READY:
        cmd = (
            "Instale Python 3.11+ pelo site oficial python.org (marque 'Add Python to PATH')."
            if os_fam == "windows"
            else "Instale Python 3.11+ pelo gerenciador oficial do sistema (ex.: sudo apt install python3)."
        )
        steps.append(
            {
                "component": "Python 3.11+",
                "status": by_id.get("python_and_dependencies", READINESS_INVALID),
                "action": cmd,
            }
        )

    profile_id = str(hw.get("profile_id") or "unknown")
    if profile_id in ("insufficient_for_local_llm", "insufficient_disk", "unknown"):
        steps.append(
            {
                "component": "Hardware / RAM / Disco",
                "status": by_id.get("hardware_and_context", READINESS_INVALID),
                "action": str(hw.get("guidance") or "Verifique RAM e espaco livre antes de prosseguir."),
            }
        )
        return steps

    if profile_id == "experimental_8k_only":
        steps.append(
            {
                "component": "Perfil experimental 8K (NAO PRONTO)",
                "status": READINESS_INVALID if alignment["base_only_mismatch"] else READINESS_UNPROVEN,
                "action": (
                    "NAO prossiga neste perfil usando o opencode.json oficial. "
                    f"Motivo: RAM abaixo de 8192 MB e opencode.json seleciona globalmente '{alignment['opencode_selected_model']}'. "
                    "Instalar apenas 'qwen3:1.7b' NAO altera essa selecao, nao ha perfil 8K separado autorizado/comprovado "
                    "e o limite declarado no provider NAO comprova o num_ctx real do Ollama. "
                    "Alternativa recomendada: usar um computador com >= 8192 MB de RAM para o perfil 32K oficial "
                    "ou aguardar autorizacao e validacao de um perfil 8K separado."
                ),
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
        return steps

    # Perfil >= 8192 MB (recommended_32k_ready)
    if ol.get("reachable") is True:
        # Regra Frente 3: se Ollama ja responde em 127.0.0.1:11434, NAO recomendar iniciar outro servidor.
        pass
    elif by_id.get("ollama_service") == READINESS_INVALID:
        steps.append(
            {
                "component": "Configuracao do endpoint Ollama",
                "status": READINESS_INVALID,
                "action": (
                    "O endpoint configurado para o Ollama falhou na validacao de seguranca ou formato. "
                    "Corrija para http://127.0.0.1:11434 (ou HTTPS valido) antes de tentar iniciar qualquer servidor."
                ),
            }
        )
    elif by_id.get("ollama_service") == READINESS_MISSING:
        install = (
            "Baixe o instalador oficial gratuito em https://ollama.com/download/windows e conclua a instalacao. "
            "No Windows, o instalador costuma abrir o aplicativo Ollama na bandeja do sistema (diferente do Linux). "
            "Este assistente NAO instala programas nem altera a inicializacao do Windows. Depois feche e reabra o PowerShell."
            if os_fam == "windows"
            else "Siga a instalacao oficial gratuita em https://ollama.com/download e depois reabra o Terminal."
        )
        steps.append({"component": "Instalar Ollama", "status": READINESS_MISSING, "action": install})
    elif by_id.get("ollama_service") == READINESS_UNAVAILABLE:
        if os_fam == "windows":
            start_action = (
                "Primeiro verifique se o aplicativo Ollama ja esta aberto na bandeja do sistema (ao lado do relogio). "
                "Se estiver fechado, abra 'Ollama' pelo Menu Iniciar e aguarde alguns segundos antes de repetir este assistente. "
                "Somente se http://127.0.0.1:11434/api/tags continuar sem responder, abra um PowerShell separado e execute: ollama serve "
                "(nao inicie outro servidor se a porta 11434 ja estiver em uso). Este assistente NAO altera a inicializacao do Windows."
            )
        else:
            start_action = (
                "Primeiro confira se ja existe um Ollama ativo em http://127.0.0.1:11434/api/tags. "
                "Somente se estiver parado, abra um Terminal dedicado e execute: ollama serve."
            )
        steps.append(
            {
                "component": "Iniciar Ollama",
                "status": READINESS_UNAVAILABLE,
                "action": start_action,
            }
        )

    if alignment["base_only_mismatch"]:
        modelfile_path = "brain\\ollama\\Modelfile.qwen3-1.7b-32k" if os_fam == "windows" else "brain/ollama/Modelfile.qwen3-1.7b-32k"
        action = (
            _build_windows_ps51_model_pull_action(modelfile_path, include_pull=False)
            if os_fam == "windows"
            else _build_posix_model_pull_action(modelfile_path, include_pull=False)
        )
        steps.append(
            {
                "component": "Alinhar modelo Qwen3-1.7B (32K) com opencode.json",
                "status": READINESS_INVALID,
                "action": (
                    f"O modelo base 'qwen3:1.7b' ja existe no Ollama, mas opencode.json seleciona globalmente "
                    f"'{alignment['opencode_selected_model']}'. " + action
                ),
            }
        )
    elif by_id.get("qwen_model") in (READINESS_MISSING, READINESS_UNAVAILABLE):
        modelfile_path = "brain\\ollama\\Modelfile.qwen3-1.7b-32k" if os_fam == "windows" else "brain/ollama/Modelfile.qwen3-1.7b-32k"
        action = (
            _build_windows_ps51_model_pull_action(modelfile_path, include_pull=True)
            if os_fam == "windows"
            else _build_posix_model_pull_action(modelfile_path, include_pull=True)
        )
        steps.append(
            {
                "component": "Preparar modelo Qwen3-1.7B (32K)",
                "status": by_id.get("qwen_model", READINESS_MISSING),
                "action": action,
            }
        )

    if by_id.get("opencode_cli") == READINESS_MISSING:
        install_oc = (
            "Instale o OpenCode oficial gratuito conforme https://opencode.ai/docs e depois feche e reabra o PowerShell."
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
                "action": (
                    "Abra um PowerShell dedicado na pasta do projeto e execute: "
                    "opencode serve --hostname 127.0.0.1 --port 4096"
                    if os_fam == "windows"
                    else "Abra um Terminal dedicado na pasta do projeto e execute: opencode serve --hostname 127.0.0.1 --port 4096"
                ),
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

    if (
        by_id.get("opencode_to_ollama_link") == READINESS_UNPROVEN
        and not alignment["base_only_mismatch"]
        and alignment["official_model_satisfied"]
    ):
        h3_cmd = (
            "powershell -ExecutionPolicy Bypass -File brain\\scripts\\check_brain_runtime.ps1 -LiveChat -SaveEvidence"
            if os_fam == "windows"
            else "bash brain/scripts/check_brain_runtime.sh --live-chat --save-evidence"
        )
        shell_note = (
            f" (compativel com PowerShell {powershell_version} e PowerShell 7)"
            if os_fam == "windows"
            else ""
        )
        steps.append(
            {
                "component": "Futura homologacao H3 (somente com autorizacao expressa)",
                "status": READINESS_UNPROVEN,
                "action": (
                    f"Apos todos os servicos estarem ativos e permissoes revisadas, execute{shell_note}: {h3_cmd}"
                ),
            }
        )

    return steps


def _ollama_runtime_note(report: dict[str, Any], os_fam: str) -> str:
    ol = (report.get("status") or {}).get("ollama") or {}
    pre = report.get("prerequisites") if isinstance(report.get("prerequisites"), dict) else {}
    if ol.get("reachable") is True:
        return (
            f"Ollama ja responde em {ol.get('url')}. NAO inicie outro servidor 'ollama serve'."
        )
    if not pre.get("ollama_binary_found"):
        return "Binario 'ollama' ausente no PATH. Nenhum servico foi iniciado."
    if os_fam == "windows":
        return (
            f"Ollama instalado, mas nao respondeu em {ol.get('url')}. "
            "No Windows, verifique o app 'Ollama' na bandeja ou Menu Iniciar antes de usar 'ollama serve'."
        )
    return (
        f"Ollama instalado, mas nao respondeu em {ol.get('url')}. "
        "Inicie 'ollama serve' em um Terminal separado quando autorizado."
    )


def build_preparation_plan(*, include_evidence_path: Path | None = None) -> dict[str, Any]:
    """Executa diagnostico somente leitura e monta plano guiado para Windows/Linux/macOS."""
    mem = build_memory_overview(_DEFAULT_EPISODES_DIR)
    report = run_brain_diagnostics(include_live_chat=False, memory_overview=mem)
    report["memory"] = mem
    pre = report.get("prerequisites") if isinstance(report.get("prerequisites"), dict) else {}
    hw = pre.get("hardware_profile") if isinstance(pre.get("hardware_profile"), dict) else {}
    os_fam = _os_family(str(pre.get("os") or ""))
    alignment = _detect_model_alignment(report)
    remediation = _official_remediation_steps(report)
    ollama_note = _ollama_runtime_note(report, os_fam)
    ol = (report.get("status") or {}).get("ollama") or {}

    ready_for_future_h3 = bool(
        report.get("overall_state") == "services_available_unverified"
        and (report.get("opencode_config_check") or {}).get("valid") is True
        and bool(hw.get("safe_for_32k"))
        and bool(alignment["official_model_satisfied"])
        and not bool(alignment["base_only_mismatch"])
    )

    shell_compatibility: dict[str, Any] = (
        {
            "os_family": "windows",
            "powershell_5_1_compatible": True,
            "powershell_7_compatible": True,
            "uses_chain_operator_and_and": False,
        }
        if os_fam == "windows"
        else {
            "os_family": os_fam,
            "posix_shell_compatible": True,
            "uses_chain_operator_and_and": False,
        }
    )

    out: dict[str, Any] = {
        "schema_version": "2",
        "assistant_mode": "read_only_preparation",
        "live_chat_executed": False,
        "opencode_json_modified": False,
        "processes_started": False,
        "windows_startup_modified": False,
        "os_family": os_fam,
        "shell_compatibility": shell_compatibility,
        "overall_state": report.get("overall_state"),
        "ready_for_future_h3_authorization": ready_for_future_h3,
        "hardware_profile": hw,
        "hardware_profiles_summary": HARDWARE_PROFILES_SUMMARY,
        "model_config_alignment": alignment,
        "ollama_runtime_status": "already_active" if ol.get("reachable") is True else "not_active",
        "ollama_runtime_note": ollama_note,
        "proposed_experimental_8k_profile": {
            "status": "NÃO PRONTO",
            "applied": False,
            "written_to_disk": False,
            "validated_with_opencode_binary": False,
            "founder_authorization_required": True,
            "target_model": "ollama/qwen3:1.7b",
            "note": (
                "Proposta NAO aplicada nem gravada em disco. Nao ha perfil 8K separado comprovado sem "
                "o binario OpenCode e autorizacao expressa do fundador; mantenha opencode.json intacto."
            ),
        },
        "component_readiness": report.get("component_readiness", []),
        "remediation_steps": remediation,
        "safe_shutdown_note": (
            "No Windows, feche o app Ollama pela bandeja (ou Ctrl+C se iniciado via 'ollama serve') e Ctrl+C no OpenCode."
            if os_fam == "windows"
            else "Para parar com seguranca, pressione Ctrl+C no terminal do OpenCode e no terminal do Ollama."
        ),
        "report": report,
    }
    if include_evidence_path is not None:
        out["evidence_file"] = str(include_evidence_path)
    return out


def format_plan_text(plan: dict[str, Any]) -> str:
    rep = plan.get("report", {})
    pre = rep.get("prerequisites", {})
    hw = plan.get("hardware_profile", {})
    alignment = plan.get("model_config_alignment", {})
    lines = [
        "=== ASSISTENTE DE PREPARACAO DO CEREBRO (SOMENTE LEITURA) ===",
        f"Sistema detectado   : {pre.get('os')} {pre.get('os_release')} ({pre.get('arch')}) [perfil={plan.get('os_family')}]",
        f"Python              : {pre.get('python_version')}",
        f"RAM / Disco livre   : {pre.get('ram_total_mb')} MB / {pre.get('disk_free_mb')} MB",
        f"Capacidade local    : {hw.get('label')} ({hw.get('profile_id')})",
        f"Status do perfil    : {hw.get('profile_status', 'NÃO PRONTO')}",
        f"Orientacao hardware : {hw.get('guidance')}",
        f"Modelo opencode.json: {alignment.get('opencode_selected_model')} (limit.context declarado={alignment.get('declared_context_limit')}; NAO comprova num_ctx real no Ollama)",
        f"Ollama em execucao  : {plan.get('ollama_runtime_note')}",
        f"Estado geral        : {plan.get('overall_state')}",
        f"Pronto p/ pedir H3? : {'SIM (aguarda autorizacao expressa e revisao de permissoes)' if plan.get('ready_for_future_h3_authorization') else 'NAO (resolva as pendencias abaixo)'}",
        "Conversa real H3    : NAO executada por este assistente",
        "",
        "Comparacao dos perfis de hardware (sem presumir 8 GB RAM):",
        "  - Experimental 8K (3500-8191 MB): NÃO PRONTO (nao prossiga com opencode.json oficial).",
        "  - Recomendado 32K (>= 8192 MB)  : RECOMENDADO PARA PREPARAÇÃO (NÃO COMPROVADO ate H3 autorizada).",
        "",
        "Status dos componentes (5 estados oficiais):",
    ]
    for item in plan.get("component_readiness", []):
        lines.append(f"  - [{item.get('status')}] {item.get('component')}: {item.get('detail')}")

    steps = plan.get("remediation_steps") or []
    if steps:
        lines.append("")
        lines.append("Proximos passos recomendados (sem alterar opencode.json e sem usar &&):")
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
