"""Inicialização controlada do Chromium headed via Playwright no mesmo DISPLAY do Xvfb."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class BrowserError(RuntimeError):
    """Erro ao inicializar ou operar o Chromium headed."""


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

    def __init__(self, config: BrowserRuntimeConfig, expected_display: str) -> None:
        if config.headless is not False:
            raise BrowserError("Política exige Chromium em modo headed (headless=False).")
        if not expected_display:
            raise BrowserError("DISPLAY virtual esperado não foi informado.")
        self.config = config
        self.expected_display = expected_display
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
        browser = self._playwright.chromium.launch(
            headless=False,
            args=args,
            env={"DISPLAY": self.expected_display},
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
            try:
                browser = self._context.browser
                self._context.close()
                if browser is not None:
                    browser.close()
            finally:
                self._context = None
                self.page = None
        if self._playwright is not None:
            try:
                self._playwright.stop()
            finally:
                self._playwright = None

    def __enter__(self) -> HeadedChromiumSession:
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()
