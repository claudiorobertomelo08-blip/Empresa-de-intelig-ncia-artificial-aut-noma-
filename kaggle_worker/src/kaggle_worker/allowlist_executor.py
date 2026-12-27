"""Executor restrito por allowlist — ZERO exec(), eval(), shell ou subprocess.

Converte exclusivamente ações estruturadas em operações explícitas contra um backend
de interface (ex.: adaptador Playwright/GUI real injetado em runtime ou fake em teste).
A política é carregada uma única vez na inicialização e não pode ser alterada por
conteúdo de páginas web nem por saídas do Agent S3.
"""

from __future__ import annotations

import ipaddress
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlparse


class ActionRejectedError(ValueError):
    """Lançado quando uma ação viola a allowlist ou os limites da tarefa."""


@dataclass(frozen=True)
class ActionCommand:
    """Representação tipada e validada de uma ação permitida."""

    action: str
    params: dict[str, Any]


@dataclass(frozen=True)
class ExecutionResult:
    """Resultado auditável da execução de uma ação."""

    accepted: bool
    action: str
    detail: str
    error: str | None = None


class ActionBackend(Protocol):
    """Contrato mínimo de execução real (Playwright/GUI) injetado no executor."""

    def click(self, x: int, y: int, button: str = "left", clicks: int = 1) -> None: ...
    def move_to(self, x: int, y: int) -> None: ...
    def drag_and_drop(self, x1: int, y1: int, x2: int, y2: int) -> None: ...
    def scroll(self, x: int, y: int, delta_x: int, delta_y: int) -> None: ...
    def type_text(self, text: str) -> None: ...
    def press_key(self, key: str) -> None: ...
    def hotkey(self, keys: list[str]) -> None: ...
    def wait(self, seconds: float) -> None: ...
    def navigate(self, url: str) -> None: ...
    def screenshot(self) -> str: ...


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _is_private_or_local_host(host: str) -> bool:
    lower = host.lower().strip(".")
    if lower in {"localhost", "127.0.0.1", "::1"} or lower.endswith(".local"):
        return True
    if lower.endswith(".internal") or lower == "metadata.google.internal":
        return True
    if _is_ip_literal(lower):
        ip = ipaddress.ip_address(lower)
        return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
    return False


class AllowlistExecutor:
    """Validador e executor determinístico com política imutável durante a tarefa."""

    def __init__(self, policy: dict[str, Any], allowed_domains_override: list[str] | None = None) -> None:
        if policy.get("immutable_during_task") is not True:
            raise ActionRejectedError("Política deve ser marcada immutable_during_task=true.")

        # Cópia profunda imutável em runtime: mutações externas não afetam o executor.
        self._policy = deepcopy(policy)
        self._allowed_actions = {str(a).lower() for a in self._policy.get("allowed_actions", [])}
        self._forbidden_patterns = [
            str(p).lower() for p in self._policy.get("forbidden_action_patterns", [])
        ]
        self._allowed_keys = {str(k).lower() for k in self._policy.get("allowed_keys", [])}
        self._allowed_hotkeys = {
            tuple(str(k).lower() for k in combo)
            for combo in self._policy.get("allowed_hotkeys", [])
        }
        self._forbidden_hotkeys = {
            tuple(str(k).lower() for k in combo)
            for combo in self._policy.get("forbidden_hotkeys", [])
        }
        self._limits = dict(self._policy.get("limits", {}))
        nav = dict(self._policy.get("navigation", {}))
        self._allowed_schemes = {str(s).lower() for s in nav.get("allowed_schemes", ["https"])}
        self._deny_ip_literals = bool(nav.get("deny_ip_literals", True))
        self._deny_private_hosts = bool(nav.get("deny_private_hosts", True))

        configured_domains = allowed_domains_override if allowed_domains_override is not None else nav.get("allowed_domains", [])
        self._allowed_domains = {str(d).lower().lstrip(".") for d in configured_domains if str(d).strip()}

    @property
    def allowed_actions(self) -> frozenset[str]:
        return frozenset(self._allowed_actions)

    def _reject_raw_code_injection(self, raw_payload: Any) -> None:
        text = str(raw_payload).lower()
        for pattern in self._forbidden_patterns:
            if pattern in text:
                raise ActionRejectedError(
                    f"Padrão proibido detectado na ação ('{pattern}'). Código arbitrário não é executado."
                )

    def _validate_coord(self, x: Any, y: Any) -> tuple[int, int]:
        if isinstance(x, bool) or isinstance(y, bool):
            raise ActionRejectedError("Coordenadas devem ser inteiros, não booleanos.")
        try:
            ix = int(x)
            iy = int(y)
        except (TypeError, ValueError) as exc:
            raise ActionRejectedError("Coordenadas inválidas.") from exc

        min_x = int(self._limits.get("min_x", 0))
        min_y = int(self._limits.get("min_y", 0))
        max_x = int(self._limits.get("max_x", 1919))
        max_y = int(self._limits.get("max_y", 1079))

        if not (min_x <= ix <= max_x and min_y <= iy <= max_y):
            raise ActionRejectedError(
                f"Coordenadas fora da resolução permitida ({min_x}..{max_x}, {min_y}..{max_y}): ({ix}, {iy})."
            )
        return ix, iy

    def _validate_url(self, url: str) -> str:
        cleaned = str(url or "").strip()
        if not cleaned:
            raise ActionRejectedError("URL vazia.")
        self._reject_raw_code_injection(cleaned)

        parsed = urlparse(cleaned)
        scheme = (parsed.scheme or "").lower()
        if scheme not in self._allowed_schemes:
            raise ActionRejectedError(f"Esquema de URL não permitido: {scheme!r}.")

        host = (parsed.hostname or "").lower()
        if not host:
            raise ActionRejectedError("Host de URL ausente.")
        if self._deny_ip_literals and _is_ip_literal(host):
            raise ActionRejectedError("Acesso direto a endereço IP é proibido.")
        if self._deny_private_hosts and _is_private_or_local_host(host):
            raise ActionRejectedError(f"Host privado/local proibido: {host!r}.")

        if not self._allowed_domains:
            raise ActionRejectedError(
                "Nenhum domínio permitido configurado na allowlist da tarefa (fail-closed)."
            )

        domain_ok = any(host == d or host.endswith(f".{d}") for d in self._allowed_domains)
        if not domain_ok:
            raise ActionRejectedError(f"Domínio fora da allowlist da tarefa: {host!r}.")
        return cleaned

    def validate(self, raw_command: dict[str, Any]) -> ActionCommand:
        """Valida um dicionário de ação e rejeita qualquer string de código ou ação não autorizada."""
        if not isinstance(raw_command, dict):
            raise ActionRejectedError("Comando deve ser um objeto estruturado (dict), nunca código bruto.")

        if "code" in raw_command or "script" in raw_command or "command" in raw_command:
            raise ActionRejectedError(
                "Campos 'code', 'script' ou 'command' são proibidos. Não executamos código arbitrário."
            )

        action = str(raw_command.get("action", "")).strip().lower()
        if not action or action not in self._allowed_actions:
            raise ActionRejectedError(f"Ação não permitida pela allowlist: {action!r}.")

        raw_params = raw_command.get("params", {})
        if not isinstance(raw_params, dict):
            raise ActionRejectedError("Campo 'params' deve ser um dict.")

        # Verifica padrões proibidos apenas nas chaves estruturais (e texto de navegação).
        self._reject_raw_code_injection(action)

        if action in {"click", "double_click", "right_click", "move_to"}:
            ix, iy = self._validate_coord(raw_params.get("x"), raw_params.get("y"))
            return ActionCommand(action=action, params={"x": ix, "y": iy})

        if action == "drag_and_drop":
            x1, y1 = self._validate_coord(raw_params.get("x1"), raw_params.get("y1"))
            x2, y2 = self._validate_coord(raw_params.get("x2"), raw_params.get("y2"))
            return ActionCommand(action=action, params={"x1": x1, "y1": y1, "x2": x2, "y2": y2})

        if action == "scroll":
            ix, iy = self._validate_coord(raw_params.get("x", 960), raw_params.get("y", 540))
            max_delta = int(self._limits.get("max_scroll_delta", 1200))
            dx = int(raw_params.get("delta_x", 0))
            dy = int(raw_params.get("delta_y", 0))
            if abs(dx) > max_delta or abs(dy) > max_delta:
                raise ActionRejectedError(f"Scroll excede limite ({max_delta}px).")
            return ActionCommand(action=action, params={"x": ix, "y": iy, "delta_x": dx, "delta_y": dy})

        if action == "type_text":
            text = str(raw_params.get("text", ""))
            max_len = int(self._limits.get("max_text_length", 500))
            if not text or len(text) > max_len:
                raise ActionRejectedError(f"Texto inválido ou acima de {max_len} caracteres.")
            if "\x00" in text:
                raise ActionRejectedError("Caractere nulo proibido em type_text.")
            return ActionCommand(action=action, params={"text": text})

        if action == "press_key":
            key = str(raw_params.get("key", "")).strip().lower()
            if key not in self._allowed_keys:
                raise ActionRejectedError(f"Tecla não permitida: {key!r}.")
            return ActionCommand(action=action, params={"key": key})

        if action == "hotkey":
            keys_raw = raw_params.get("keys")
            if not isinstance(keys_raw, list) or not keys_raw:
                raise ActionRejectedError("hotkey exige lista não vazia em 'keys'.")
            combo = tuple(str(k).strip().lower() for k in keys_raw)
            if combo in self._forbidden_hotkeys or combo not in self._allowed_hotkeys:
                raise ActionRejectedError(f"Combinação de teclas não permitida: {list(combo)!r}.")
            return ActionCommand(action=action, params={"keys": list(combo)})

        if action == "wait":
            max_wait = float(self._limits.get("max_wait_seconds", 15.0))
            try:
                seconds = float(raw_params.get("seconds", 1.0))
            except (TypeError, ValueError) as exc:
                raise ActionRejectedError("Duração de wait inválida.") from exc
            if seconds < 0 or seconds > max_wait:
                raise ActionRejectedError(f"wait deve estar entre 0 e {max_wait} segundos.")
            return ActionCommand(action=action, params={"seconds": seconds})

        if action == "navigate":
            url = self._validate_url(str(raw_params.get("url", "")))
            return ActionCommand(action=action, params={"url": url})

        if action == "screenshot":
            return ActionCommand(action="screenshot", params={})

        if action in {"done", "fail"}:
            reason = str(raw_params.get("reason", ""))[:500]
            return ActionCommand(action=action, params={"reason": reason})

        raise ActionRejectedError(f"Ação sem tratador explícito: {action!r}.")

    def execute(self, raw_command: dict[str, Any], backend: ActionBackend) -> ExecutionResult:
        """Valida e executa uma única ação permitida no backend injetado."""
        cmd = self.validate(raw_command)
        p = cmd.params

        if cmd.action == "click":
            backend.click(p["x"], p["y"], button="left", clicks=1)
        elif cmd.action == "double_click":
            backend.click(p["x"], p["y"], button="left", clicks=2)
        elif cmd.action == "right_click":
            backend.click(p["x"], p["y"], button="right", clicks=1)
        elif cmd.action == "move_to":
            backend.move_to(p["x"], p["y"])
        elif cmd.action == "drag_and_drop":
            backend.drag_and_drop(p["x1"], p["y1"], p["x2"], p["y2"])
        elif cmd.action == "scroll":
            backend.scroll(p["x"], p["y"], p["delta_x"], p["delta_y"])
        elif cmd.action == "type_text":
            backend.type_text(p["text"])
        elif cmd.action == "press_key":
            backend.press_key(p["key"])
        elif cmd.action == "hotkey":
            backend.hotkey(p["keys"])
        elif cmd.action == "wait":
            backend.wait(p["seconds"])
        elif cmd.action == "navigate":
            backend.navigate(p["url"])
        elif cmd.action == "screenshot":
            path = backend.screenshot()
            return ExecutionResult(True, cmd.action, f"screenshot:{path}")
        elif cmd.action in {"done", "fail"}:
            return ExecutionResult(True, cmd.action, p.get("reason", ""))

        return ExecutionResult(True, cmd.action, "ok")
