"""Celula unica para executar o cerebro real no notebook existente do Kaggle:
    claudiorobertomelo/notebook47bff6217d

Nao cria outro notebook. Preserva seguranca (loopback 127.0.0.1, zero tuneis
publicos, zero gravacao de senhas, backup verificavel SHA-256 em /kaggle/working).

Uso dentro do notebook Kaggle (com Internet ON quando for instalar/baixar Qwen):
    ENABLE_INTERNET_INSTALL = True
    ENABLE_LIVE_CHAT = True
    exec(open('/kaggle/working/eda_repo/kaggle_brain/run_kaggle_brain_cell.py').read())
"""
from __future__ import annotations

import json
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
    start_loopback_services,
)
from kaggle_brain.homologation_battery import run_kaggle_brain_battery  # noqa: E402
from kaggle_brain.persistence import (  # noqa: E402
    checkpoint_and_backup,
    restore_latest_backup,
    save_environment_manifest,
)

# Flags explicitas de controle na execucao interativa do notebook
ENABLE_INTERNET_INSTALL = globals().get("ENABLE_INTERNET_INSTALL", False)
ENABLE_START_SERVICES = globals().get("ENABLE_START_SERVICES", False)
ENABLE_LIVE_CHAT = globals().get("ENABLE_LIVE_CHAT", False)
SESSION_ID = globals().get("SESSION_ID", "kaggle-brain-rev24-session-001")

cfg = load_kaggle_brain_config()
state_root = Path(cfg["paths"]["kaggle_state_root"]) if Path("/kaggle").exists() else (WORK_DIR / ".kaggle_brain_local_state")
backup_dir = Path(cfg["paths"]["kaggle_backup_dir"]) if Path("/kaggle").exists() else (WORK_DIR / ".kaggle_brain_local_backups")
search_dirs = [backup_dir, Path(cfg["paths"]["kaggle_input_root"])] if Path("/kaggle").exists() else [backup_dir]

# 1. Restaura backup verificado anterior (se existir) antes de iniciar
restore_info = restore_latest_backup(search_dirs=search_dirs, target_state_root=state_root)
print("RESTORE:", json.dumps(restore_info, ensure_ascii=False))

# 2. Inventario real + manifesto de ambiente
snapshot = build_environment_snapshot(cfg, check_services=False)
save_environment_manifest(state_root, snapshot)
print("ENV_SNAPSHOT:", json.dumps({
    "target_notebook": snapshot["target_notebook"],
    "is_kaggle_runtime": snapshot["is_kaggle_runtime"],
    "ram_total_mb": snapshot["ram_total_mb"],
    "gpu": snapshot["gpu"],
    "safe_for_32k": snapshot["hardware_profile"]["safe_for_32k"],
}, ensure_ascii=False))

# 3. Instalacao idempotente (somente quando autorizado)
if ENABLE_INTERNET_INSTALL:
    inst = install_and_prepare_runtime(confirm_internet=True, config=cfg)
    print("INSTALL:", json.dumps(inst, ensure_ascii=False))

# 4. Inicializacao loopback (127.0.0.1 apenas)
if ENABLE_START_SERVICES:
    started = start_loopback_services(config=cfg, ensure_models=True)
    print("START:", json.dumps(started, ensure_ascii=False))

# 5. Bateria H1-H9 (honesta: bloqueia live-chat sem RAM >= 8192 MB ou ENABLE_LIVE_CHAT=True)
evidence_path = state_root / "artifacts" / f"{SESSION_ID}_h1_h9_evidence.json"
battery = run_kaggle_brain_battery(
    confirm_live_chat=bool(ENABLE_LIVE_CHAT),
    state_root=state_root,
    output_path=evidence_path,
    config=cfg,
)
print("BATTERY_SUMMARY:", json.dumps({
    k: (v.get("status") if isinstance(v, dict) else v)
    for k, v in battery.items()
    if k.startswith("h") or k == "live_blocked_reason"
}, ensure_ascii=False))

# 6. Checkpoint + backup verificavel SHA-256
backup_info = checkpoint_and_backup(
    session_id=SESSION_ID,
    state_root=state_root,
    backup_dir=backup_dir,
    notes="Auto-backup pos-bateria REV24",
)
print("BACKUP:", json.dumps({
    "archive_path": backup_info.get("archive_path"),
    "archive_sha256": backup_info.get("archive_sha256"),
    "file_count": backup_info.get("file_count"),
}, ensure_ascii=False))
