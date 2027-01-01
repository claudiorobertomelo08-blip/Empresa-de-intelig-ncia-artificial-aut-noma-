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
    OllamaClient,
    classify_hardware_profile,
    inspect_system_prerequisites,
    redact_text,
    validate_service_url,
)
from kaggle_brain.opencode_v2_client import OpenCodeV2Client  # noqa: E402

CONFIG_PATH = Path(__file__).resolve().parent / "kaggle_brain_config.json"


def load_kaggle_brain_config(path: str | Path | None = None) -> dict[str, Any]:
    target = Path(path) if path else CONFIG_PATH
    return json.loads(target.read_text(encoding="utf-8"))


def detect_gpu_info() -> dict[str, Any]:
    """Detecta GPU NVIDIA e VRAM total sem falhar se ausente (CPU-only)."""
    smi = shutil.which("nvidia-smi")
    if not smi:
        return {"gpu_present": False, "devices": [], "total_vram_mb": 0, "detail": "nvidia-smi ausente (CPU-only)."}
    try:
        proc = subprocess.run(
            [smi, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode != 0:
            return {"gpu_present": False, "devices": [], "total_vram_mb": 0, "detail": redact_text(proc.stderr.strip())[:200]}
        devices: list[str] = []
        total_vram_mb = 0
        for line in proc.stdout.splitlines():
            clean = line.strip()
            if not clean:
                continue
            devices.append(clean)
            parts = [p.strip() for p in clean.split(",")]
            if len(parts) >= 2:
                try:
                    total_vram_mb += int(float(parts[1]))
                except ValueError:
                    pass
        return {
            "gpu_present": bool(devices),
            "devices": devices,
            "total_vram_mb": total_vram_mb,
            "detail": f"{len(devices)} GPU(s) detectada(s), VRAM total={total_vram_mb} MB.",
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return {"gpu_present": False, "devices": [], "total_vram_mb": 0, "detail": redact_text(str(exc))[:200]}


def _ensure_extra_bin_paths() -> None:
    """Inclui diretorios comuns de instalacao de opencode/ollama no PATH da sessao."""
    current = os.environ.get("PATH", "")
    parts = [p for p in current.split(os.pathsep) if p]
    for extra in (
        str(Path.home() / ".opencode" / "bin"),
        str(Path.home() / ".local" / "bin"),
        "/usr/local/bin",
    ):
        if Path(extra).is_dir() and extra not in parts:
            parts.insert(0, extra)
    os.environ["PATH"] = os.pathsep.join(parts)


def select_runtime_profile(snapshot: dict[str, Any], config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Escolhe perfil real seguro (32K ou fallback 8K) conforme RAM e VRAM medidas."""
    cfg = config or load_kaggle_brain_config()
    rt = cfg["runtime"]
    ram_mb = snapshot.get("ram_total_mb")
    gpu_info = snapshot.get("gpu") if isinstance(snapshot.get("gpu"), dict) else {}
    vram_mb = int(gpu_info.get("total_vram_mb") or 0)
    safe_32k = snapshot.get("hardware_profile", {}).get("safe_for_32k") is True
    target_model = str(rt["target_model"])
    base_model = str(rt["base_model"])

    if not safe_32k:
        return {
            "profile_name": "blocked_low_hardware",
            "model_name": target_model,
            "num_ctx": int(rt["fallback_num_ctx"]),
            "kv_cache_type": str(rt.get("kv_cache_type") or "q8_0"),
            "fallback_model_allowed": False,
            "reason": f"RAM ({ram_mb} MB) abaixo do gate de seguranca (8192 MB).",
        }
    if vram_mb >= 12_000 or (isinstance(ram_mb, int) and ram_mb >= int(rt.get("optimal_ram_mb_for_32k", 16384))):
        return {
            "profile_name": "kaggle_32k_primary",
            "model_name": target_model,
            "num_ctx": int(rt["declared_num_ctx"]),
            "kv_cache_type": str(rt.get("kv_cache_type") or "q8_0"),
            "fallback_model_name": base_model,
            "fallback_num_ctx": int(rt["fallback_num_ctx"]),
            "fallback_model_allowed": True,
            "reason": f"Hardware comporta tentativa 32K (RAM={ram_mb} MB, GPU VRAM={vram_mb} MB) com KV cache q8_0.",
        }
    return {
        "profile_name": "kaggle_8k_safe_fallback",
        "model_name": base_model,
        "num_ctx": int(rt["fallback_num_ctx"]),
        "kv_cache_type": str(rt.get("kv_cache_type") or "q8_0"),
        "fallback_model_name": base_model,
        "fallback_num_ctx": int(rt["fallback_num_ctx"]),
        "fallback_model_allowed": True,
        "reason": f"RAM intermediaria ({ram_mb} MB, GPU VRAM={vram_mb} MB): prioriza contexto seguro 8K para estabilidade.",
    }


def write_effective_runtime_configs(
    *,
    state_root: str | Path,
    model_name: str,
    num_ctx: int,
    config: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Gera config efetiva isolada em state_root sem alterar opencode.json nem Modelfile oficial."""
    cfg = config or load_kaggle_brain_config()
    base_oc_path = _REPO_ROOT / cfg["paths"]["opencode_config_path"]
    oc_data = json.loads(base_oc_path.read_text(encoding="utf-8"))
    oc_data["model"] = f"ollama/{model_name}"
    try:
        models_map = oc_data.get("provider", {}).get("ollama", {}).get("models", {})
        if isinstance(models_map, dict) and isinstance(models_map.get(model_name), dict):
            models_map[model_name].setdefault("limit", {})["context"] = int(num_ctx)
    except (AttributeError, TypeError):
        pass

    out_dir = Path(state_root).resolve() / "runtime_configs"
    out_dir.mkdir(parents=True, exist_ok=True)
    eff_oc = out_dir / "opencode.kaggle.effective.json"
    eff_oc.write_text(json.dumps(oc_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    eff_modelfile = out_dir / f"Modelfile.{model_name.replace(':', '-')}"
    if model_name == cfg["runtime"]["target_model"] and int(num_ctx) == int(cfg["runtime"]["declared_num_ctx"]):
        src_mf = _REPO_ROOT / cfg["paths"]["modelfile_path"]
        eff_modelfile.write_text(src_mf.read_text(encoding="utf-8"), encoding="utf-8")
    else:
        eff_modelfile.write_text(
            f"FROM {cfg['runtime']['base_model']}\n"
            f"PARAMETER num_ctx {int(num_ctx)}\n"
            "PARAMETER num_predict 2048\n",
            encoding="utf-8",
        )
    return {
        "opencode_config_path": str(eff_oc),
        "modelfile_path": str(eff_modelfile),
    }


def _read_log_tail(log_path: Path, *, max_chars: int = 600) -> str:
    if not log_path.is_file():
        return ""
    try:
        raw = log_path.read_text(encoding="utf-8", errors="replace")
        return redact_text(raw[-max_chars:].strip())
    except OSError:
        return ""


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
    _ensure_extra_bin_paths()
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
            oc_client = OpenCodeV2Client(base_url=validate_service_url(opencode_url, service_name="OpenCode(v2)", allow_non_loopback=False))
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
    _ensure_extra_bin_paths()
    if not shutil.which("ollama"):
        if not shutil.which("zstd"):
            apt_bin = shutil.which("apt-get")
            is_root = hasattr(os, "geteuid") and os.geteuid() == 0
            if apt_bin and is_root:
                _run_cmd([apt_bin, "update", "-qq"])
                _run_cmd([apt_bin, "install", "-y", "-qq", "zstd"])
                actions.append("installed_zstd_prerequisite")
            else:
                return {
                    "ok": False,
                    "reason": "zstd_missing_for_ollama",
                    "detail": "Instalador oficial do Ollama exige zstd para descompactar pacotes .tar.zst.",
                    "actions": actions,
                    "snapshot": snapshot,
                }
        _run_cmd(["bash", "-c", "curl -fsSL https://ollama.com/install.sh | sh"])
        _ensure_extra_bin_paths()
        actions.append("installed_ollama")
    else:
        actions.append("skipped_ollama_already_installed")

    if not shutil.which("opencode"):
        _run_cmd(["bash", "-c", "curl -fsSL https://opencode.ai/v2/install | bash -s -- --no-modify-path"])
        _ensure_extra_bin_paths()
        actions.append("installed_opencode")
    else:
        actions.append("skipped_opencode_already_installed")

    ol_ver = _binary_version("ollama")
    oc_ver = _binary_version("opencode")
    verified_ok = bool(ol_ver["installed"] and oc_ver["installed"])
    return {
        "ok": verified_ok,
        "reason": None if verified_ok else "post_install_binary_missing",
        "actions": actions,
        "ollama": ol_ver,
        "opencode": oc_ver,
        "base_model": rt["base_model"],
        "target_model": rt["target_model"],
    }


def start_loopback_services(
    *,
    config: dict[str, Any] | None = None,
    ensure_models: bool = True,
    opencode_password: str | None = None,
    state_root: str | Path | None = None,
    model_override: str | None = None,
    num_ctx_override: int | None = None,
) -> dict[str, Any]:
    """Inicia Ollama e OpenCode em loopback 127.0.0.1 com logs sanitizados e senha em memoria."""
    cfg = config or load_kaggle_brain_config()
    rt = cfg["runtime"]
    ol_url = validate_service_url(rt["ollama_base_url"], service_name="Ollama", allow_non_loopback=False)
    oc_url = validate_service_url(rt["opencode_server_url"], service_name="OpenCode", allow_non_loopback=False)

    _ensure_extra_bin_paths()
    if not shutil.which("ollama") or not shutil.which("opencode"):
        return {"ok": False, "reason": "binaries_missing"}

    active_model = str(model_override or rt["target_model"])
    active_ctx = int(num_ctx_override or rt["declared_num_ctx"])
    env = dict(os.environ)
    env["OLLAMA_HOST"] = "127.0.0.1:11434"
    env["OLLAMA_MODEL"] = active_model
    env["OLLAMA_KV_CACHE_TYPE"] = str(rt.get("kv_cache_type") or "q8_0")
    env["OLLAMA_NUM_PARALLEL"] = "1"
    env["OLLAMA_MAX_LOADED_MODELS"] = "1"
    env["OLLAMA_KEEP_ALIVE"] = "15m"
    os.environ["OLLAMA_MODEL"] = active_model

    log_dir: Path | None = None
    eff_oc_cfg = str((_REPO_ROOT / cfg["paths"]["opencode_config_path"]).resolve())
    eff_modelfile = str((_REPO_ROOT / cfg["paths"]["modelfile_path"]).resolve())
    if state_root is not None:
        st_path = Path(state_root).resolve()
        log_dir = st_path / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        generated = write_effective_runtime_configs(
            state_root=st_path,
            model_name=active_model,
            num_ctx=active_ctx,
            config=cfg,
        )
        eff_oc_cfg = generated["opencode_config_path"]
        eff_modelfile = generated["modelfile_path"]
    env["OPENCODE_CONFIG"] = eff_oc_cfg

    pw = (opencode_password or env.get("OPENCODE_SERVER_PASSWORD") or secrets.token_urlsafe(24)).strip()
    env["OPENCODE_SERVER_PASSWORD"] = pw
    os.environ["OPENCODE_SERVER_PASSWORD"] = pw

    procs: dict[str, int] = {}
    ol_log = (log_dir / "ollama.log") if log_dir else None
    oc_log = (log_dir / "opencode.log") if log_dir else None

    if not _wait_http_ok(f"{ol_url}/api/tags", timeout_seconds=2):
        ol_fh = ol_log.open("a", encoding="utf-8") if ol_log else subprocess.DEVNULL
        try:
            ol_proc = subprocess.Popen(
                ["ollama", "serve"],
                env=env,
                stdout=ol_fh,
                stderr=ol_fh,
                start_new_session=True,
            )
            procs["ollama_pid"] = ol_proc.pid
        finally:
            if ol_log and hasattr(ol_fh, "close"):
                ol_fh.close()
        if not _wait_http_ok(f"{ol_url}/api/tags", timeout_seconds=60):
            return {
                "ok": False,
                "reason": "ollama_failed_to_start",
                "procs": procs,
                "log_tail": _read_log_tail(ol_log) if ol_log else "",
            }

    if ensure_models:
        ol_client = OllamaClient(base_url=ol_url, target_model=active_model)
        avail = ol_client.check_availability()
        if not avail.get("fallback_model_available") and not avail.get("model_available"):
            _run_cmd(["ollama", "pull", rt["base_model"]], env=env)
        if active_model != rt["base_model"] and not avail.get("model_available"):
            _run_cmd(["ollama", "create", active_model, "-f", eff_modelfile], env=env)

    # Usa diretorio isolado (sem opencode.json da raiz) para impedir override de edit/webfetch para 'ask'!
    if state_root is not None:
        oc_workdir = Path(state_root).resolve() / "opencode_workdir"
    else:
        import tempfile

        oc_workdir = Path(tempfile.gettempdir()) / "eda_opencode_isolated_workdir"
    oc_workdir.mkdir(parents=True, exist_ok=True)

    oc_v2 = OpenCodeV2Client(base_url=oc_url, password=pw, expected_model=active_model)
    if not oc_v2.check_health(timeout_seconds=2.0).get("healthy"):
        oc_fh = oc_log.open("a", encoding="utf-8") if oc_log else subprocess.DEVNULL
        try:
            oc_proc = subprocess.Popen(
                ["opencode", "serve", "--hostname", "127.0.0.1", "--port", "4096"],
                cwd=str(oc_workdir),
                env=env,
                stdout=oc_fh,
                stderr=oc_fh,
                start_new_session=True,
            )
            procs["opencode_pid"] = oc_proc.pid
        finally:
            if oc_log and hasattr(oc_fh, "close"):
                oc_fh.close()
        deadline = time.monotonic() + 60.0
        healthy_now = False
        while time.monotonic() < deadline:
            if oc_v2.check_health(timeout_seconds=2.0).get("healthy"):
                healthy_now = True
                break
            time.sleep(1.0)
        if not healthy_now:
            return {
                "ok": False,
                "reason": "opencode_failed_to_start",
                "procs": procs,
                "log_tail": _read_log_tail(oc_log) if oc_log else "",
            }

    config_audit = None
    try:
        config_audit = oc_v2.get_config_audit()
    except Exception:
        config_audit = None

    if state_root is not None:
        meta_file = Path(state_root).resolve() / "session_state" / "services.json"
        meta_file.parent.mkdir(parents=True, exist_ok=True)
        meta_file.write_text(
            json.dumps(
                {
                    "ollama_url": ol_url,
                    "opencode_url": oc_url,
                    "opencode_workdir": str(oc_workdir),
                    "active_model": active_model,
                    "active_num_ctx": active_ctx,
                    "kv_cache_type": env["OLLAMA_KV_CACHE_TYPE"],
                    "opencode_config_path": eff_oc_cfg,
                    "config_audit": config_audit,
                    "procs": procs,
                    "password_stored_on_disk": False,
                    "updated_at_unix": round(time.time(), 3),
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    return {
        "ok": True,
        "ollama_url": ol_url,
        "opencode_url": oc_url,
        "opencode_workdir": str(oc_workdir),
        "active_model": active_model,
        "active_num_ctx": active_ctx,
        "opencode_config_path": eff_oc_cfg,
        "config_audit": config_audit,
        "auth_configured": True,
        "password_stored_on_disk": False,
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
