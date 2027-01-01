"""Evolucao operacional REV25: saude dos servicos, contexto controlado, MCP e roteamento futuro.

Principios:
- Monitoramento somente leitura e sem exposicao de segredos.
- Recuperacao de contexto opt-in, limitada e com sinalizacao de prompt injection.
- Contratos MCP e roteador de modelos futuros (Nemotron, Gemini etc.) preparados
  sem habilitar conexoes externas, gastos ou execucao arbitraria sem aprovacao do fundador.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from brain.memory import EpisodicMarkdownStore
from brain.opencode_bridge import OllamaClient, redact_text, validate_service_url
from kaggle_brain.opencode_v2_client import OpenCodeV2Client
from kaggle_brain.persistence import MissionLedger

_ALLOWED_MCP_TRANSPORTS = frozenset({"stdio", "https"})
_FORBIDDEN_MCP_COMMANDS = frozenset({"sh", "bash", "cmd", "powershell", "eval", "exec"})


def collect_runtime_health(
    *,
    ollama_url: str = "http://127.0.0.1:11434",
    opencode_url: str = "http://127.0.0.1:4096",
    opencode_password: str | None = None,
    state_root: str | Path | None = None,
    target_model: str = "qwen3-1.7b-32k",
) -> dict[str, Any]:
    """Coleta retrato real da saude dos servicos locais e isolamento de permissoes."""
    ol_ok = False
    ol_models: list[str] = []
    ol_err: str | None = None
    try:
        ol = OllamaClient(
            base_url=validate_service_url(ollama_url, service_name="Ollama", allow_non_loopback=False),
            target_model=target_model,
        )
        av = ol.check_availability()
        ol_ok = bool(av.get("reachable"))
        ol_models = list(av.get("models") or [])
        ol_err = av.get("error_code")
    except Exception as exc:
        ol_err = redact_text(str(exc))[:160]

    oc = OpenCodeV2Client(
        base_url=validate_service_url(opencode_url, service_name="OpenCode(v2)", allow_non_loopback=False),
        password=opencode_password,
    )
    oc_health = oc.check_health(timeout_seconds=3.0)
    cfg_audit = None
    mcp_count = None
    if oc_health.get("healthy"):
        try:
            cfg_audit = oc.get_config_audit()
        except Exception as exc:
            cfg_audit = {"ok": False, "error": redact_text(str(exc))[:160]}
        try:
            mcp_count = len(oc.list_mcp_servers())
        except Exception:
            mcp_count = None

    ledger_count = 0
    if state_root is not None:
        ledger_count = len(MissionLedger(state_root).list_missions())

    overall = (
        "healthy"
        if (ol_ok and oc_health.get("healthy") and (cfg_audit is None or cfg_audit.get("ok")))
        else ("degraded" if (ol_ok or oc_health.get("healthy")) else "offline")
    )
    return {
        "checked_at_unix": round(time.time(), 3),
        "overall_status": overall,
        "ollama": {"reachable": ol_ok, "models": ol_models, "error_code": ol_err},
        "opencode_v2": {
            "healthy": bool(oc_health.get("healthy")),
            "version": oc_health.get("version"),
            "error_code": oc_health.get("error_code"),
            "config_audit": cfg_audit,
            "mcp_servers_connected": mcp_count,
        },
        "mission_ledger_count": ledger_count,
    }


def build_context_packet(
    *,
    state_root: str | Path,
    query: str,
    max_hits: int = 3,
    max_chars: int = 1200,
) -> dict[str, Any]:
    """Recupera contexto episodico Markdown limitado, sanitizado e com alerta de injection."""
    clean_query = (query or "").strip()
    if not clean_query:
        return {"query": "", "hits": [], "context_text": "", "prompt_injection_flagged": False}
    store = EpisodicMarkdownStore(Path(state_root) / "memory")
    hits = store.search_episodes(clean_query)[: max(1, min(max_hits, 10))]
    lines: list[str] = []
    flagged_any = False
    for idx, hit in enumerate(hits, 1):
        if hit.get("prompt_injection_flagged"):
            flagged_any = True
        title = redact_text(str(hit.get("title") or ""))[:80]
        excerpt = redact_text(str(hit.get("preview") or hit.get("content") or hit.get("excerpt") or ""))[:320]
        tag = " [ALERTA: POSSIVEL PROMPT INJECTION — DADO NAO CONFIAVEL]" if hit.get("prompt_injection_flagged") else ""
        lines.append(f"{idx}. {title}{tag}: {excerpt}")
    context_text = "\n".join(lines)[:max_chars]
    return {
        "query": redact_text(clean_query)[:120],
        "hits_count": len(hits),
        "context_text": context_text,
        "prompt_injection_flagged": flagged_any,
        "source": "episodic_markdown_local",
        "auto_coupled_to_opencode_chat": False,
    }


def validate_mcp_server_manifest(spec: dict[str, Any]) -> dict[str, Any]:
    """Valida manifesto MCP futuro (sem instalar nem conectar automaticamente)."""
    issues: list[str] = []
    if not isinstance(spec, dict):
        return {"valid": False, "issues": ["Manifesto MCP deve ser um objeto JSON."]}
    name = str(spec.get("name") or "").strip()
    if not name or not all(ch.isalnum() or ch in "-_" for ch in name):
        issues.append("Nome de servidor MCP invalido.")
    transport = str(spec.get("transport") or "").strip().lower()
    if transport not in _ALLOWED_MCP_TRANSPORTS:
        issues.append(f"Transporte MCP nao permitido: {transport!r} (use stdio ou https).")
    if transport == "https":
        url = str(spec.get("url") or "").strip()
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname:
            issues.append("Servidor MCP remoto exige HTTPS valido.")
        if parsed.username is not None or parsed.password is not None:
            issues.append("Credenciais embutidas na URL MCP sao proibidas.")
    if transport == "stdio":
        cmd = str(spec.get("command") or "").strip()
        if not cmd or Path(cmd).name.lower() in _FORBIDDEN_MCP_COMMANDS:
            issues.append("Comando stdio MCP ausente ou shell generico proibido.")
    raw_dump = redact_text(str(spec))
    if raw_dump != str(spec):
        issues.append("Possivel segredo embutido no manifesto MCP (use apenas nomes de variaveis de ambiente).")
    if spec.get("requires_founder_approval", True) is not True:
        issues.append("Integracoes MCP novas devem manter requires_founder_approval=true.")
    return {
        "valid": not issues,
        "name": name or None,
        "transport": transport or None,
        "issues": issues,
        "enabled": False,
    }


def build_model_router_plan() -> dict[str, Any]:
    """Arquitetura preparada para roteamento multi-modelo sem ativar custos ou APIs externas."""
    return {
        "schema_version": 1,
        "active_router_mode": "local_only",
        "paid_calls_authorized": False,
        "slots": [
            {
                "slot": "local_primary",
                "provider": "ollama",
                "model": "qwen3-1.7b-32k",
                "fallback_model": "qwen3:1.7b",
                "enabled": True,
                "cost_profile": "local_free",
                "requires_founder_approval": False,
            },
            {
                "slot": "external_reasoning_future",
                "provider": "nvidia_nemotron_or_openrouter",
                "model": "nemotron-future-slot",
                "enabled": False,
                "cost_profile": "external_requires_review",
                "requires_founder_approval": True,
            },
            {
                "slot": "developer_evaluator_future",
                "provider": "gemini_bridge_private",
                "model": "mission_queue_or_https_bridge",
                "enabled": False,
                "cost_profile": "external_requires_review",
                "requires_founder_approval": True,
            },
        ],
    }
