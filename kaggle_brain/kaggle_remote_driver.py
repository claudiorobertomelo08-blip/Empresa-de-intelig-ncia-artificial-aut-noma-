"""Driver remoto oficial e seguro para operar o notebook Kaggle existente (REV27).

Alvo unico autorizado: claudiorobertomelo/notebook47bff6217d (isPrivate=True).
Nao abre portas publicas, nao cria tuneis, nao inventa nem imprime credenciais.
Quando KAGGLE_API_TOKEN (ou KAGGLE_USERNAME+KAGGLE_KEY) estiver presente no ambiente
seguro, permite:
  1) --check          : verifica acesso real (booleanos apenas) e status do notebook.
  2) --push-and-run   : envia eda_kaggle_brain_rev27.ipynb ao notebook existente e acompanha status.
  3) --pull-evidence  : baixa apenas JSON sanitizado de evidencia do Output oficial.
  4) --enqueue-mission: grava missao validada na fila privada inbox.jsonl (sem shell/segredos).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
_KW_SRC = _REPO_ROOT / "kaggle_worker" / "src"
if str(_KW_SRC) not in sys.path:
    sys.path.insert(0, str(_KW_SRC))

from kaggle_brain.bridge import FileMissionQueue  # noqa: E402
from kaggle_brain.kaggle_access import (  # noqa: E402
    TARGET_KERNEL_ID,
    KaggleAccessError,
    download_existing_kernel_output_json,
    get_existing_kernel_status,
    inspect_kaggle_credentials,
    list_existing_kernel_outputs,
    push_existing_kernel_notebook,
    wait_for_existing_kernel,
)

DEFAULT_NOTEBOOK = Path(__file__).resolve().parent / "notebooks" / "eda_kaggle_brain_rev27.ipynb"
DEFAULT_EVIDENCE_DIR = Path(__file__).resolve().parent / "evidence"


def check_remote_readiness() -> dict[str, Any]:
    creds = inspect_kaggle_credentials()
    out: dict[str, Any] = {
        "target_notebook": TARGET_KERNEL_ID,
        "credentials": creds,
        "api_access_verified": False,
        "remote_queue_sync_status": "not_verified_requires_private_dataset_sync_and_kaggle_auth",
        "token_scope_warning": (
            "Tokens legados kaggle.json tem acesso amplo a conta inteira. "
            "Prefira token KGAT_ com menor escopo disponivel; nao assuma restricao automatica a um unico notebook."
        ),
        "kernel_status": None,
        "error_code": None,
    }
    if not creds["configured"]:
        out["error_code"] = "credentials_missing"
        return out
    try:
        st = get_existing_kernel_status(TARGET_KERNEL_ID)
        out["api_access_verified"] = True
        out["kernel_status"] = st
    except KaggleAccessError as exc:
        out["error_code"] = exc.code
        out["detail"] = str(exc)
    return out


def stage_mission_queue_bundle(
    *,
    state_root: str | Path,
    staging_dir: str | Path,
    kaggle_owner: str = "claudiorobertomelo",
    dataset_slug: str = "eda-brain-private-state",
) -> dict[str, Any]:
    """Empacota inbox.jsonl validado com metadata privado (isPrivate=true).

    IMPORTANTE: preparar este bundle NAO comprova entrega remota ao Kaggle.
    A entrega remota exige upload autenticado (API/CLI) e leitura do Output real.
    """
    import shutil

    q = FileMissionQueue(state_root)
    if not q.inbox_path.is_file():
        return {"ok": False, "reason": "inbox_empty", "remote_delivered": False}
    stage = Path(staging_dir).resolve()
    stage.mkdir(parents=True, exist_ok=True)
    dst_inbox = stage / "inbox.jsonl"
    shutil.copy2(q.inbox_path, dst_inbox)
    meta = {
        "title": "EDA Brain Private State Backup",
        "id": f"{kaggle_owner}/{dataset_slug}",
        "licenses": [{"name": "other"}],
        "isPrivate": True,
    }
    meta_path = stage / "dataset-metadata.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "dataset_id": meta["id"],
        "is_private": True,
        "staged_inbox_path": str(dst_inbox),
        "metadata_path": str(meta_path),
        "remote_delivered": False,
        "note": "Staged localmente; sincronizacao remota real requer credencial Kaggle autenticada.",
    }


def run_remote_push(
    *,
    notebook_path: Path = DEFAULT_NOTEBOOK,
    enable_gpu: bool = False,
    wait: bool = False,
    dataset_sources: list[str] | None = None,
) -> dict[str, Any]:
    creds = inspect_kaggle_credentials()
    if not creds["configured"]:
        return {"ok": False, "error_code": "credentials_missing", "target_notebook": TARGET_KERNEL_ID}
    try:
        push_res = push_existing_kernel_notebook(
            notebook_path=notebook_path,
            kernel_id=TARGET_KERNEL_ID,
            enable_internet=True,
            enable_gpu=enable_gpu,
            dataset_sources=dataset_sources,
        )
        if wait:
            wait_res = wait_for_existing_kernel(kernel_id=TARGET_KERNEL_ID)
            return {"ok": bool(push_res.get("ok")), "push": push_res, "wait": wait_res}
        return {"ok": bool(push_res.get("ok")), "push": push_res}
    except KaggleAccessError as exc:
        return {"ok": False, "error_code": exc.code, "detail": str(exc)}


def pull_evidence_json(
    *,
    file_name: str = "kaggle-brain-rev27-001_h1_h9_evidence.json",
    dest_dir: Path = DEFAULT_EVIDENCE_DIR,
) -> dict[str, Any]:
    creds = inspect_kaggle_credentials()
    if not creds["configured"]:
        return {"ok": False, "error_code": "credentials_missing", "target_notebook": TARGET_KERNEL_ID}
    try:
        listing = list_existing_kernel_outputs(TARGET_KERNEL_ID)
        dl = download_existing_kernel_output_json(
            file_name=file_name,
            dest_path=dest_dir / Path(file_name).name,
            kernel_id=TARGET_KERNEL_ID,
        )
        return {"ok": bool(dl.get("ok")), "outputs_found": listing["output_count"], "download": dl}
    except KaggleAccessError as exc:
        return {"ok": False, "error_code": exc.code, "detail": str(exc)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Driver remoto oficial REV27 para claudiorobertomelo/notebook47bff6217d")
    parser.add_argument("--check", action="store_true", help="Verifica credenciais (booleanos) e status do notebook existente.")
    parser.add_argument("--push-and-run", action="store_true", help="Envia eda_kaggle_brain_rev27.ipynb ao notebook existente (isPrivate=True).")
    parser.add_argument("--gpu", action="store_true", help="Solicita GPU gratuita no push.")
    parser.add_argument("--wait", action="store_true", help="Aguarda termino apos push.")
    parser.add_argument("--dataset-source", action="append", default=[], help="Dataset privado a anexar em /kaggle/input.")
    parser.add_argument("--pull-evidence", action="store_true", help="Baixa JSON sanitizado de evidencia do Output.")
    parser.add_argument("--evidence-file", default="kaggle-brain-rev27-001_h1_h9_evidence.json")
    parser.add_argument("--enqueue-mission", default=None, help="Enfileira missao validada localmente em state_root/inbox.jsonl (nao sincroniza remotamente).")
    parser.add_argument("--stage-mission-dataset", action="store_true", help="Prepara bundle privado (isPrivate=true) para envio manual/autenticado da fila.")
    parser.add_argument("--staging-dir", default=str(_REPO_ROOT / ".kaggle_brain_local_backups" / "mission_inbox_bundle"))
    parser.add_argument("--state-root", default=str(_REPO_ROOT / ".kaggle_brain_local_state"))
    parser.add_argument("--mission-id", default="rev28-remote-001")
    parser.add_argument("--mode", default="planning")
    args = parser.parse_args(argv)

    if args.enqueue_mission:
        q = FileMissionQueue(args.state_root)
        entry = q.enqueue(mission_id=args.mission_id, mode=args.mode, prompt=args.enqueue_mission)
        print(json.dumps({"ok": True, "enqueued": entry, "inbox_path": str(q.inbox_path), "remote_delivered": False}, ensure_ascii=False, indent=2))
        return 0
    if args.stage_mission_dataset:
        res = stage_mission_queue_bundle(state_root=args.state_root, staging_dir=args.staging_dir)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 4
    if args.push_and_run:
        res = run_remote_push(enable_gpu=args.gpu, wait=args.wait, dataset_sources=args.dataset_source)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 2
    if args.pull_evidence:
        res = pull_evidence_json(file_name=args.evidence_file)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 3

    res = check_remote_readiness()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("api_access_verified") else 10


if __name__ == "__main__":
    raise SystemExit(main())
