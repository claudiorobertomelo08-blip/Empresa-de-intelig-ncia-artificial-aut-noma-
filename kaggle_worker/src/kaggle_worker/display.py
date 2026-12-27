"""Gerenciamento do display virtual Xvfb via PyVirtualDisplay e verificação de captura."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any


class DisplayError(RuntimeError):
    """Erro ao inicializar ou validar o display virtual Xvfb."""


@dataclass
class DisplayStatus:
    """Resumo verificável do display virtual ativo."""

    display_env: str
    width: int
    height: int
    color_depth: int
    capture_ok: bool
    captured_size: tuple[int, int] | None


class VirtualDisplaySession:
    """Context manager que inicia/encerra Xvfb com resolução controlada (padrão 1920x1080)."""

    def __init__(self, width: int = 1920, height: int = 1080, color_depth: int = 24) -> None:
        self.width = int(width)
        self.height = int(height)
        self.color_depth = int(color_depth)
        self._display: Any = None
        self._previous_display_env: str | None = None
        self.display_env: str | None = None

    def start(self) -> str:
        try:
            from pyvirtualdisplay import Display  # type: ignore[import-not-found]
        except ImportError as exc:
            raise DisplayError(
                "PyVirtualDisplay não instalado. Instale requirements.lock antes de iniciar Xvfb."
            ) from exc

        self._previous_display_env = os.environ.get("DISPLAY")
        self._display = Display(
            visible=0,
            size=(self.width, self.height),
            color_depth=self.color_depth,
            backend="xvfb",
        )
        self._display.start()

        new_display = f":{self._display.display}"
        os.environ["DISPLAY"] = new_display
        self.display_env = new_display
        return new_display

    def stop(self) -> None:
        if self._display is not None:
            try:
                self._display.stop()
            finally:
                self._display = None
        if self._previous_display_env is None:
            os.environ.pop("DISPLAY", None)
        else:
            os.environ["DISPLAY"] = self._previous_display_env
        self.display_env = None

    def __enter__(self) -> VirtualDisplaySession:
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()

    def verify_pyautogui_capture(self) -> DisplayStatus:
        """Valida que o PyAutoGUI enxerga o mesmo display e captura a resolução esperada."""
        if not self.display_env:
            raise DisplayError("Display virtual ainda não foi iniciado.")
        if os.environ.get("DISPLAY") != self.display_env:
            raise DisplayError(
                f"Inconsistência de DISPLAY: esperado {self.display_env}, "
                f"atual {os.environ.get('DISPLAY')!r}."
            )

        try:
            import pyautogui  # type: ignore[import-not-found]
        except ImportError as exc:
            raise DisplayError("PyAutoGUI não disponível para verificação de captura.") from exc

        screen_w, screen_h = pyautogui.size()
        if (int(screen_w), int(screen_h)) != (self.width, self.height):
            raise DisplayError(
                f"Resolução reportada pelo PyAutoGUI ({screen_w}x{screen_h}) "
                f"difere de {self.width}x{self.height}."
            )

        img = pyautogui.screenshot()
        captured_size = (int(img.width), int(img.height))
        if captured_size != (self.width, self.height):
            raise DisplayError(
                f"Captura PyAutoGUI retornou {captured_size}, esperado {(self.width, self.height)}."
            )

        return DisplayStatus(
            display_env=self.display_env,
            width=self.width,
            height=self.height,
            color_depth=self.color_depth,
            capture_ok=True,
            captured_size=captured_size,
        )
