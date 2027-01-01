"""Celula unica REV26 para executar o cerebro real no notebook existente do Kaggle:
    claudiorobertomelo/notebook47bff6217d

Nao cria outro notebook. Preserva seguranca (loopback 127.0.0.1, zero tuneis
publicos, zero gravacao de senhas, backup verificavel SHA-256 + bundle de Dataset
PRIVADO com isPrivate=true).

Uso dentro do notebook Kaggle (com Internet ON quando for instalar/baixar Qwen):
    ENABLE_INTERNET_INSTALL = True
    ENABLE_START_SERVICES = True
    ENABLE_LIVE_CHAT = True
    ENABLE_PRIVATE_DATASET_SYNC = False  # mude para True se credenciais Kaggle estiverem no ambiente seguro
    SESSION_ID = "kaggle-brain-rev26-001"
    exec(open('/kaggle/working/eda_repo/kaggle_brain/run_kaggle_brain_cell.py').read())

Ao final, conversa real imediata disponivel no objeto global `brain`:
    print(brain.ask("Ola! Qual e o seu papel na Empresa Digital Autonoma?"))
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

WORK_DIR = Path("/kaggle/working/eda_repo") if Path("/kaggle").exists() else Path.cwd()
for entry in (str(WORK_DIR), str(WORK_DIR / "kaggle_worker" / "src")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from kaggle_brain.bootstrap_kaggle_brain import (  # noqa: E402
    build_environment_snapshot,
    install_and_prepare_runtime,
    load_kaggle_brain_config,
    select_runtime_profile,
    start_loopback_services,
)
from kaggle_brain.brain_session import BrainCoordinator  # noqa: E402
from kaggle_brain.homologation_battery import run_kaggle_brain_battery  # noqa: E402
from kaggle_brain.kaggle_access import inspect_kaggle_credentials  # noqa: E402
from kaggle_brain.persistence import (  # noqa: E402
    checkpoint_and_backup,
    prepare_private_dataset_bundle,
    restore_latest_backup,
    save_environment_manifest,
    sync_backup_to_private_dataset,
)
from kaggle_brain.runtime_health import collect_runtime_health  # noqa: E402

# Flags explicitas de controle na execucao interativa do notebook
ENABLE_INTERNET_INSTALL = globals().get("ENABLE_INTERNET_INSTALL", False)
ENABLE_START_SERVICES = globals().get("ENABLE_START_SERVICES", False)
ENABLE_LIVE_CHAT = globals().get("ENABLE_LIVE_CHAT", False)
ENABLE_PRIVATE_DATASET_SYNC = globals().get("ENABLE_PRIVATE_DATASET_SYNC", False)
SESSION_ID = globals().get("SESSION_ID", "kaggle-brain-rev26-001")
PRIVATE_DATASET_SLUG = globals().get("PRIVATE_DATASET_SLUG", "eda-brain-private-state")

cfg = load_kaggle_brain_config()
state_root = Path(cfg["paths"]["kaggle_state_root"]) if Path("/kaggle").exists() else (WORK_DIR / ".kaggle_brain_local_state")
backup_dir = Path(cfg["paths"]["kaggle_backup_dir"]) if Path("/kaggle").exists() else (WORK_DIR / ".kaggle_brain_local_backups")
bundle_dir = backup_dir / "private_dataset_bundle"
search_dirs = [backup_dir, Path(cfg["paths"]["kaggle_input_root"])] if Path("/kaggle").exists() else [backup_dir]

# 1. Restaura backup verificado anterior (working ou Dataset privado em /kaggle/input)
restore_info = restore_latest_backup(search_dirs=search_dirs, target_state_root=state_root)
print("RESTORE:", json.dumps(restore_info, ensure_ascii=False))

# 2. Inventario real + perfil adaptativo (32K ou fallback 8K) + manifesto de ambiente
snapshot = build_environment_snapshot(cfg, check_services=False)
profile = select_runtime_profile(snapshot, cfg)
save_environment_manifest(state_root, {**snapshot, "adaptive_runtime_profile": profile})
print("ENV_SNAPSHOT:", json.dumps({
    "target_notebook": snapshot["target_notebook"],
    "is_kaggle_runtime": snapshot["is_kaggle_runtime"],
    "ram_total_mb": snapshot["ram_total_mb"],
    "disk_free_mb": snapshot["disk_free_mb"],
    "gpu": snapshot["gpu"],
    "selected_profile": profile["profile_name"],
    "selected_model": profile["model_name"],
    "selected_num_ctx": profile["num_ctx"],
    "kaggle_creds_configured": inspect_kaggle_credentials()["configured"],
}, ensure_ascii=False))

# 3. Instalacao idempotente (somente quando autorizado; inclui zstd para Ollama)
if ENABLE_INTERNET_INSTALL:
    inst = install_and_prepare_runtime(confirm_internet=True, config=cfg)
    print("INSTALL:", json.dumps(inst, ensure_ascii=False))

# 4. Inicializacao loopback (127.0.0.1 apenas) com logs sanitizados e fallback seguro 8K
active_start = None
if ENABLE_START_SERVICES:
    active_start = start_loopback_services(
        config=cfg,
        ensure_models=True,
        state_root=state_root,
        model_override=profile["model_name"],
        num_ctx_override=profile["num_ctx"],
    )
    if (not active_start.get("ok")) and profile.get("fallback_model_allowed") and profile["model_name"] != cfg["runtime"]["base_model"]:
        print("START_PRIMARY_FAILED_TRYING_8K_FALLBACK:", json.dumps(active_start, ensure_ascii=False))
        active_start = start_loopback_services(
            config=cfg,
            ensure_models=True,
            state_root=state_root,
            model_override=cfg["runtime"]["base_model"],
            num_ctx_override=cfg["runtime"]["fallback_num_ctx"],
        )
    print("START:", json.dumps(active_start, ensure_ascii=False))

active_model = (active_start or {}).get("active_model") or profile["model_name"]
active_num_ctx = (active_start or {}).get("active_num_ctx") or profile["num_ctx"]
session_oc_pw = os.environ.get("OPENCODE_SERVER_PASSWORD") or None

# 5. Bateria H1-H9 + 11 criterios REV26 (respeita modelo ativo em 32K ou fallback 8K)
evidence_path = state_root / "artifacts" / f"{SESSION_ID}_h1_h9_evidence.json"
battery = run_kaggle_brain_battery(
    confirm_live_chat=bool(ENABLE_LIVE_CHAT),
    state_root=state_root,
    output_path=evidence_path,
    target_model_override=active_model,
    num_ctx_override=active_num_ctx,
    opencode_password=session_oc_pw,
    config=cfg,
)
print("BATTERY_SUMMARY:", json.dumps({
    "rev26_criteria": battery.get("rev26_criteria"),
    "rev24_1_matrix": {k: v.get("status") for k, v in battery.get("rev24_1_matrix", {}).items()},
    "live_blocked_reason": battery.get("live_blocked_reason"),
    "active_target_model": battery.get("active_target_model"),
    "bridge_probe_status": battery.get("bridge_probe", {}).get("status"),
    "bridge_live_tested": battery.get("bridge_probe", {}).get("live_bridge_tested"),
}, ensure_ascii=False, indent=2))

if ENABLE_START_SERVICES:
    rh = collect_runtime_health(
        ollama_url=cfg["runtime"]["ollama_base_url"],
        opencode_url=cfg["runtime"]["opencode_server_url"],
        opencode_password=session_oc_pw,
        state_root=state_root,
        target_model=active_model,
    )
    print("RUNTIME_HEALTH:", json.dumps(rh, ensure_ascii=False))

# 6. Checkpoint + backup verificavel SHA-256 + bundle para Dataset PRIVADO
backup_info = checkpoint_and_backup(
    session_id=SESSION_ID,
    state_root=state_root,
    backup_dir=backup_dir,
    notes="Auto-backup pos-bateria REV26",
)
bundle_info = prepare_private_dataset_bundle(
    archive_path=backup_info["archive_path"],
    manifest_path=backup_info["manifest_path"],
    staging_dir=bundle_dir,
    kaggle_owner=cfg["target_notebook"]["kaggle_owner"],
    dataset_slug=PRIVATE_DATASET_SLUG,
)
sync_info = {"synced": False, "reason": "sync_flag_disabled"}
if ENABLE_PRIVATE_DATASET_SYNC:
    sync_info = sync_backup_to_private_dataset(
        bundle=bundle_info,
        version_message=f"REV26 verified backup {SESSION_ID}",
    )
print("BACKUP_AND_PERSISTENCE:", json.dumps({
    "archive_path": backup_info.get("archive_path"),
    "archive_sha256": backup_info.get("archive_sha256"),
    "private_dataset_id": bundle_info.get("dataset_id"),
    "is_private": bundle_info.get("is_private"),
    "sync_status": sync_info,
    "evidence_file": str(evidence_path),
}, ensure_ascii=False))

# 7. Expoe o objeto global `brain` para conversa real imediata no notebook
brain = BrainCoordinator(
    state_root=state_root,
    backup_dir=backup_dir,
    opencode_url=cfg["runtime"]["opencode_server_url"],
    ollama_url=cfg["runtime"]["ollama_base_url"],
    opencode_password=session_oc_pw,
    active_model=active_model,
    private_dataset_slug=PRIVATE_DATASET_SLUG,
    config=cfg,
)
print(
    "BRAIN_READY: use brain.ask('...'), brain.remember('titulo', 'texto'), "
    "brain.ask_with_memory('...'), brain.run_mission('id', '...'), brain.health() "
    "ou brain.save_checkpoint()."
)
