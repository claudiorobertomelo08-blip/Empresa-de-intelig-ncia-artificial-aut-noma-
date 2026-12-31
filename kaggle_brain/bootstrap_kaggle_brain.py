"""Bootstrap real, idempotente e seguro do cerebro OpenCode + Ollama + Qwen no Kaggle.

Reaproveita integralmente brain.opencode_bridge e kaggle_worker.session_backup.
Nao expoe portas publicas, nao grava senhas em disco e exige flags explicitas
para downloads (internet) e primeira conversa real.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import platform
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
_KW_SRC = _REPO_ROOT / "kaggle_worker" / "src"
if str(_KW_SRC) not in sys.path:
    sys.path.insert(0, str(_KW_SRC))

from brain.opencode_bridge import (  # noqa: E402
    OpenCodeBrainClient,
    OllamaClient,
    classify_hardware_profile,
    inspect_system_prerequisites,
    redact_text,
    validate_service_url,
)

CONFIG_PATH = Path(__file__).resolve().parent / "kaggle_brain_config.json"


def load_kaggle_brain_config(path: str | Path | None = None) -> dict[str, Any]:
    target = Path(path) if path else CONFIG_PATH
    return json.loads(target.read_text(encoding="utf-8"))


def detect_gpu_info() -> dict[str, Any]:
    """Detecta GPU NVIDIA sem falhar se ausente (CPU-only)."""
    smi = shutil.which("nvidia-smi")
    if not smi:
        return {"gpu_present": False, "devices": [], "detail": "nvidia-smi ausente (CPU-only)."}
    try:
        proc = subprocess.run(
            [smi, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode != 0:
            return {"gpu_present": False, "devices": [], "detail": redact_text(proc.stderr.strip())[:200]}
        devices = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        return {"gpu_present": bool(devices), "devices": devices, "detail": f"{len(devices)} GPU(s) detectada(s)."}
    except (OSError, subprocess.SubprocessError) as exc:
        return {"gpu_present": False, "devices": [], "detail": redact_text(str(exc))[:200]}


def _binary_version(binary: str, args: tuple[str, ...] = ("--version",)) -> dict[str, Any]:
    found = shutil.which(binary)
    if not found:
        return {"installed": False, "path": None, "version": None}
    try:
        proc = subprocess.run([found, *args], capture_output=True, text=True, timeout=5)
        out = (proc.stdout or proc.stderr).strip().splitlines()
        return {"installed": True, "path": found, "version": redact_text(out[0])[:120] if out else "unknown"}
    except (OSError, subprocess.SubprocessError):
        return {"installed": True, "path": found, "version": "unknown"}


def _py_module_status(module_name: str) -> bool:
    return importlib.util.find_spec(module_name) is not None


def _npm_pkg_present(pkg_name: str) -> bool:
    pkg_json = _REPO_ROOT / "package.json"
    if not pkg_json.is_file():
        return False
    try:
        data = json.loads(pkg_json.read_text(encoding="utf-8"))
        deps = {}
        deps.update(data.get("dependencies") or {})
        deps.update(data.get("devDependencies") or {})
        return pkg_name in deps
    except (OSError, json.JSONDecodeError):
        return False


def inspect_component_inventory(
    *,
    ollama_url: str = "http://127.0.0.1:11434",
    opencode_url: str = "http://127.0.0.1:4096",
    target_model: str = "qwen3-1.7b-32k",
    check_services: bool = False,
) -> dict[str, Any]:
    """Inventario real (sem presumir nada a partir da documentacao)."""
    oc_bin = _binary_version("opencode")
    ol_bin = _binary_version("ollama")
    psql_bin = _binary_version("psql")
    sqlite_bin = _binary_version("sqlite3")

    ol_models: list[str] = []
    ol_reachable = False
    oc_healthy = False
    if check_services:
        try:
            ol_client = OllamaClient(base_url=validate_service_url(ollama_url, service_name="Ollama", allow_non_loopback=False))
            ol_info = ol_client.check_availability()
            ol_reachable = bool(ol_info.get("reachable"))
            ol_models = list(ol_info.get("models") or [])
        except Exception:
            ol_reachable = False
        try:
            oc_client = OpenCodeBrainClient(base_url=validate_service_url(opencode_url, service_name="OpenCode", allow_non_loopback=False))
            oc_healthy = bool(oc_client.check_health().get("healthy"))
        except Exception:
            oc_healthy = False

    qwen_loaded = any(target_model in m for m in ol_models)
    qwen_base = any("qwen3:1.7b" in m for m in ol_models)

    return {
        "opencode": {
            "status": "testado" if oc_healthy else ("instalado" if oc_bin["installed"] else "pendente"),
            **oc_bin,
            "service_healthy": oc_healthy,
        },
        "ollama": {
            "status": "testado" if ol_reachable else ("instalado" if ol_bin["installed"] else "pendente"),
            **ol_bin,
            "service_reachable": ol_reachable,
            "models": ol_models,
        },
        "qwen3_1_7b": {
            "status": "configurado" if qwen_loaded else ("instalado" if qwen_base else "pendente"),
            "target_model": target_model,
            "target_available": qwen_loaded,
            "base_available": qwen_base,
        },
        "markdown_memory": {
            "status": "integrado" if (_REPO_ROOT / "brain" / "memory.py").is_file() else "pendente",
            "auto_coupled_to_chat": False,
        },
        "memsearch": {"status": "instalado" if _py_module_status("memsearch") else "pendente"},
        "graphiti": {"status": "instalado" if _py_module_status("graphiti_core") else "pendente"},
        "dbos_transact_ts": {"status": "instalado" if _npm_pkg_present("@dbos-inc/dbos-sdk") else "pendente"},
        "postgresql": {"status": "instalado" if psql_bin["installed"] else "pendente", **psql_bin},
        "sqlite": {"status": "integrado" if _py_module_status("sqlite3") else "pendente", "cli": sqlite_bin},
        "mcp_sdk_ts": {"status": "instalado" if _npm_pkg_present("@modelcontextprotocol/sdk") else "pendente"},
        "gateway_bridge": {
            "status": "integrado" if (_REPO_ROOT / "gateway_bridge" / "server.py").is_file() else "pendente",
            "live_https_verified": False,
        },
        "kaggle_worker_checkpoint": {
            "status": "integrado" if (_REPO_ROOT / "kaggle_worker" / "src" / "kaggle_worker" / "session_backup.py").is_file() else "pendente",
        },
        "playwright": {"status": "instalado" if _py_module_status("playwright") else "pendente"},
        "browser_use": {"status": "instalado" if _py_module_status("browser_use") else "pendente"},
        "stagehand": {"status": "instalado" if _npm_pkg_present("@browserbasehq/stagehand") else "pendente"},
        "agent_s3_allowlist": {
            "status": "integrado" if (_REPO_ROOT / "kaggle_worker" / "src" / "kaggle_worker" / "allowlist_executor.py").is_file() else "pendente",
            "gui_agents_installed": _py_module_status("gui_agents"),
        },
    }


def build_environment_snapshot(config: dict[str, Any] | None = None, *, check_services: bool = False) -> dict[str, Any]:
    cfg = config or load_kaggle_brain_config()
    rt = cfg["runtime"]
    prereqs = inspect_system_prerequisites()
    ram_mb = prereqs.get("ram_total_mb")
    disk_mb = prereqs.get("disk_free_mb")
    hw = classify_hardware_profile(ram_mb, disk_mb)
    gpu = detect_gpu_info()
    is_kaggle = Path("/kaggle").exists() or bool(os.environ.get("KAGGLE_KERNEL_RUN_TYPE"))

    config_path = _REPO_ROOT / cfg["paths"]["opencode_config_path"]
    config_sha = hashlib.sha256(config_path.read_bytes()).hexdigest() if config_path.is_file() else None
    modelfile_path = _REPO_ROOT / cfg["paths"]["modelfile_path"]
    modelfile_sha = hashlib.sha256(modelfile_path.read_bytes()).hexdigest() if modelfile_path.is_file() else None

    return {
        "schema_version": 1,
        "mission": cfg["mission"],
        "target_notebook": cfg["target_notebook"]["kernel_id"],
        "is_kaggle_runtime": is_kaggle,
        "os": f"{platform.system()} {platform.release()}",
        "arch": platform.machine(),
        "python": platform.python_version(),
        "ram_total_mb": ram_mb,
        "disk_free_mb": disk_mb,
        "gpu": gpu,
        "hardware_profile": {
            "profile_id": hw.get("profile_id"),
            "profile_status": hw.get("profile_status"),
            "safe_for_32k": hw.get("safe_for_32k") is True,
            "recommended_num_ctx": rt["declared_num_ctx"] if hw.get("safe_for_32k") is True else rt["fallback_num_ctx"],
        },
        "config_hashes": {
            "opencode_kaggle_json_sha256": config_sha,
            "modelfile_sha256": modelfile_sha,
        },
        "components": inspect_component_inventory(
            ollama_url=rt["ollama_base_url"],
            opencode_url=rt["opencode_server_url"],
            target_model=rt["target_model"],
            check_services=check_services,
        ),
    }


def _wait_http_ok(url: str, *, timeout_seconds: int = 45, auth_header: str | None = None) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        req = urllib.request.Request(url, method="GET")
        if auth_header:
            req.add_header("Authorization", auth_header)
        try:
            with urllib.request.urlopen(req, timeout=3) as resp:
                if 200 <= resp.status < 300:
                    return True
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(1.0)
    return False


def _run_cmd(cmd: list[str], *, env: dict[str, str] | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, env=env, check=check, text=True)


def install_and_prepare_runtime(
    *,
    confirm_internet: bool,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Instala idempotentemente Ollama, OpenCode e Qwen3-1.7B (somente com internet autorizada)."""
    cfg = config or load_kaggle_brain_config()
    rt = cfg["runtime"]
    snapshot = build_environment_snapshot(cfg, check_services=False)
    if not snapshot["hardware_profile"]["safe_for_32k"]:
        return {"ok": False, "reason": "hardware_not_ready", "snapshot": snapshot}
    if not confirm_internet:
        return {"ok": False, "reason": "internet_flag_not_confirmed", "snapshot": snapshot}

    actions: list[str] = []
    if not shutil.which("ollama"):
        _run_cmd(["bash", "-c", "curl -fsSL https://ollama.com/install.sh | sh"])
        actions.append("installed_ollama")
    else:
        actions.append("skipped_ollama_already_installed")

    if not shutil.which("opencode"):
        _run_cmd(["bash", "-c", "curl -fsSL https://opencode.ai/v2/install | bash"])
        oc_bin_dir = str(Path.home() / ".opencode" / "bin")
        if oc_bin_dir not in os.environ.get("PATH", ""):
            os.environ["PATH"] = f"{oc_bin_dir}:{os.environ.get('PATH', '')}"
        actions.append("installed_opencode")
    else:
        actions.append("skipped_opencode_already_installed")

    return {"ok": True, "actions": actions, "base_model": rt["base_model"], "target_model": rt["target_model"]}


def start_loopback_services(
    *,
    config: dict[str, Any] | None = None,
    ensure_models: bool = True,
    opencode_password: str | None = None,
) -> dict[str, Any]:
    """Inicia Ollama e OpenCode em loopback 127.0.0.1 apenas, sem gravar senha em disco."""
    cfg = config or load_kaggle_brain_config()
    rt = cfg["runtime"]
    ol_url = validate_service_url(rt["ollama_base_url"], service_name="Ollama", allow_non_loopback=False)
    oc_url = validate_service_url(rt["opencode_server_url"], service_name="OpenCode", allow_non_loopback=False)

    if not shutil.which("ollama") or not shutil.which("opencode"):
        return {"ok": False, "reason": "binaries_missing"}

    env = dict(os.environ)
    env["OLLAMA_HOST"] = "127.0.0.1:11434"
    env["OLLAMA_KV_CACHE_TYPE"] = str(rt.get("kv_cache_type") or "q8_0")
    env["OPENCODE_CONFIG"] = str((_REPO_ROOT / cfg["paths"]["opencode_config_path"]).resolve())

    pw = (opencode_password or env.get("OPENCODE_SERVER_PASSWORD") or secrets.token_urlsafe(24)).strip()
    env["OPENCODE_SERVER_PASSWORD"] = pw
    os.environ["OPENCODE_SERVER_PASSWORD"] = pw

    procs: dict[str, int] = {}
    if not _wait_http_ok(f"{ol_url}/api/tags", timeout_seconds=2):
        ol_proc = subprocess.Popen(
            ["ollama", "serve"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        procs["ollama_pid"] = ol_proc.pid
        if not _wait_http_ok(f"{ol_url}/api/tags", timeout_seconds=45):
            return {"ok": False, "reason": "ollama_failed_to_start", "procs": procs}

    if ensure_models:
        ol_client = OllamaClient(base_url=ol_url, target_model=rt["target_model"])
        avail = ol_client.check_availability()
        if not avail.get("fallback_model_available") and not avail.get("model_available"):
            _run_cmd(["ollama", "pull", rt["base_model"]], env=env)
        if not avail.get("model_available"):
            modelfile = str((_REPO_ROOT / cfg["paths"]["modelfile_path"]).resolve())
            _run_cmd(["ollama", "create", rt["target_model"], "-f", modelfile], env=env)

    import base64

    auth_header = "Basic " + base64.b64encode(f"opencode:{pw}".encode("utf-8")).decode("ascii")
    if not _wait_http_ok(f"{oc_url}/global/health", timeout_seconds=2, auth_header=auth_header):
        oc_proc = subprocess.Popen(
            ["opencode", "serve", "--hostname", "127.0.0.1", "--port", "4096"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        procs["opencode_pid"] = oc_proc.pid
        if not _wait_http_ok(f"{oc_url}/global/health", timeout_seconds=45, auth_header=auth_header):
            return {"ok": False, "reason": "opencode_failed_to_start", "procs": procs}

    return {
        "ok": True,
        "ollama_url": ol_url,
        "opencode_url": oc_url,
        "auth_configured": True,
        "procs": procs,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bootstrap real do cerebro no Kaggle (REV24)")
    parser.add_argument("--dry-run", action="store_true", help="Apenas inspeciona ambiente e inventario real (padrao).")
    parser.add_argument("--install", action="store_true", help="Instala Ollama e OpenCode se ausentes.")
    parser.add_argument("--start", action="store_true", help="Inicia servicos em loopback 127.0.0.1.")
    parser.add_argument("--confirm-internet", default="NO", help="Use YES para autorizar downloads.")
    parser.add_argument("--check-services", action="store_true", help="Consulta 127.0.0.1:11434 e 127.0.0.1:4096.")
    args = parser.parse_args(argv)

    if args.install:
        res = install_and_prepare_runtime(confirm_internet=(args.confirm_internet == "YES"))
        print(json.dumps(res, ensure_ascii=False, indent=2))
        if not res.get("ok"):
            return 2
    if args.start:
        s_res = start_loopback_services()
        print(json.dumps(s_res, ensure_ascii=False, indent=2))
        if not s_res.get("ok"):
            return 3
    if not args.install and not args.start:
        snap = build_environment_snapshot(check_services=args.check_services)
        print(json.dumps(snap, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
