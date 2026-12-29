"""Preflight do ambiente Linux/Kaggle antes da inicialização do display e do navegador.

Política de versão Python aprovada:
- Python 3.11: versão preferencial.
- Python 3.12: alternativa aceita.
- Python 3.10: NÃO aceito.
- Python >= 3.13 (e < 3.11): NÃO aceito (gui-agents==0.3.2 exige Python < 3.13).
"""

from __future__ import annotations

import importlib.util
import os
import platform
import shutil
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class PythonVersionCheck:
    """Resultado determinístico da checagem de compatibilidade da versão Python."""

    version_str: str
    major: int
    minor: int
    accepted: bool
    preferred: bool
    reason: str


@dataclass(frozen=True)
class PreflightReport:
    """Relatório estruturado do ambiente (sem segredos ou tokens)."""

    os_system: str
    os_release: str
    machine: str
    python_version: str
    python_accepted: bool
    python_preferred: bool
    python_policy_note: str
    is_linux: bool
    is_kaggle_runtime: bool
    cpu_count: int
    ram_total_mb: int | None
    disk_free_mb: int
    display_env: str | None
    binaries: dict[str, bool]
    python_modules: dict[str, bool]
    nvidia_device_present: bool
    gpu_probe_note: str
    blocking_issues: list[str]
    warnings: list[str]

    @property
    def ready_for_runtime(self) -> bool:
        return len(self.blocking_issues) == 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_python_version(major: int, minor: int, micro: int = 0) -> PythonVersionCheck:
    """Valida versão Python conforme política: 3.11 preferencial, 3.12 aceito, 3.10 e >=3.13 rejeitados."""
    version_str = f"{major}.{minor}.{micro}"
    if (major, minor) == (3, 11):
        return PythonVersionCheck(
            version_str=version_str,
            major=major,
            minor=minor,
            accepted=True,
            preferred=True,
            reason="Python 3.11 é a versão preferencial.",
        )
    if (major, minor) == (3, 12):
        return PythonVersionCheck(
            version_str=version_str,
            major=major,
            minor=minor,
            accepted=True,
            preferred=False,
            reason="Python 3.12 é aceito como alternativa ao 3.11 (compatível com <3.13).",
        )
    if (major, minor) == (3, 10):
        return PythonVersionCheck(
            version_str=version_str,
            major=major,
            minor=minor,
            accepted=False,
            preferred=False,
            reason="Python 3.10 NÃO é aceito pela política do projeto (use 3.11 preferencial ou 3.12).",
        )
    if (major, minor) >= (3, 13):
        return PythonVersionCheck(
            version_str=version_str,
            major=major,
            minor=minor,
            accepted=False,
            preferred=False,
            reason=(
                f"Python {major}.{minor} NÃO é aceito: gui-agents==0.3.2 exige Python < 3.13 "
                "(use 3.11 preferencial ou 3.12)."
            ),
        )
    return PythonVersionCheck(
        version_str=version_str,
        major=major,
        minor=minor,
        accepted=False,
        preferred=False,
        reason=f"Python {major}.{minor} NÃO é aceito (use 3.11 preferencial ou 3.12).",
    )


def _read_ram_total_mb() -> int | None:
    meminfo = Path("/proc/meminfo")
    if not meminfo.exists():
        return None
    for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                return int(parts[1]) // 1024
    return None


def _check_module(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def run_preflight(target_dir: str | Path = "/kaggle/working") -> PreflightReport:
    """Inspeciona o ambiente sem instalar pacotes e sem chamadas externas."""
    check_path = Path(target_dir)
    if not check_path.exists():
        check_path = Path(".")

    usage = shutil.disk_usage(check_path)
    disk_free_mb = int(usage.free // (1024 * 1024))
    ram_total_mb = _read_ram_total_mb()

    pw_cache_root = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or str(Path.home() / ".cache" / "ms-playwright")
    )
    pw_chromium_cached = pw_cache_root.is_dir() and any(
        p.is_dir() and p.name.startswith("chromium") for p in pw_cache_root.iterdir()
    )

    binaries = {
        "Xvfb": shutil.which("Xvfb") is not None,
        "xdpyinfo": shutil.which("xdpyinfo") is not None,
        "scrot": shutil.which("scrot") is not None,
        "gnome-screenshot": shutil.which("gnome-screenshot") is not None,
        "xauth": shutil.which("xauth") is not None,
        "chromium": (
            shutil.which("chromium") is not None
            or shutil.which("chromium-browser") is not None
            or shutil.which("google-chrome") is not None
            or pw_chromium_cached
        ),
        "playwright_chromium_cache": pw_chromium_cached,
    }

    python_modules = {
        "pyvirtualdisplay": _check_module("pyvirtualdisplay"),
        "playwright": _check_module("playwright"),
        "pyautogui": _check_module("pyautogui"),
        "PIL": _check_module("PIL"),
        "gui_agents": _check_module("gui_agents"),
        "kaggle_secrets": _check_module("kaggle_secrets"),
    }

    nvidia_device_present = Path("/dev/nvidia0").exists() or Path(
        "/proc/driver/nvidia/version"
    ).exists()
    gpu_probe_note = (
        "Dispositivo NVIDIA detectado localmente; execução do UI-TARS-1.5-7B na GPU Kaggle "
        "permanece NÃO comprovada até validação dedicada."
        if nvidia_device_present
        else "Nenhum dispositivo NVIDIA detectado neste ambiente."
    )

    is_linux = platform.system().lower() == "linux"
    is_kaggle_runtime = Path("/kaggle").exists() or bool(os.environ.get("KAGGLE_KERNEL_RUN_TYPE"))

    py_check = evaluate_python_version(
        sys.version_info.major,
        sys.version_info.minor,
        sys.version_info.micro,
    )

    blocking_issues: list[str] = []
    warnings: list[str] = []

    if not is_linux:
        blocking_issues.append(f"Sistema operacional não é Linux: {platform.system()}.")
    if not py_check.accepted:
        blocking_issues.append(py_check.reason)
    elif not py_check.preferred:
        warnings.append(py_check.reason)

    if disk_free_mb < 2048:
        warnings.append(f"Espaço livre em disco abaixo de 2048 MB ({disk_free_mb} MB).")
    if ram_total_mb is not None and ram_total_mb < 4096:
        warnings.append(f"RAM total abaixo de 4096 MB ({ram_total_mb} MB).")

    for binary in ("Xvfb", "scrot", "gnome-screenshot", "xauth"):
        if not binaries[binary]:
            blocking_issues.append(f"Binário de sistema ausente: {binary}.")

    for mod in ("pyvirtualdisplay", "playwright", "gui_agents"):
        if not python_modules[mod]:
            blocking_issues.append(f"Módulo Python ausente: {mod}.")

    if not is_kaggle_runtime:
        warnings.append("Executando fora de um runtime Kaggle detectável.")
    if not python_modules["pyautogui"]:
        warnings.append("PyAutoGUI ausente; verificar se virá como transitiva de gui-agents==0.3.2.")

    return PreflightReport(
        os_system=platform.system(),
        os_release=platform.release(),
        machine=platform.machine(),
        python_version=platform.python_version(),
        python_accepted=py_check.accepted,
        python_preferred=py_check.preferred,
        python_policy_note=py_check.reason,
        is_linux=is_linux,
        is_kaggle_runtime=is_kaggle_runtime,
        cpu_count=os.cpu_count() or 1,
        ram_total_mb=ram_total_mb,
        disk_free_mb=disk_free_mb,
        display_env=os.environ.get("DISPLAY"),
        binaries=binaries,
        python_modules=python_modules,
        nvidia_device_present=nvidia_device_present,
        gpu_probe_note=gpu_probe_note,
        blocking_issues=blocking_issues,
        warnings=warnings,
    )
