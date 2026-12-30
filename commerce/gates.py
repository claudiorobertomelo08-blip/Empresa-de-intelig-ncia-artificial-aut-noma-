"""Gates obrigatorios de seguranca comercial (fail-closed): W05, W06 e W07.

Nenhuma publicacao, envio de mensagem externa ou gasto em anuncios pode ocorrer
sem aprovacao humana explicita fora deste runtime (permanecem bloqueados).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


class GateBlockedError(PermissionError):
    """Excecao levantada quando uma acao tenta cruzar um gate fechado (W05/W06/W07)."""

    def __init__(self, gate_id: str, reason: str) -> None:
        super().__init__(reason)
        self.gate_id = gate_id
        self.error_code = f"gate_blocked_{gate_id.lower()}"
        self.status_code = 403
        self.reason = reason


@dataclass(frozen=True)
class GatePolicy:
    gate_id: str
    title: str
    scope: str
    status: str  # sempre "locked_fail_closed" nesta fase
    allows_execution: bool
    required_authority: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


GATE_POLICIES: dict[str, GatePolicy] = {
    "W05": GatePolicy(
        gate_id="W05",
        title="Publicação externa",
        scope="Publicar páginas, artigos, posts, ofertas ou campanhas em canais públicos.",
        status="locked_fail_closed",
        allows_execution=False,
        required_authority="Aprovação formal do fundador com URL e conteúdo revisados.",
    ),
    "W06": GatePolicy(
        gate_id="W06",
        title="Envio de mensagens",
        scope="Enviar e-mails, DMs, WhatsApp, respostas ou sequências comerciais a terceiros.",
        status="locked_fail_closed",
        allows_execution=False,
        required_authority="Aprovação formal do fundador com destinatários, opt-in e copy revisados.",
    ),
    "W07": GatePolicy(
        gate_id="W07",
        title="Anúncios e gastos",
        scope="Criar, ativar ou alterar orçamento em mídia paga, APIs cobradas ou compras.",
        status="locked_fail_closed",
        allows_execution=False,
        required_authority="Aprovação financeira explícita do fundador com teto de orçamento.",
    ),
}


def list_gates() -> list[dict[str, Any]]:
    return [GATE_POLICIES[k].to_dict() for k in ("W05", "W06", "W07")]


def enforce_gate_closed(gate_id: str, *, action: str) -> None:
    """Bloqueia de forma fail-closed qualquer tentativa de acao controlada."""
    normalized = (gate_id or "").strip().upper()
    policy = GATE_POLICIES.get(normalized)
    if policy is None:
        raise GateBlockedError(
            "UNKNOWN",
            f"Gate desconhecido '{normalized}'; execucao bloqueada por seguranca (fail-closed).",
        )
    if not policy.allows_execution:
        raise GateBlockedError(
            policy.gate_id,
            (
                f"Ação '{action}' bloqueada pelo gate {policy.gate_id} ({policy.title}). "
                f"Requer: {policy.required_authority}"
            ),
        )
