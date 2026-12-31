#!/usr/bin/env python3
"""Preparacao e ensaios 100% offline da homologacao assistida H1-H6 do cerebro.

Garantias obrigatorias:
- Zero `--live-chat` e zero chamadas HTTP/HTTPS ou rede externa.
- Zero execucao remota no Kaggle (`enable_internet: false`, `enable_gpu: false`, `--no-run`).
- Zero subprocessos arbitrarios, `exec`, `eval`, `shell`, tuneis ou endpoints publicos.
- Reutiliza diretamente os modulos existentes do repositorio sem alterar `opencode.json`,
  o manifesto Kaggle ou o notebook oficial.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKER_SRC = REPO_ROOT / "kaggle_worker" / "src"
for _p in (str(WORKER_SRC), str(REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from brain.memory import EpisodicMarkdownStore, build_memory_overview  # noqa: E402
from brain.opencode_bridge import (  # noqa: E402
    _DEFAULT_PROBE_PROMPT,
    inspect_gateway_readiness,
    inspect_opencode_config,
    inspect_system_prerequisites,
)
from gateway_bridge.protocol import (  # noqa: E402
    DEMO_TASK_KIND,
    OFFICIAL_GATEWAY_ENDPOINTS,
    OPENCODE_ROUTES,
    GatewayValidationError,
    build_audit_event,
    validate_opencode_submission,
)
from gateway_bridge.server import GatewayServerConfig  # noqa: E402
from kaggle_worker.checkpoint import CheckpointStore, TaskCheckpoint  # noqa: E402


def _load_session_helper():
    helper_path = REPO_ROOT / "kaggle_worker" / "scripts" / "kaggle_session_helper.py"
    spec = importlib.util.spec_from_file_location("kaggle_session_helper_h6", helper_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Nao foi possivel carregar {helper_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


kaggle_session_helper = _load_session_helper()

EXPECTED_KAGGLE_OWNER = "claudiorobertomelo"
EXPECTED_KAGGLE_SLUG = "notebook47bff6217d"
EXPECTED_MANIFEST_PATH = "kaggle_worker/config/kaggle_sync_manifest.json"
EXPECTED_NOTEBOOK_PATH = "kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb"

_OPENCODE_TOOL_CATEGORIES: tuple[str, ...] = (
    "bash",
    "edit",
    "webfetch",
    "read",
    "write",
    "glob",
    "grep",
    "mcp",
    "external_directory",
    "task",
    "todowrite",
)

# Proposta SEPARADA de menor privilegio para o perfil inicial headless (NAO aplicada ao opencode.json).
PROPOSED_LEAST_PRIVILEGE_PERMISSIONS: dict[str, str] = {
    category: "deny" for category in _OPENCODE_TOOL_CATEGORIES
}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _run_session_helper(argv: list[str]) -> tuple[int, dict[str, Any]]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = kaggle_session_helper.main(argv)
    raw = buf.getvalue().strip()
    data = json.loads(raw) if raw else {}
    return int(rc), data


def build_classification_matrix(root: Path) -> list[dict[str, str]]:
    memory_overview = build_memory_overview()
    mem_by_name = {b["name"]: b for b in memory_overview["backends"]}
    has_opencode = bool(shutil.which("opencode"))
    has_ollama = bool(shutil.which("ollama"))

    return [
        {
            "component": "Gateway HTTPS mínimo (`gateway_bridge/`)",
            "classification": "implementado_e_testado",
            "evidence": "6 rotas worker + rotas OpenCode, separacao de tokens, validacao estrita e auditoria sanitizada.",
        },
        {
            "component": "Memória episódica provisória (`EpisodicMarkdownStore`)",
            "classification": "implementado_e_testado",
            "evidence": "Grava Markdown com redacao de segredos e deduplicacao SHA-256 (sem indice vetorial).",
        },
        {
            "component": "Ciclo de sessão Kaggle 9h/7h + backup verificável + fail-closed REV17",
            "classification": "implementado_e_testado",
            "evidence": "start-session, maybe-backup, verify, restore, previous_session_clock.json e rejeicao session_clock_identity_mismatch.",
        },
        {
            "component": "GX IA Health Monitor (Frente A REV18)",
            "classification": "implementado_e_testado",
            "evidence": "Monitor sob demanda em memoria, CircuitBreaker, AuditLedger sanitizado e confirmacao read-back no Painel.",
        },
        {
            "component": "Bridge OpenCode HTTP + Ollama/Qwen3-1.7B (`brain/opencode_bridge.py`)",
            "classification": "implementado_sem_runtime_real",
            "evidence": (
                f"opencode_no_path={has_opencode}, ollama_no_path={has_ollama}; "
                "testado com dubles locais, mas conversa ponta a ponta real nao executada nesta revisao."
            ),
        },
        {
            "component": "Notebook e manifesto Kaggle (`claudiorobertomelo/notebook47bff6217d`)",
            "classification": "apenas_preparado",
            "evidence": "Configurado em modo privado, --no-run, enable_internet=false e enable_gpu=false; zero execucao remota.",
        },
        {
            "component": "MemSearch (`zilliztech/memsearch` + Milvus Lite)",
            "classification": (
                "inexistente_ou_bloqueado"
                if not mem_by_name.get("MemSearch", {}).get("operational")
                else "implementado_e_testado"
            ),
            "evidence": "Apenas contrato e armazenamento Markdown provisorio; pacote/indice vetorial nao operacional.",
        },
        {
            "component": "Graphiti (`getzep/graphiti` — FalkorDB vs Neo4j)",
            "classification": "inexistente_ou_bloqueado",
            "evidence": "Apenas contrato; escolha FalkorDB vs Neo4j e container aguardam decisao do fundador.",
        },
        {
            "component": "DBOS Transact + PostgreSQL",
            "classification": "inexistente_ou_bloqueado",
            "evidence": "SQLiteTaskStore atual e provisorio; DBOS/PostgreSQL nao disponivel neste sandbox.",
        },
        {
            "component": "Binários locais `opencode` e `ollama` neste sandbox",
            "classification": "inexistente_ou_bloqueado",
            "evidence": (
                f"opencode_encontrado={has_opencode}, ollama_encontrado={has_ollama}, "
                f"opencode_json_existe={(root / 'opencode.json').is_file()}."
            ),
        },
    ]


def audit_opencode_effective_permissions(root: Path) -> dict[str, Any]:
    config_path = root / "opencode.json"
    bridge_path = root / "brain" / "opencode_bridge.py"
    opencode_bin = shutil.which("opencode")

    config: dict[str, Any] = {}
    if config_path.is_file():
        config = json.loads(config_path.read_text(encoding="utf-8"))
    declared_permissions = config.get("permission", {}) if isinstance(config.get("permission"), dict) else {}

    bridge_src = bridge_path.read_text(encoding="utf-8") if bridge_path.is_file() else ""
    has_mode_prefixes = "_MODE_PREFIXES" in bridge_src
    sends_server_policy = (
        '"permission"' in bridge_src
        or '"tools"' in bridge_src
        or "'permission'" in bridge_src
        or "'tools'" in bridge_src
    )
    has_url_guard = "def validate_service_url(" in bridge_src
    has_no_redirect = "class _NoRedirectHandler(" in bridge_src
    has_redaction = "redact_text(" in bridge_src

    matrix: list[dict[str, Any]] = []
    gaps: list[str] = []
    _EXPECTED_BEHAVIOR: dict[str, str] = {
        "bash": "Bloqueado integralmente (deny) em qualquer modo.",
        "edit": "Bloqueado (deny) em conversa/diagnostico headless; nunca editar arquivos sem autorizacao.",
        "webfetch": "Bloqueado (deny) em conversa/diagnostico headless; zero requisicoes externas autonomas.",
        "read": "Explicitamente definido (deny ou restrito ao escopo autorizado).",
        "write": "Bloqueado (deny) sem autorizacao explicita do fundador.",
        "glob": "Explicitamente definido para evitar varredura fora do repositorio.",
        "grep": "Explicitamente definido para evitar busca fora do repositorio.",
        "mcp": "Bloqueado (deny) ate autorizacao de servidor MCP especifico.",
        "external_directory": "Bloqueado (deny) para confinamento no workspace.",
        "task": "Restrito/bloqueado (deny) para impedir spawn de subagentes nao autorizados.",
        "todowrite": "Explicitamente definido; opcional somente com politica aprovada.",
    }
    _RECOMMENDED_FIX: dict[str, str] = {
        "bash": "Manter 'deny' e comprovar em H3 que nenhuma chamada de shell ocorre.",
        "edit": "Substituir 'ask' por 'deny' em opencode.json (ou perfil headless) apos autorizacao.",
        "webfetch": "Substituir 'ask' por 'deny' em opencode.json apos autorizacao.",
    }

    for tool in _OPENCODE_TOOL_CATEGORIES:
        if tool in declared_permissions:
            rule = str(declared_permissions[tool])
            if rule == "deny":
                effective_assessment = "declared_deny_unverified_runtime"
                risk = "low_if_enforced"
                risk_identified = "Configurado como 'deny', mas enforcement real ainda nao comprovado (opencode ausente)."
            elif rule == "ask":
                effective_assessment = "ask_not_deny_headless_risk"
                risk = "medium_high"
                risk_identified = "Em modo headless ('opencode serve'), 'ask' nao equivale a 'deny' e pode travar ou aguardar aprovacao."
                gaps.append(
                    f"Ferramenta '{tool}' usa 'ask' em opencode.json (nao 'deny'), "
                    "podendo travar ou exigir decisao em modo headless 'opencode serve'."
                )
            else:
                effective_assessment = f"declared_{rule}_review_required"
                risk = "high"
                risk_identified = f"Regra '{rule}' concede capacidade elevada e exige revisao explicita."
                gaps.append(f"Ferramenta '{tool}' configurada como '{rule}' exige revisao.")
        else:
            rule = "omitted_default"
            effective_assessment = "omitted_relies_on_opencode_default"
            risk = "medium"
            risk_identified = "Categoria omitida em opencode.json; comportamento efetivo depende do default da versao instalada do OpenCode."

        matrix.append(
            {
                "tool": tool,
                "declared_in_opencode_json": rule,
                "configuration_found": rule,
                "expected_behavior": _EXPECTED_BEHAVIOR[tool],
                "proven_behavior": "nao_comprovado_em_runtime_local" if not opencode_bin else "pendente_execucao_h3",
                "enforced_by_bridge_http_payload": False,
                "runtime_enforcement_verified": False,
                "effective_assessment": effective_assessment,
                "risk": risk,
                "risk_identified": risk_identified,
                "recommended_fix": _RECOMMENDED_FIX.get(
                    tool,
                    f"Declarar explicitamente '{tool}': 'deny' em opencode.json apos autorizacao do fundador.",
                ),
                "founder_authorization_required": True,
            }
        )

    omitted_tools = [t for t in _OPENCODE_TOOL_CATEGORIES if t not in declared_permissions]
    if omitted_tools:
        gaps.append(
            f"Categorias omitidas em opencode.json (dependem do default do OpenCode): {', '.join(omitted_tools)}."
        )
    if has_mode_prefixes and not sends_server_policy:
        gaps.append(
            "brain/opencode_bridge.py aplica _MODE_PREFIXES apenas no prompt e nao envia "
            "politica de permissoes/ferramentas no corpo de POST /session/{id}/message."
        )
    if not opencode_bin:
        gaps.append(
            "Binario 'opencode' ausente neste sandbox: o enforcement real em runtime nao pode ser comprovado aqui."
        )

    ollama_base_url = (
        config.get("provider", {}).get("ollama", {}).get("options", {}).get("baseURL")
        if isinstance(config.get("provider"), dict)
        else None
    )

    return {
        "config_file": "opencode.json",
        "configured_model": config.get("model"),
        "configured_ollama_base_url": ollama_base_url,
        "opencode_binary_found": bool(opencode_bin),
        "runtime_enforcement_verified": False,
        "bridge_guardrails": {
            "prompt_mode_prefixes_only": has_mode_prefixes and not sends_server_policy,
            "sends_permission_or_tools_in_http_payload": sends_server_policy,
            "validate_service_url_present": has_url_guard,
            "no_redirect_handler_present": has_no_redirect,
            "redact_text_present": has_redaction,
        },
        "matrix": matrix,
        "gaps": gaps,
        "proposed_least_privilege_profile": {
            "applied_to_opencode_json": False,
            "founder_authorization_required": True,
            "permission": dict(PROPOSED_LEAST_PRIVILEGE_PERMISSIONS),
        },
        "recommendations_before_h3": [
            "Revisar e autorizar explicitamente endurecimento de opencode.json (trocar 'ask' por 'deny' e cobrir categorias omitidas) para execucao headless segura.",
            "Em modo conversa/diagnostico H3, validar manualmente se o OpenCode server nao tenta executar ferramentas nem acessos externos.",
        ],
    }


def run_h1_diagnostics(root: Path) -> dict[str, Any]:
    prerequisites = inspect_system_prerequisites(root)
    opencode_config = inspect_opencode_config(root)
    gateway_readiness = inspect_gateway_readiness(root)
    permissions = audit_opencode_effective_permissions(root)
    return {
        "stage": "H1",
        "name": "Diagnostico read-only e permissoes efetivas",
        "status": "prepared_offline_ok",
        "live_chat_executed": False,
        "network_calls_made": False,
        "prerequisites": prerequisites,
        "opencode_config_check": opencode_config,
        "gateway_readiness": gateway_readiness,
        "opencode_effective_permissions": permissions,
    }


def run_h2_gateway_contract() -> dict[str, Any]:
    valid_payload = {
        "requested_by": "opencode",
        "task_kind": DEMO_TASK_KIND,
        "workflow_id": "wf-h2-offline",
        "idempotency_key": "idem-h2-001",
        "instruction": "Executar apenas validacao inofensiva demo_noop.",
        "allowed_domains": ["example.com"],
        "max_steps": 2,
        "max_duration_seconds": 30,
    }
    validated = validate_opencode_submission(valid_payload)

    forbidden_code_rejected = False
    try:
        validate_opencode_submission({**valid_payload, "code": "print('nope')"})
    except GatewayValidationError:
        forbidden_code_rejected = True

    unauthorized_domain_rejected = False
    try:
        validate_opencode_submission({**valid_payload, "allowed_domains": ["evil.example.org"]})
    except GatewayValidationError:
        unauthorized_domain_rejected = True

    non_demo_task_rejected = False
    try:
        validate_opencode_submission({**valid_payload, "task_kind": "shell_exec"})
    except GatewayValidationError:
        non_demo_task_rejected = True

    identical_tokens_rejected = False
    try:
        GatewayServerConfig(
            opencode_token="same-token-value-123456",
            worker_token="same-token-value-123456",
            certfile="/tmp/fake-cert.pem",
            keyfile="/tmp/fake-key.pem",
        ).validate()
    except ValueError:
        identical_tokens_rejected = True

    missing_tls_rejected = False
    try:
        GatewayServerConfig(
            opencode_token="opencode-token-abc-123456",
            worker_token="worker-token-xyz-987654",
            certfile="",
            keyfile="",
        ).validate()
    except ValueError:
        missing_tls_rejected = True

    fake_secret = "demo-fake-secret-value-123456"
    fake_sk = "sk-demoFakeOpenAiKey999999"
    audit_event = build_audit_event(
        event="h2_offline_rehearsal",
        actor="opencode",
        route=OPENCODE_ROUTES["submit_task"],
        status_code=200,
        outcome="validated",
        reason=f"Amostra api_key={fake_secret} OPENAI_API_KEY={fake_sk}",
        workflow_id=validated["workflow_id"],
        idempotency_key=validated["idempotency_key"],
    )
    audit_json = json.dumps(audit_event, ensure_ascii=False)
    audit_redacted = (fake_secret not in audit_json) and (fake_sk not in audit_json)

    worker_routes = dict(OFFICIAL_GATEWAY_ENDPOINTS)
    all_passed = all(
        [
            len(worker_routes) == 6,
            validated["task_kind"] == DEMO_TASK_KIND,
            forbidden_code_rejected,
            unauthorized_domain_rejected,
            non_demo_task_rejected,
            identical_tokens_rejected,
            missing_tls_rejected,
            audit_redacted,
        ]
    )
    return {
        "stage": "H2",
        "name": "Gateway HTTPS minimo (ensaio de contrato offline)",
        "status": "passed_offline_contract" if all_passed else "failed_offline_contract",
        "network_calls_made": False,
        "tunnels_or_public_endpoints_created": False,
        "worker_routes_count": len(worker_routes),
        "worker_routes": worker_routes,
        "opencode_routes": dict(OPENCODE_ROUTES),
        "checks": {
            "valid_demo_noop_accepted": validated["task_kind"] == DEMO_TASK_KIND,
            "forbidden_code_key_rejected": forbidden_code_rejected,
            "unauthorized_domain_rejected": unauthorized_domain_rejected,
            "non_demo_task_kind_rejected": non_demo_task_rejected,
            "identical_role_tokens_rejected": identical_tokens_rejected,
            "missing_tls_files_rejected": missing_tls_rejected,
            "audit_event_secret_redacted": audit_redacted,
        },
    }


def run_h3_conversation_plan() -> dict[str, Any]:
    return {
        "stage": "H3",
        "name": "Conversa real assistida OpenCode -> Ollama/Qwen",
        "status": "prepared_not_executed",
        "live_chat_executed": False,
        "safe_probe_prompt": _DEFAULT_PROBE_PROMPT,
        "mode": "conversation",
        "verification_checklist": [
            "Confirmar 'opencode_reply_verified == true' com resposta textual nao vazia.",
            "Conferir 'provider_reported == \"ollama\"' e 'model_reported' compativel com qwen3-1.7b-32k ou qwen3:1.7b.",
            "Se metadados forem ausentes ou divergentes, aceitar apenas o estado honesto 'opencode_responded_model_unverified'.",
            "Confirmar 'executed_actions == false' e ausencia de chamadas de ferramentas.",
            "Confirmar que nenhum provedor pago externo foi acionado.",
        ],
        "operator_command_when_authorized": "bash brain/scripts/check_brain_runtime.sh --live-chat --save-evidence",
        "operator_command_windows_when_authorized": "powershell -ExecutionPolicy Bypass -File brain\\scripts\\check_brain_runtime.ps1 -LiveChat -SaveEvidence",
        "blocking_note": "Nao executado nesta revisao (proibido acionar --live-chat/-LiveChat na REV22; requer OpenCode + Ollama ativos na maquina do fundador e autorizacao expressa).",
    }


def run_h4_memory_rehearsal() -> dict[str, Any]:
    fake_secret = "demo-fake-mem-secret-1234567890"
    fake_openai = "sk-demoFakeOpenAiSecret777777"
    fake_db_pw = "super-fake-db-password-999"
    long_filler = "contexto " * 45  # > 360 chars to verify search beyond 280-char preview
    tail_marker = "MARCADOR-FINAL-REV20"
    with tempfile.TemporaryDirectory(prefix="eda_h4_mem_") as tmp:
        store = EpisodicMarkdownStore(tmp)
        first = store.append_episode(
            title="Homologacao H4 Memoria Episodica",
            content=(
                f"Registro sintetico H4 com api_key={fake_secret}, "
                f"OPENAI_API_KEY={fake_openai}, DB_PASSWORD={fake_db_pw}. "
                f"{long_filler} {tail_marker}"
            ),
            tags=["h4", "homologacao"],
            mode="conversation",
            session_id="sess-h4-a",
        )
        duplicate = store.append_episode(
            title="Homologacao H4 Memoria Episodica",
            content=(
                f"Registro sintetico H4 com api_key={fake_secret}, "
                f"OPENAI_API_KEY={fake_openai}, DB_PASSWORD={fake_db_pw}. "
                f"{long_filler} {tail_marker}"
            ),
            tags=["h4", "homologacao"],
            mode="conversation",
            session_id="sess-h4-a",
        )
        other_sess = store.append_episode(
            title="Episodio Sessao B",
            content="Conteudo isolado da sessao B.",
            tags=["h4"],
            mode="conversation",
            session_id="sess-h4-b",
        )
        # Encerra instancia atual para comprovar persistencia apos reabertura limpa.
        del store

        reopened = EpisodicMarkdownStore(tmp)
        matches_a = reopened.search_episodes(tail_marker, limit=5, session_id="sess-h4-a")
        matches_b = reopened.search_episodes(tail_marker, limit=5, session_id="sess-h4-b")
        raw_path = Path(tmp) / first["filename"]
        raw_text = raw_path.read_text(encoding="utf-8") if raw_path.is_file() else ""
        integrity_clean = bool(matches_a) and matches_a[0].get("integrity_ok") is True

        # Simula adulteracao em disco e confirma deteccao de integridade.
        raw_path.write_text(raw_text + "\nadulterado\n", encoding="utf-8")
        tampered = reopened.list_episodes(limit=5, session_id="sess-h4-a")
        integrity_tamper_detected = bool(tampered) and tampered[0].get("integrity_ok") is False

        overview = build_memory_overview(tmp)

    mem_by_name = {b["name"]: b for b in overview["backends"]}
    persisted_ok = len(matches_a) == 1 and matches_a[0]["sha256"] == first["sha256"]
    isolation_ok = len(matches_b) == 0 and other_sess["session_id"] == "sess-h4-b"
    dedup_ok = (not first["deduplicated"]) and bool(duplicate["deduplicated"])
    redacted_ok = (
        bool(raw_text)
        and (fake_secret not in raw_text)
        and (fake_openai not in raw_text)
        and (fake_db_pw not in raw_text)
    )
    honest_backends_ok = (
        not mem_by_name["MemSearch"]["operational"]
        and not mem_by_name["Graphiti"]["operational"]
        and not overview["durable_production_backend_ready"]
        and not overview["brain_chat_auto_memory_integrated"]
        and not overview["cross_session_live_verified"]
    )
    all_passed = all(
        [
            persisted_ok,
            isolation_ok,
            dedup_ok,
            redacted_ok,
            integrity_clean,
            integrity_tamper_detected,
            honest_backends_ok,
        ]
    )

    return {
        "stage": "H4",
        "name": "Memoria episodica provisoria (write -> close -> reopen -> retrieve)",
        "status": "passed_offline_rehearsal" if all_passed else "failed_offline_rehearsal",
        "checks": {
            "write_close_reopen_retrieve_ok": persisted_ok,
            "full_body_search_beyond_preview_ok": persisted_ok,
            "session_isolation_ok": isolation_ok,
            "sha256_deduplication_ok": dedup_ok,
            "secret_redacted_on_disk": redacted_ok,
            "integrity_verification_ok": integrity_clean and integrity_tamper_detected,
            "honest_non_operational_backends_ok": honest_backends_ok,
        },
        "markdown_index_mode": first["index_mode"],
        "brain_chat_auto_memory_integrated": bool(overview["brain_chat_auto_memory_integrated"]),
        "cross_session_live_verified": bool(overview["cross_session_live_verified"]),
        "memsearch_operational": bool(mem_by_name["MemSearch"]["operational"]),
        "graphiti_operational": bool(mem_by_name["Graphiti"]["operational"]),
        "durable_production_backend_ready": bool(overview["durable_production_backend_ready"]),
    }


def run_h5_kaggle_plan(root: Path) -> dict[str, Any]:
    manifest_path = root / EXPECTED_MANIFEST_PATH
    notebook_path = root / EXPECTED_NOTEBOOK_PATH
    manifest_raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_sha256 = _sha256_file(manifest_path)
    notebook_sha256 = _sha256_file(notebook_path)

    owner_ok = manifest_raw.get("kaggle_owner") == EXPECTED_KAGGLE_OWNER
    slug_ok = manifest_raw.get("kernel_slug") == EXPECTED_KAGGLE_SLUG
    nb_hash_ok = notebook_sha256 == manifest_raw.get("expected_notebook_sha256")
    locks_ok = all(
        [
            manifest_raw.get("enable_internet") is False,
            manifest_raw.get("authorize_internet") is False,
            manifest_raw.get("enable_gpu") is False,
            manifest_raw.get("is_private") is True,
            manifest_raw.get("push_mode") == "no_run",
            manifest_raw.get("allow_create_new_notebook") is False,
            manifest_raw.get("auto_run_enabled") is False,
        ]
    )
    all_ok = owner_ok and slug_ok and nb_hash_ok and locks_ok
    return {
        "stage": "H5",
        "name": "Integracao Kaggle Worker (contrato demo_noop e travas de seguranca)",
        "status": "prepared_not_executed" if all_ok else "failed_manifest_check",
        "remote_kaggle_executed": False,
        "target_notebook": f"{EXPECTED_KAGGLE_OWNER}/{EXPECTED_KAGGLE_SLUG}",
        "manifest_path": EXPECTED_MANIFEST_PATH,
        "manifest_sha256": manifest_sha256,
        "notebook_path": EXPECTED_NOTEBOOK_PATH,
        "notebook_sha256": notebook_sha256,
        "checks": {
            "owner_matches": owner_ok,
            "slug_matches": slug_ok,
            "notebook_sha256_matches_manifest": nb_hash_ok,
            "safety_locks_preserved": locks_ok,
        },
        "demo_noop_contract_checklist": [
            "Comunicacao exclusiva via Gateway HTTPS autorizado (zero acesso direto ao PostgreSQL).",
            "Execucao limitada ao task_kind='demo_noop' e dominio 'example.com'.",
            "Sem habilitar Internet, GPU ou execucao remota automatica sem autorizacao expressa do fundador.",
            "Conferir recibo/auditoria sanitizada e ausencia de --enable_local_env.",
        ],
    }


def run_h6_continuity_rehearsal() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="eda_h6_cont_") as tmp:
        base = Path(tmp)
        session_root = base / "session_a"
        backup_dir = base / "backups"
        restore_root = base / "session_b"

        # Prepara um checkpoint concluido para validar ledger anti-duplicacao apos restore.
        ckpt_store = CheckpointStore(session_root / "checkpoints", session_root / "artifacts")
        now = time.time()
        ckpt_store.save(
            TaskCheckpoint(
                schema_version="1",
                task_id="task-h6-done",
                workflow_id="wf-h6",
                idempotency_key="idem-h6-done",
                attempt=1,
                lease_id="lease-h6-1",
                lease_generation=1,
                step_index=2,
                max_steps=2,
                status="completed",
                current_url="https://example.com",
                last_action="done",
                classification="completed",
                reason="ensaio offline H6",
                started_at_epoch=now,
                updated_at_epoch=now,
                elapsed_seconds=1.5,
                executed_action_keys=["act-h6-1"],
            )
        )

        rc_start, out_start = _run_session_helper(
            ["start-session", "--session-id", "sess-h6-a", "--session-root", str(session_root)]
        )
        rc_mb, out_mb = _run_session_helper(
            [
                "maybe-backup",
                "--session-id",
                "sess-h6-a",
                "--session-root",
                str(session_root),
                "--backup-dir",
                str(backup_dir),
                "--elapsed-seconds",
                "25200",
            ]
        )
        archive_path = str(out_mb.get("backup", {}).get("archive_path", ""))
        manifest_path = str(out_mb.get("backup", {}).get("manifest_path", ""))

        rc_verify, out_verify = _run_session_helper(
            ["verify", "--archive", archive_path, "--manifest", manifest_path]
        )
        rc_restore, out_restore = _run_session_helper(
            [
                "restore",
                "--archive",
                archive_path,
                "--manifest",
                manifest_path,
                "--target-root",
                str(restore_root),
            ]
        )
        prev_clock_exists = (restore_root / "session_state" / "previous_session_clock.json").is_file()
        active_clock_inherited = (restore_root / "session_state" / "session_clock.json").exists()

        rc_resume, out_resume = _run_session_helper(
            [
                "check-resume",
                "--session-root",
                str(restore_root),
                "--task-id",
                "task-h6-done",
                "--idempotency-key",
                "idem-h6-done",
            ]
        )
        rc_mismatch, out_mismatch = _run_session_helper(
            ["start-session", "--session-id", "sess-h6-OTHER", "--session-root", str(session_root)]
        )

    checks = {
        "start_session_ok": rc_start == 0 and bool(out_start.get("ok")),
        "maybe_backup_7h_verified": rc_mb == 0 and bool(out_mb.get("triggered")) and bool(out_mb.get("verified")),
        "verify_archive_ok": rc_verify == 0 and bool(out_verify.get("valid")),
        "restore_ok": rc_restore == 0 and bool(out_restore.get("ok")),
        "previous_session_clock_preserved": prev_clock_exists and not active_clock_inherited,
        "completed_task_resume_blocked": rc_resume == 2 and out_resume.get("decision") == "skip_already_completed",
        "divergent_session_id_rejected_fail_closed": (
            rc_mismatch != 0 and out_mismatch.get("error_code") == "session_clock_identity_mismatch"
        ),
    }
    all_passed = all(checks.values())
    return {
        "stage": "H6",
        "name": "Continuidade, backup 7h, restauracao e fail-closed de identidade",
        "status": "passed_offline_rehearsal" if all_passed else "failed_offline_rehearsal",
        "checks": checks,
    }


def build_h1_h6_report(root: Path | None = None) -> dict[str, Any]:
    base = Path(root).resolve() if root is not None else REPO_ROOT
    h1 = run_h1_diagnostics(base)
    h2 = run_h2_gateway_contract()
    h3 = run_h3_conversation_plan()
    h4 = run_h4_memory_rehearsal()
    h5 = run_h5_kaggle_plan(base)
    h6 = run_h6_continuity_rehearsal()

    offline_ok = (
        h1["status"] == "prepared_offline_ok"
        and h2["status"] == "passed_offline_contract"
        and h4["status"] == "passed_offline_rehearsal"
        and h5["status"] == "prepared_not_executed"
        and h6["status"] == "passed_offline_rehearsal"
    )
    return {
        "ok": offline_ok,
        "plan_id": "rev22-h1-h6-assisted-homologation",
        "live_chat_executed": False,
        "remote_kaggle_executed": False,
        "network_calls_made": False,
        "enable_local_env": False,
        "classification_matrix": build_classification_matrix(base),
        "opencode_effective_permissions": h1["opencode_effective_permissions"],
        "stages": {
            "H1_diagnostics": h1,
            "H2_gateway_contract": h2,
            "H3_conversation_plan": h3,
            "H4_memory_rehearsal": h4,
            "H5_kaggle_plan": h5,
            "H6_continuity_rehearsal": h6,
        },
    }


def main() -> int:
    report = build_h1_h6_report()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
