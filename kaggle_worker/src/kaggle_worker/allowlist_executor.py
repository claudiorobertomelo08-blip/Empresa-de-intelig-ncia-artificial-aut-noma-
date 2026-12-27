"""Executor restrito por allowlist — estritamente as 7 ações autorizadas do protótipo.

Ações permitidas (SOMENTE estas 7):
1. screenshot   — captura de tela
2. click        — clique simples
3. double_click — duplo clique (somente quando explicitamente autorizado na tarefa)
4. scroll       — rolagem limitada
5. press_key    — pressionamento de tecla permitida
6. type_text    — digitação em campo explicitamente autorizado
7. wait         — espera limitada

Ações removidas e proibidas:
- right_click, move_to, drag_and_drop, hotkey, navigate

Garantias:
- ZERO exec(), eval(), shell ou subprocess para executar respostas do modelo.
- Política copiada profundamente na inicialização (imutável durante a tarefa).
- Efeitos externos incertos após início do despacho geram `UncertainActionEffectError`
  para classificação como `needs_reconciliation` (sem promessa de execução exatamente uma vez).
"""

from __future__ import annotations

import ipaddress
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlparse

from .config import ALLOWED_PROTOTYPE_ACTIONS

MUTATING_ACTIONS: frozenset[str] = frozenset(
    {"click", "double_click", "scroll", "press_key", "type_text"}
)

REMOVED_ACTIONS: frozenset[str] = frozenset(
    {"right_click", "move_to", "drag_and_drop", "hotkey", "navigate"}
)


class ActionRejectedError(ValueError):
    """Lançado quando uma ação viola a allowlist ou os limites da tarefa."""


class UncertainActionEffectError(RuntimeError):
    """Lançado quando uma ação mutável falha ou expira após o despacho (needs_reconciliation)."""


@dataclass(frozen=True)
class ActionCommand:
    """Representação tipada e validada de uma das 7 ações permitidas."""

    action: str
    params: dict[str, Any]
    mutating: bool


@dataclass(frozen=True)
class ExecutionResult:
    """Resultado auditável da execução de uma ação."""

    accepted: bool
    action: str
    detail: str
    mutating: bool
    error: str | None = None
    needs_reconciliation: bool = False


class ActionBackend(Protocol):
    """Contrato mínimo de execução real (Playwright/GUI) injetado no executor."""

    def click(self, x: int, y: int, clicks: int = 1) -> None: ...
    def scroll(self, x: int, y: int, delta_x: int, delta_y: int) -> None: ...
    def type_text(self, text: str, field_id: str) -> None: ...
    def press_key(self, key: str) -> None: ...
    def wait(self, seconds: float) -> None: ...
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


def validate_navigation_url(
    url: str,
    *,
    policy: dict[str, Any],
    allowed_domains: list[str] | set[str],
) -> str:
    """Validador de domínio HTTPS usado na carga controlada de página (não é ação do modelo)."""
    cleaned = str(url or "").strip()
    if not cleaned:
        raise ActionRejectedError("URL vazia.")

    nav = dict(policy.get("navigation", {}))
    allowed_schemes = {str(s).lower() for s in nav.get("allowed_schemes", ["https"])}
    deny_ip_literals = bool(nav.get("deny_ip_literals", True))
    deny_private_hosts = bool(nav.get("deny_private_hosts", True))

    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in allowed_schemes:
        raise ActionRejectedError(f"Esquema de URL não permitido: {scheme!r}.")

    host = (parsed.hostname or "").lower()
    if not host:
        raise ActionRejectedError("Host de URL ausente.")
    if deny_ip_literals and _is_ip_literal(host):
        raise ActionRejectedError("Acesso direto a endereço IP é proibido.")
    if deny_private_hosts and _is_private_or_local_host(host):
        raise ActionRejectedError(f"Host privado/local proibido: {host!r}.")

    domains = {str(d).lower().lstrip(".") for d in allowed_domains if str(d).strip()}
    if not domains:
        raise ActionRejectedError(
            "Nenhum domínio permitido configurado na allowlist da tarefa (fail-closed)."
        )
    if not any(host == d or host.endswith(f".{d}") for d in domains):
        raise ActionRejectedError(f"Domínio fora da allowlist da tarefa: {host!r}.")
    return cleaned


class AllowlistExecutor:
    """Validador e executor determinístico com política imutável durante a tarefa."""

    def __init__(
        self,
        policy: dict[str, Any],
        *,
        allowed_domains_override: list[str] | None = None,
        allowed_field_ids: list[str] | None = None,
        allow_double_click: bool | None = None,
    ) -> None:
        if policy.get("immutable_during_task") is not True:
            raise ActionRejectedError("Política deve ser marcada immutable_during_task=true.")

        self._policy = deepcopy(policy)
        configured_actions = {str(a).strip().lower() for a in self._policy.get("allowed_actions", [])}
        extra = configured_actions - ALLOWED_PROTOTYPE_ACTIONS
        if extra:
            raise ActionRejectedError(
                f"Política inclui ações não autorizadas para o protótipo: {sorted(extra)}."
            )
        self._allowed_actions = configured_actions & ALLOWED_PROTOTYPE_ACTIONS

        self._forbidden_patterns = [
            str(p).lower() for p in self._policy.get("forbidden_action_patterns", [])
        ]
        self._allowed_keys = {str(k).lower() for k in self._policy.get("allowed_keys", [])}
        self._limits = dict(self._policy.get("limits", {}))

        dc_policy = dict(self._policy.get("double_click_policy", {}))
        self._allow_double_click = (
            bool(allow_double_click)
            if allow_double_click is not None
            else bool(dc_policy.get("authorized_by_default", False))
        )

        field_policy = dict(self._policy.get("authorized_fields", {}))
        self._require_field_id = bool(field_policy.get("require_field_id_for_type_text", True))
        self._deny_password_fields = bool(field_policy.get("deny_password_fields", True))
        fields_src = (
            allowed_field_ids
            if allowed_field_ids is not None
            else field_policy.get("default_allowed_field_ids", [])
        )
        self._allowed_field_ids = {str(fid).strip() for fid in fields_src if str(fid).strip()}

        nav = dict(self._policy.get("navigation", {}))
        domains_src = (
            allowed_domains_override
            if allowed_domains_override is not None
            else nav.get("allowed_domains", [])
        )
        self._allowed_domains = {str(d).lower().lstrip(".") for d in domains_src if str(d).strip()}

    @property
    def allowed_actions(self) -> frozenset[str]:
        return frozenset(self._allowed_actions)

    @property
    def allowed_domains(self) -> frozenset[str]:
        return frozenset(self._allowed_domains)

    @property
    def allowed_field_ids(self) -> frozenset[str]:
        return frozenset(self._allowed_field_ids)

    @property
    def double_click_authorized(self) -> bool:
        return self._allow_double_click

    def validate_page_url(self, url: str) -> str:
        """Valida se uma URL pertence aos domínios autorizados da tarefa."""
        return validate_navigation_url(
            url,
            policy=self._policy,
            allowed_domains=self._allowed_domains,
        )

    def _reject_raw_code_injection(self, raw_payload: Any) -> None:
        text = str(raw_payload).lower()
        for pattern in self._forbidden_patterns:
            if pattern in text:
                raise ActionRejectedError(
                    f"Padrão proibido detectado ('{pattern}'). Código arbitrário não é executado."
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

    def validate(self, raw_command: dict[str, Any]) -> ActionCommand:
        """Valida um dicionário estruturado contra as 7 ações permitidas."""
        if not isinstance(raw_command, dict):
            raise ActionRejectedError("Comando deve ser um dict estruturado, nunca código bruto.")

        for forbidden_key in ("code", "script", "command"):
            if forbidden_key in raw_command:
                raise ActionRejectedError(
                    f"Campo '{forbidden_key}' é proibido. Não executamos código arbitrário."
                )

        action = str(raw_command.get("action", "")).strip().lower()
        if action in REMOVED_ACTIONS:
            raise ActionRejectedError(f"Ação removida da política do protótipo: {action!r}.")
        if not action or action not in self._allowed_actions:
            raise ActionRejectedError(f"Ação não permitida pela allowlist: {action!r}.")

        raw_params = raw_command.get("params", {})
        if not isinstance(raw_params, dict):
            raise ActionRejectedError("Campo 'params' deve ser um dict.")

        self._reject_raw_code_injection(action)

        if action == "screenshot":
            return ActionCommand(action="screenshot", params={}, mutating=False)

        if action == "click":
            ix, iy = self._validate_coord(raw_params.get("x"), raw_params.get("y"))
            return ActionCommand(action="click", params={"x": ix, "y": iy}, mutating=True)

        if action == "double_click":
            if not self._allow_double_click:
                raise ActionRejectedError(
                    "double_click não está autorizado para esta tarefa."
                )
            ix, iy = self._validate_coord(raw_params.get("x"), raw_params.get("y"))
            return ActionCommand(action="double_click", params={"x": ix, "y": iy}, mutating=True)

        if action == "scroll":
            ix, iy = self._validate_coord(raw_params.get("x", 960), raw_params.get("y", 540))
            max_delta = int(self._limits.get("max_scroll_delta", 1200))
            dx = int(raw_params.get("delta_x", 0))
            dy = int(raw_params.get("delta_y", 0))
            if abs(dx) > max_delta or abs(dy) > max_delta:
                raise ActionRejectedError(f"Scroll excede limite ({max_delta}px).")
            return ActionCommand(
                action="scroll",
                params={"x": ix, "y": iy, "delta_x": dx, "delta_y": dy},
                mutating=True,
            )

        if action == "press_key":
            key = str(raw_params.get("key", "")).strip().lower()
            if key not in self._allowed_keys:
                raise ActionRejectedError(f"Tecla não permitida: {key!r}.")
            return ActionCommand(action="press_key", params={"key": key}, mutating=True)

        if action == "type_text":
            text = str(raw_params.get("text", ""))
            max_len = int(self._limits.get("max_text_length", 500))
            if not text or len(text) > max_len:
                raise ActionRejectedError(f"Texto inválido ou acima de {max_len} caracteres.")
            if "\x00" in text:
                raise ActionRejectedError("Caractere nulo proibido em type_text.")

            field_id = str(raw_params.get("field_id", "")).strip()
            field_type = str(raw_params.get("field_type", "text")).strip().lower()
            if self._deny_password_fields and field_type == "password":
                raise ActionRejectedError("Digitação em campo de senha é proibida.")
            if self._require_field_id:
                if not field_id:
                    raise ActionRejectedError("type_text exige 'field_id' autorizado.")
                if not self._allowed_field_ids or field_id not in self._allowed_field_ids:
                    raise ActionRejectedError(f"Campo não autorizado para digitação: {field_id!r}.")
            return ActionCommand(
                action="type_text",
                params={"text": text, "field_id": field_id},
                mutating=True,
            )

        if action == "wait":
            max_wait = float(self._limits.get("max_wait_seconds", 15.0))
            try:
                seconds = float(raw_params.get("seconds", 1.0))
            except (TypeError, ValueError) as exc:
                raise ActionRejectedError("Duração de wait inválida.") from exc
            if seconds < 0 or seconds > max_wait:
                raise ActionRejectedError(f"wait deve estar entre 0 e {max_wait} segundos.")
            return ActionCommand(action="wait", params={"seconds": seconds}, mutating=False)

        raise ActionRejectedError(f"Ação sem tratador explícito: {action!r}.")

    def execute(self, raw_command: dict[str, Any], backend: ActionBackend) -> ExecutionResult:
        """Valida e executa uma única ação permitida no backend injetado."""
        cmd = self.validate(raw_command)
        p = cmd.params

        try:
            if cmd.action == "screenshot":
                path = backend.screenshot()
                return ExecutionResult(True, cmd.action, f"screenshot:{path}", mutating=False)
            if cmd.action == "click":
                backend.click(p["x"], p["y"], clicks=1)
            elif cmd.action == "double_click":
                backend.click(p["x"], p["y"], clicks=2)
            elif cmd.action == "scroll":
                backend.scroll(p["x"], p["y"], p["delta_x"], p["delta_y"])
            elif cmd.action == "press_key":
                backend.press_key(p["key"])
            elif cmd.action == "type_text":
                backend.type_text(p["text"], field_id=p["field_id"])
            elif cmd.action == "wait":
                backend.wait(p["seconds"])
        except Exception as exc:
            if cmd.mutating:
                raise UncertainActionEffectError(
                    f"Efeito externo incerto após despacho de '{cmd.action}': {type(exc).__name__}: {exc}"
                ) from exc
            raise

        return ExecutionResult(True, cmd.action, "ok", mutating=cmd.mutating)
