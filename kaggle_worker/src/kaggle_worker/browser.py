"""Inicialização controlada do Chromium headed via Playwright no mesmo DISPLAY do Xvfb."""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class BrowserError(RuntimeError):
    """Erro ao inicializar ou operar o Chromium headed."""


_SAFE_FIELD_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_PLAYWRIGHT_KEY_MAP: dict[str, str] = {
    "enter": "Enter",
    "return": "Enter",
    "tab": "Tab",
    "escape": "Escape",
    "esc": "Escape",
    "backspace": "Backspace",
    "delete": "Delete",
    "space": "Space",
    "up": "ArrowUp",
    "down": "ArrowDown",
    "left": "ArrowLeft",
    "right": "ArrowRight",
    "home": "Home",
    "end": "End",
    "pageup": "PageUp",
    "pagedown": "PageDown",
}


@dataclass(frozen=True)
class BrowserRuntimeConfig:
    """Parâmetros não secretos do Chromium headed."""

    width: int = 1920
    height: int = 1080
    headless: bool = False
    profile_dir: Path = Path("/tmp/kaggle_worker_chromium_profile")
    disable_dev_shm_usage: bool = True
    sandbox_enabled: bool = True
    default_navigation_timeout_ms: int = 30000
    default_action_timeout_ms: int = 10000


class HeadedChromiumSession:
    """Gerencia ciclo de vida do Chromium headed garantindo isolamento entre tarefas."""

    def __init__(
        self,
        config: BrowserRuntimeConfig,
        expected_display: str,
        *,
        expected_xauthority: str | None = None,
    ) -> None:
        if config.headless is not False:
            raise BrowserError("Política exige Chromium em modo headed (headless=False).")
        if not expected_display:
            raise BrowserError("DISPLAY virtual esperado não foi informado.")
        self.config = config
        self.expected_display = expected_display
        self.expected_xauthority = expected_xauthority
        self._playwright: Any = None
        self._context: Any = None
        self.page: Any = None

    def start(self) -> Any:
        actual_display = os.environ.get("DISPLAY")
        if actual_display != self.expected_display:
            raise BrowserError(
                f"Chromium deve compartilhar o mesmo DISPLAY do Xvfb "
                f"(esperado={self.expected_display}, atual={actual_display!r})."
            )

        launch_env: dict[str, str] = {"DISPLAY": self.expected_display}
        actual_xauth = os.environ.get("XAUTHORITY")
        if self.expected_xauthority is not None:
            if actual_xauth != self.expected_xauthority:
                raise BrowserError(
                    f"Chromium deve compartilhar o mesmo XAUTHORITY do Xvfb "
                    f"(esperado={self.expected_xauthority!r}, atual={actual_xauth!r})."
                )
            launch_env["XAUTHORITY"] = self.expected_xauthority
        elif actual_xauth:
            launch_env["XAUTHORITY"] = actual_xauth

        try:
            from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]
        except ImportError as exc:
            raise BrowserError(
                "Playwright não instalado. Instale requirements.lock antes de iniciar o Chromium."
            ) from exc

        args = [
            f"--window-size={self.config.width},{self.config.height}",
            "--window-position=0,0",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
        ]
        if self.config.disable_dev_shm_usage:
            args.append("--disable-dev-shm-usage")
        if not self.config.sandbox_enabled:
            raise BrowserError("Sandbox do Chromium não deve ser desabilitado sem revisão explícita.")

        self._playwright = sync_playwright().start()
        try:
            browser = self._playwright.chromium.launch(
                headless=False,
                args=args,
                env=launch_env,
            )
            # Novo contexto efêmero por tarefa: sem persistência de cookies ou sessão.
            self._context = browser.new_context(
                viewport={"width": self.config.width, "height": self.config.height},
                accept_downloads=False,
                ignore_https_errors=False,
            )
            self._context.set_default_navigation_timeout(self.config.default_navigation_timeout_ms)
            self._context.set_default_timeout(self.config.default_action_timeout_ms)
            self.page = self._context.new_page()
            return self.page
        except Exception:
            self.close()
            raise

    def read_page_snapshot(self) -> dict[str, Any]:
        """Lê apenas dados públicos necessários à classificação de bloqueio (sem cookies/tokens)."""
        if self.page is None:
            raise BrowserError("Página do Chromium não inicializada.")
        url = str(self.page.url or "")
        title = str(self.page.title() or "")
        has_password_input = bool(self.page.locator('input[type="password"]').count() > 0)
        body_text = ""
        try:
            raw_text = self.page.locator("body").inner_text(timeout=3000)
            body_text = str(raw_text)[:4000]
        except Exception:
            body_text = ""
        return {
            "url": url,
            "title": title,
            "has_password_input": has_password_input,
            "visible_text_sample": body_text,
        }

    def capture_screenshot_png_bytes(self, *, max_bytes: int = 2_097_152) -> bytes:
        """Captura screenshot PNG em bytes diretamente do Playwright no mesmo DISPLAY do Xvfb."""
        if self.page is None:
            raise BrowserError("Página do Chromium não inicializada.")
        actual_display = os.environ.get("DISPLAY")
        if actual_display != self.expected_display:
            raise BrowserError(
                f"Captura bloqueada: DISPLAY divergente "
                f"(esperado={self.expected_display}, atual={actual_display!r})."
            )
        from .agent_s3_adapter import ScreenshotValidationError, validate_png_screenshot_bytes

        try:
            raw_bytes = self.page.screenshot(type="png")
            return validate_png_screenshot_bytes(raw_bytes, max_bytes=max_bytes)
        except ScreenshotValidationError as exc:
            raise BrowserError(str(exc)) from exc
        except Exception as exc:
            raise BrowserError(
                f"Falha ao capturar screenshot PNG do Chromium: {type(exc).__name__}: {exc}"
            ) from exc

    def close(self) -> None:
        if self._context is not None:
            ctx = self._context
            browser = getattr(ctx, "browser", None)
            try:
                try:
                    ctx.close()
                except Exception:
                    pass
                if browser is not None:
                    try:
                        browser.close()
                    except Exception:
                        pass
            finally:
                self._context = None
                self.page = None
        if self._playwright is not None:
            pw = self._playwright
            try:
                pw.stop()
            except Exception:
                pass
            finally:
                self._playwright = None

    def __enter__(self) -> HeadedChromiumSession:
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


class PlaywrightActionBackend:
    """Implementa `ActionBackend` operando sobre a MESMA `HeadedChromiumSession` e DISPLAY.

    Nunca cria uma segunda sessão de navegador independente e nunca executa código arbitrário.
    """

    def __init__(
        self,
        session: HeadedChromiumSession,
        *,
        max_screenshot_bytes: int = 2_097_152,
    ) -> None:
        if not isinstance(session, HeadedChromiumSession):
            raise BrowserError("PlaywrightActionBackend exige uma instância HeadedChromiumSession.")
        if max_screenshot_bytes <= 0:
            raise BrowserError("max_screenshot_bytes deve ser > 0.")
        self.session = session
        self.max_screenshot_bytes = int(max_screenshot_bytes)
        self.screenshot_counter = 0

    def _require_active_page(self) -> Any:
        if self.session.page is None:
            raise BrowserError("Página do Chromium não inicializada para executar ação.")
        actual_display = os.environ.get("DISPLAY")
        if actual_display != self.session.expected_display:
            raise BrowserError(
                f"Ação bloqueada: DISPLAY divergente "
                f"(esperado={self.session.expected_display}, atual={actual_display!r})."
            )
        return self.session.page

    def click(self, x: int, y: int, clicks: int = 1) -> None:
        if isinstance(clicks, bool) or clicks not in (1, 2):
            raise BrowserError(f"Quantidade de cliques não autorizada no backend: {clicks!r}.")
        page = self._require_active_page()
        page.mouse.click(int(x), int(y), click_count=int(clicks))

    def scroll(self, x: int, y: int, delta_x: int, delta_y: int) -> None:
        page = self._require_active_page()
        page.mouse.move(int(x), int(y))
        page.mouse.wheel(int(delta_x), int(delta_y))

    def type_text(self, text: str, field_id: str) -> None:
        cleaned_id = str(field_id or "").strip()
        if not _SAFE_FIELD_ID_RE.fullmatch(cleaned_id):
            raise BrowserError(f"field_id inválido para seletor Playwright: {cleaned_id!r}.")
        page = self._require_active_page()
        locator = page.locator(f'[data-field-id="{cleaned_id}"], [id="{cleaned_id}"]')
        count = int(locator.count())
        if count != 1:
            raise BrowserError(
                f"Campo autorizado '{cleaned_id}' não encontrado de forma única (matches={count})."
            )
        input_type = str(locator.get_attribute("type") or "").strip().lower()
        if input_type == "password":
            raise BrowserError("Digitação bloqueada em input[type=password].")
        locator.fill(str(text))

    def press_key(self, key: str) -> None:
        normalized = str(key or "").strip().lower()
        mapped = _PLAYWRIGHT_KEY_MAP.get(normalized)
        if mapped is None:
            raise BrowserError(f"Tecla não mapeada/permitida no backend Playwright: {key!r}.")
        page = self._require_active_page()
        page.keyboard.press(mapped)

    def wait(self, seconds: float) -> None:
        duration = max(0.0, float(seconds))
        time.sleep(duration)

    def screenshot(self) -> str:
        # Confirma captura PNG válida na mesma sessão gráfica/navegador.
        self.session.capture_screenshot_png_bytes(max_bytes=self.max_screenshot_bytes)
        self.screenshot_counter += 1
        return f"playwright_session_step_{self.screenshot_counter}.png"
