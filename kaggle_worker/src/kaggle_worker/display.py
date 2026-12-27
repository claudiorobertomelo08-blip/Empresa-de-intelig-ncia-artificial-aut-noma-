"""Gerenciamento do display virtual Xvfb via PyVirtualDisplay e verificação de captura."""

from __future__ import annotations

import os
import shutil
import stat
import tempfile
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
    xauthority_path: str | None = None


def _is_temp_pyvirtualdisplay_xauth(path: str | None, previous_xauth: str | None) -> bool:
    """Retorna True apenas para arquivos temporários criados pelo PyVirtualDisplay."""
    if not path or path == previous_xauth:
        return False
    name = os.path.basename(path)
    parent = os.path.realpath(os.path.dirname(path))
    tmp_root = os.path.realpath(tempfile.gettempdir())
    return parent == tmp_root and name.startswith("PyVirtualDisplay.") and name.endswith(".Xauthority")


class VirtualDisplaySession:
    """Context manager que inicia/encerra Xvfb com resolução e autenticação X11 controladas."""

    def __init__(
        self,
        width: int = 1920,
        height: int = 1080,
        color_depth: int = 24,
        *,
        use_xauth: bool = True,
    ) -> None:
        self.width = int(width)
        self.height = int(height)
        self.color_depth = int(color_depth)
        self.use_xauth = bool(use_xauth)
        self._display: Any = None
        self._previous_display_env: str | None = None
        self._previous_xauthority_env: str | None = None
        self._previous_authfile_env: str | None = None
        self._has_env_snapshot = False
        self.display_env: str | None = None
        self.xauthority_path: str | None = None

    @property
    def is_alive(self) -> bool:
        """Indica se o processo Xvfb gerenciado ainda está ativo."""
        if self._display is None:
            return False
        checker = getattr(self._display, "is_alive", None)
        return bool(checker()) if callable(checker) else False

    def _snapshot_env(self) -> None:
        self._previous_display_env = os.environ.get("DISPLAY")
        self._previous_xauthority_env = os.environ.get("XAUTHORITY")
        self._previous_authfile_env = os.environ.get("AUTHFILE")
        self._has_env_snapshot = True

    def _restore_env(self) -> None:
        if not self._has_env_snapshot:
            return
        for key, prev in (
            ("DISPLAY", self._previous_display_env),
            ("XAUTHORITY", self._previous_xauthority_env),
            ("AUTHFILE", self._previous_authfile_env),
        ):
            if prev is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = prev
        self._has_env_snapshot = False

    def _cleanup_temp_xauth(self, candidate_path: str | None) -> None:
        if _is_temp_pyvirtualdisplay_xauth(candidate_path, self._previous_xauthority_env):
            assert candidate_path is not None
            try:
                os.unlink(candidate_path)
            except FileNotFoundError:
                pass

    def _validate_xauthority(self) -> str:
        xauth_path = os.environ.get("XAUTHORITY")
        if not xauth_path:
            raise DisplayError(
                "Autenticação X11 falhou: PyVirtualDisplay não definiu XAUTHORITY."
            )
        self.xauthority_path = xauth_path
        try:
            st = os.stat(xauth_path)
        except OSError as exc:
            raise DisplayError(
                f"Autenticação X11 falhou: arquivo XAUTHORITY inacessível ({exc})."
            ) from exc
        if not stat.S_ISREG(st.st_mode):
            raise DisplayError("Autenticação X11 falhou: XAUTHORITY não é um arquivo regular.")
        os.chmod(xauth_path, 0o600)
        if os.path.getsize(xauth_path) <= 0:
            raise DisplayError(
                "Autenticação X11 falhou: arquivo XAUTHORITY está vazio "
                "(verifique se o utilitário 'xauth' gravou o cookie corretamente)."
            )
        os.environ["XAUTHORITY"] = xauth_path
        os.environ["AUTHFILE"] = xauth_path
        return xauth_path

    def start(self) -> str:
        if self.use_xauth and shutil.which("xauth") is None:
            raise DisplayError(
                "Utilitário 'xauth' não encontrado. Instale o pacote de sistema 'xauth' "
                "antes de iniciar o Xvfb com autenticação X11."
            )

        try:
            from pyvirtualdisplay import Display  # type: ignore[import-not-found]
        except ImportError as exc:
            raise DisplayError(
                "PyVirtualDisplay não instalado. Instale requirements.lock antes de iniciar Xvfb."
            ) from exc

        self._snapshot_env()
        self.display_env = None
        self.xauthority_path = None

        try:
            self._display = Display(
                visible=0,
                size=(self.width, self.height),
                color_depth=self.color_depth,
                backend="xvfb",
                use_xauth=self.use_xauth,
            )
            self._display.start()

            if self.use_xauth:
                self._validate_xauthority()

            new_display = f":{self._display.display}"
            os.environ["DISPLAY"] = new_display
            self.display_env = new_display
            return new_display
        except Exception as exc:
            self._stop_internal(suppress_errors=True)
            if isinstance(exc, DisplayError):
                raise
            raise DisplayError(
                f"Falha ao iniciar display virtual Xvfb: {type(exc).__name__}: {exc}"
            ) from exc

    def _stop_internal(self, *, suppress_errors: bool) -> None:
        observed_xauth = self.xauthority_path or os.environ.get("XAUTHORITY")
        stop_error: Exception | None = None
        try:
            if self._display is not None:
                try:
                    self._display.stop()
                except Exception as exc:
                    if not suppress_errors and not isinstance(exc, (FileNotFoundError, TypeError)):
                        stop_error = exc
        finally:
            self._display = None
            self._cleanup_temp_xauth(observed_xauth)
            self._restore_env()
            self.display_env = None
            self.xauthority_path = None
        if stop_error is not None:
            raise stop_error

    def stop(self) -> None:
        self._stop_internal(suppress_errors=False)

    def __enter__(self) -> VirtualDisplaySession:
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()

    def verify_pyautogui_capture(self) -> DisplayStatus:
        """Valida que o PyAutoGUI enxerga o mesmo display/XAUTHORITY e captura a resolução esperada."""
        if not self.display_env:
            raise DisplayError("Display virtual ainda não foi iniciado.")
        if os.environ.get("DISPLAY") != self.display_env:
            raise DisplayError(
                f"Inconsistência de DISPLAY: esperado {self.display_env}, "
                f"atual {os.environ.get('DISPLAY')!r}."
            )
        if self.use_xauth:
            actual_xauth = os.environ.get("XAUTHORITY")
            if not self.xauthority_path or actual_xauth != self.xauthority_path:
                raise DisplayError(
                    f"Inconsistência de XAUTHORITY: esperado {self.xauthority_path!r}, "
                    f"atual {actual_xauth!r}."
                )
            if not os.path.isfile(self.xauthority_path) or os.path.getsize(self.xauthority_path) <= 0:
                raise DisplayError(
                    "Arquivo XAUTHORITY ausente ou vazio antes da captura PyAutoGUI."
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
        try:
            captured_size = (int(img.width), int(img.height))
        finally:
            close_fn = getattr(img, "close", None)
            if callable(close_fn):
                close_fn()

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
            xauthority_path=self.xauthority_path,
        )
