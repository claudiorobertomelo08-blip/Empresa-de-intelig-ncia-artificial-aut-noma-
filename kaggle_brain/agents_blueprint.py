"""Arquitetura inicial de funcionarios digitais especializados (Fase 3 / REV30).

Define contratos leves, fila de prioridades nao bloqueante, checkpoints/retomada,
escopos de memoria compartilhada controlada, gate de escalonamento (sem chamadas
pagas automaticas) e ledger de resultados, erros e aprendizados.

Nao cria departamentos completos nem finge execucao paralela real em producao:
todos os papeis permanecem em status `blueprint_only` ate aprovacao do fundador.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from kaggle_worker.safety import redact_text

PRIORITIES: tuple[str, ...] = ("critical", "high", "normal", "low")
_PRIORITY_RANK: dict[str, int] = {
    "critical": 4,
    "high": 3,
    "normal": 2,
    "low": 1,
}
TASK_STATUSES: frozenset[str] = frozenset(
    {
        "queued",
        "running",
        "completed",
        "failed",
        "awaiting_founder_approval",
        "escalated_pending_approval",
    }
)


@dataclass(frozen=True)
class AgentRoleSpec:
    role_id: str
    title: str
    scope: str
    allowed_modes: tuple[str, ...]
    memory_namespaces: tuple[str, ...]
    can_execute_actions: bool
    escalation_threshold: str
    status: str = "blueprint_only"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


STARTER_DIGITAL_EMPLOYEES: tuple[AgentRoleSpec, ...] = (
    AgentRoleSpec(
        role_id="coordenador_central",
        title="Coordenador Central",
        scope="Recebe pedidos do fundador, divide em tarefas menores e acompanha estado.",
        allowed_modes=("conversation", "planning"),
        memory_namespaces=("permanent_decisions", "operational", "conversation"),
        can_execute_actions=False,
        escalation_threshold="Risco juridico/financeiro, contradicao nao resolvida ou 2 falhas consecutivas.",
    ),
    AgentRoleSpec(
        role_id="especialista_pesquisa",
        title="Especialista em Pesquisa",
        scope="Coleta e resume referencias verificaveis sem alterar configuracoes ou contas.",
        allowed_modes=("conversation", "planning"),
        memory_namespaces=("operational",),
        can_execute_actions=False,
        escalation_threshold="Fonte nao verificavel ou necessidade de acesso externo pago.",
    ),
    AgentRoleSpec(
        role_id="especialista_planejamento",
        title="Especialista em Planejamento",
        scope="Transforma metas em planos por etapas com riscos, criterios e dependencias.",
        allowed_modes=("planning",),
        memory_namespaces=("permanent_decisions", "operational"),
        can_execute_actions=False,
        escalation_threshold="Estimativa de custo/infraestrutura ou decisao estrategica.",
    ),
    AgentRoleSpec(
        role_id="auditor_qualidade_seguranca",
        title="Auditor de Qualidade e Seguranca",
        scope="Revisa saidas contra rubricas objetivas, privacidade e menor privilegio.",
        allowed_modes=("conversation", "planning"),
        memory_namespaces=("permanent_decisions", "operational"),
        can_execute_actions=False,
        escalation_threshold="Vazamento potencial, instrucao perigosa ou falha em rubrica critica.",
    ),
    AgentRoleSpec(
        role_id="operador_missoes_gateway",
        title="Operador de Missoes (Gateway)",
        scope="Despacha e acompanha missoes controladas no Gateway/Worker via contrato estrito.",
        allowed_modes=("execution_proposal",),
        memory_namespaces=("operational",),
        can_execute_actions=False,
        escalation_threshold="Qualquer acao mutavel externa exige gate humano (W05/W06/W07).",
    ),
)

ROLE_BY_ID: dict[str, AgentRoleSpec] = {r.role_id: r for r in STARTER_DIGITAL_EMPLOYEES}


def _now_utc() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _safe_chmod(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


class DigitalEmployeeQueue:
    """Fila de prioridades com checkpoint, retomada e ledger de aprendizados (stdlib)."""

    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.queue_path = self.base_dir / "tasks.json"
        self.learnings_path = self.base_dir / "learnings_ledger.jsonl"

    def _load(self) -> list[dict[str, Any]]:
        if not self.queue_path.is_file():
            return []
        try:
            data = json.loads(self.queue_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        return [t for t in data.get("tasks", []) if isinstance(t, dict)] if isinstance(data, dict) else []

    def _save(self, tasks: list[dict[str, Any]]) -> None:
        tmp = self.queue_path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps({"schema_version": 1, "updated_at_utc": _now_utc(), "tasks": tasks}, ensure_ascii=False, indent=2)
            + "\n",
            encoding="utf-8",
        )
        _safe_chmod(tmp)
        tmp.replace(self.queue_path)
        _safe_chmod(self.queue_path)

    def _log_learning(self, event: dict[str, Any]) -> None:
        rec = {"timestamp_utc": _now_utc(), **event}
        with self.learnings_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        _safe_chmod(self.learnings_path)

    def enqueue(
        self,
        *,
        mission_id: str,
        role_id: str,
        title: str,
        instruction: str,
        priority: str = "normal",
        mode: str = "planning",
        requires_escalation: bool = False,
    ) -> dict[str, Any]:
        if role_id not in ROLE_BY_ID:
            raise ValueError(f"Papel desconhecido: {role_id!r}.")
        role = ROLE_BY_ID[role_id]
        if priority not in PRIORITIES:
            raise ValueError(f"Prioridade invalida: {priority!r}.")
        if mode not in role.allowed_modes:
            raise ValueError(f"Modo {mode!r} nao permitido para {role_id!r} (permitidos: {role.allowed_modes}).")

        clean_mid = "".join(ch for ch in (mission_id or "") if ch.isalnum() or ch in "-_.")[:80]
        if not clean_mid:
            raise ValueError("mission_id invalido.")
        safe_title = redact_text((title or "").strip())[:140]
        safe_instr = redact_text((instruction or "").strip())[:2_000]
        if not safe_title or not safe_instr:
            raise ValueError("title e instruction obrigatorios.")
        digest = hashlib.sha256(f"{role_id}\n{mode}\n{safe_instr}".encode("utf-8")).hexdigest()

        tasks = self._load()
        for existing in tasks:
            if existing.get("mission_id") == clean_mid:
                if existing.get("payload_sha256") != digest:
                    raise ValueError(f"Conflito de idempotencia para {clean_mid!r}.")
                return {"ok": True, "deduplicated": True, "task": dict(existing)}

        status = "escalated_pending_approval" if requires_escalation else "queued"
        task = {
            "mission_id": clean_mid,
            "role_id": role_id,
            "title": safe_title,
            "instruction": safe_instr,
            "priority": priority,
            "priority_rank": _PRIORITY_RANK[priority],
            "mode": mode,
            "status": status,
            "attempts": 0,
            "checkpoint": None,
            "result_summary": None,
            "last_error": None,
            "payload_sha256": digest,
            "created_at_utc": _now_utc(),
            "created_at_unix": round(time.time(), 3),
            "updated_at_utc": _now_utc(),
        }
        tasks.append(task)
        self._save(tasks)
        return {"ok": True, "deduplicated": False, "task": dict(task)}

    def claim_next(self, *, role_id: str | None = None) -> dict[str, Any] | None:
        tasks = self._load()
        eligible = [
            t
            for t in tasks
            if t.get("status") == "queued" and (role_id is None or t.get("role_id") == role_id)
        ]
        if not eligible:
            return None
        eligible.sort(key=lambda t: (-int(t.get("priority_rank") or 1), float(t.get("created_at_unix") or 0.0)))
        chosen = eligible[0]
        chosen["status"] = "running"
        chosen["attempts"] = int(chosen.get("attempts") or 0) + 1
        chosen["updated_at_utc"] = _now_utc()
        self._save(tasks)
        return dict(chosen)

    def checkpoint_task(self, mission_id: str, checkpoint: dict[str, Any]) -> dict[str, Any]:
        tasks = self._load()
        target = next((t for t in tasks if t.get("mission_id") == mission_id), None)
        if target is None:
            return {"ok": False, "error": "task_not_found"}
        target["checkpoint"] = json.loads(redact_text(json.dumps(checkpoint, ensure_ascii=False)))
        target["updated_at_utc"] = _now_utc()
        self._save(tasks)
        return {"ok": True, "mission_id": mission_id, "checkpoint": target["checkpoint"]}

    def complete_task(self, mission_id: str, *, result_summary: str, learning: str = "") -> dict[str, Any]:
        tasks = self._load()
        target = next((t for t in tasks if t.get("mission_id") == mission_id), None)
        if target is None:
            return {"ok": False, "error": "task_not_found"}
        safe_sum = redact_text(result_summary)[:1_000]
        safe_learn = redact_text(learning)[:500]
        target["status"] = "completed"
        target["result_summary"] = safe_sum
        target["updated_at_utc"] = _now_utc()
        self._save(tasks)
        self._log_learning(
            {
                "outcome": "completed",
                "mission_id": mission_id,
                "role_id": target.get("role_id"),
                "summary": safe_sum[:240],
                "learning": safe_learn,
            }
        )
        return {"ok": True, "mission_id": mission_id, "status": "completed"}

    def fail_or_escalate(
        self,
        mission_id: str,
        *,
        error: str,
        escalate: bool = False,
        learning: str = "",
    ) -> dict[str, Any]:
        """Registra erro e, se escalado, aguarda aprovacao humana (zero chamada paga automatica)."""
        tasks = self._load()
        target = next((t for t in tasks if t.get("mission_id") == mission_id), None)
        if target is None:
            return {"ok": False, "error": "task_not_found"}
        safe_err = redact_text(error)[:400]
        next_status = "escalated_pending_approval" if escalate else "failed"
        target["status"] = next_status
        target["last_error"] = safe_err
        target["updated_at_utc"] = _now_utc()
        self._save(tasks)
        self._log_learning(
            {
                "outcome": next_status,
                "mission_id": mission_id,
                "role_id": target.get("role_id"),
                "error": safe_err,
                "learning": redact_text(learning)[:500],
            }
        )
        return {"ok": True, "mission_id": mission_id, "status": next_status, "paid_escalation_executed": False}

    def resume_interrupted(self) -> dict[str, Any]:
        """Devolve tarefas `running` (interrompidas por queda) para `queued` preservando checkpoint."""
        tasks = self._load()
        requeued: list[str] = []
        for t in tasks:
            if t.get("status") == "running":
                t["status"] = "queued"
                t["updated_at_utc"] = _now_utc()
                requeued.append(str(t["mission_id"]))
        if requeued:
            self._save(tasks)
        return {"ok": True, "requeued_count": len(requeued), "requeued_ids": requeued}

    def blueprint_summary(self) -> dict[str, Any]:
        tasks = self._load()
        return {
            "implementation_stage": "blueprint_and_queue_contract",
            "full_departments_active": False,
            "automatic_paid_escalation": False,
            "roles": [r.to_dict() for r in STARTER_DIGITAL_EMPLOYEES],
            "queue_counts": {st: sum(1 for t in tasks if t.get("status") == st) for st in sorted(TASK_STATUSES)},
        }
