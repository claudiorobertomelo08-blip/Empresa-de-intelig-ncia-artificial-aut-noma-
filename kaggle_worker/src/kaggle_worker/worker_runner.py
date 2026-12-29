"""Orquestrador episódico do Kaggle Worker: contrato completo de retomada e ciclo Agent S3.

Regras:
- Nunca redefine a missão recebida do OpenCode via gateway.
- Utiliza exclusivamente as 6 rotas oficiais POST do Teste 18 (`claim`, `heartbeat`,
  `checkpoint`, `complete`, `fail`, `release`).
- Preserva os 6 campos do contrato (`task_id`, `workflow_id`, `idempotency_key`,
  `attempt`, `lease_id`, `lease_generation`).
- Rejeita leases antigas / tentativas obsoletas.
- Classifica efeitos externos incertos como `needs_reconciliation` (não promete
  execução exatamente uma vez para ações de navegador).
- Para retomada em nova sessão, reconstrói contexto do checkpoint sem presumir que o
  objeto Agent S3 ou a sessão gráfica anterior continuam vivos.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from .agent_s3_adapter import (
    DEFAULT_MAX_SCREENSHOT_BYTES,
    AgentS3AdapterError,
    AgentS3InvalidResponseError,
    AgentS3ModelUnavailableError,
    AgentS3Observation,
    AgentS3SessionAdapter,
    ScreenshotValidationError,
    validate_png_screenshot_bytes,
)
from .allowlist_executor import (
    ActionBackend,
    ActionRejectedError,
    AllowlistExecutor,
    UncertainActionEffectError,
)
from .checkpoint import CheckpointStore, ResumeContext, StaleCheckpointError, TaskCheckpoint
from .gateway_client import GatewayClient, LeaseIdentity, StaleLeaseError
from .safety import BLOCKED_AUTHORIZATION, detect_authorization_block, wrap_untrusted_web_data

NEEDS_RECONCILIATION = "needs_reconciliation"
DEPENDENCY_UNAVAILABLE = "dependency_unavailable"
SCREENSHOT_CAPTURE_INVALID = "screenshot_capture_invalid"


@dataclass(frozen=True)
class TaskLease:
    """Contrato completo de tarefa/lease entregue pelo gateway HTTPS."""

    identity: LeaseIdentity
    instruction: str
    allowed_domains: list[str]
    allowed_field_ids: list[str]
    allow_double_click: bool
    max_steps: int
    max_duration_seconds: int
    resume_from_step: int = 0


@dataclass(frozen=True)
class WorkerOutcome:
    """Resultado final auditável da execução episódica."""

    identity: LeaseIdentity
    status: str
    classification: str | None
    steps_executed: int
    reason: str
    checkpoint_path: str
    reused_live_session: bool = False


class EpisodicWorkerRunner:
    """Executa uma única tarefa episódica conectando Agent S3 -> Allowlist -> Checkpoint -> Gateway."""

    def __init__(
        self,
        *,
        policy: dict[str, Any],
        checkpoint_store: CheckpointStore,
        gateway: GatewayClient,
        max_consecutive_failures: int = 3,
        max_screenshot_bytes: int = DEFAULT_MAX_SCREENSHOT_BYTES,
    ) -> None:
        self.policy = policy
        self.checkpoint_store = checkpoint_store
        self.gateway = gateway
        self.max_consecutive_failures = max(1, int(max_consecutive_failures))
        self.max_screenshot_bytes = max(1, int(max_screenshot_bytes))

    def _step_idempotency_key(self, identity: LeaseIdentity, step: int) -> str:
        return f"{identity.idempotency_key}:step:{step}"

    def run_task(
        self,
        lease: TaskLease,
        *,
        backend: ActionBackend,
        snapshot_provider: Callable[[], dict[str, Any]],
        agent_adapter: AgentS3SessionAdapter,
        screenshot_bytes_provider: Callable[[], bytes],
        resume_context: ResumeContext | None = None,
        active_lease_provider: Callable[[], LeaseIdentity] | None = None,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> WorkerOutcome:
        identity = lease.identity

        if active_lease_provider is not None:
            identity.assert_matches_active(active_lease_provider())

        if resume_context is not None:
            if resume_context.task_id != identity.task_id or resume_context.workflow_id != identity.workflow_id:
                raise StaleLeaseError("ResumeContext não corresponde à tarefa/workflow da lease.")
            if resume_context.reused_live_session:
                raise AgentS3AdapterError("Retomada não pode reutilizar sessão gráfica/Agent S3 anterior.")
            if resume_context.requires_reconciliation:
                started_at = time.time()
                ckpt = TaskCheckpoint(
                    schema_version="1.0",
                    task_id=identity.task_id,
                    workflow_id=identity.workflow_id,
                    idempotency_key=identity.idempotency_key,
                    attempt=identity.attempt,
                    lease_id=identity.lease_id,
                    lease_generation=identity.lease_generation,
                    step_index=resume_context.resume_from_step,
                    max_steps=lease.max_steps,
                    status="blocked",
                    current_url=resume_context.last_known_url,
                    last_action=resume_context.last_action,
                    classification=NEEDS_RECONCILIATION,
                    reason="Tarefa anterior terminou com efeito externo incerto; exige reconciliação.",
                    started_at_epoch=started_at,
                    updated_at_epoch=started_at,
                    elapsed_seconds=0.0,
                    executed_action_keys=sorted(resume_context.executed_action_keys),
                )
                ckpt_path = self.checkpoint_store.save(ckpt)
                self.gateway.fail(
                    identity,
                    reason=ckpt.reason or NEEDS_RECONCILIATION,
                    classification=NEEDS_RECONCILIATION,
                )
                return WorkerOutcome(
                    identity=identity,
                    status="blocked",
                    classification=NEEDS_RECONCILIATION,
                    steps_executed=resume_context.resume_from_step,
                    reason=ckpt.reason or NEEDS_RECONCILIATION,
                    checkpoint_path=str(ckpt_path),
                    reused_live_session=False,
                )

        # Sempre inicializa uma nova instância lógica do Agent S3 para esta sessão episódica.
        agent_adapter.initialize()

        executor = AllowlistExecutor(
            self.policy,
            allowed_domains_override=lease.allowed_domains,
            allowed_field_ids=lease.allowed_field_ids,
            allow_double_click=lease.allow_double_click,
        )

        start_step = max(
            lease.resume_from_step,
            resume_context.resume_from_step if resume_context is not None else 0,
        )
        executed_keys = list(resume_context.executed_action_keys) if resume_context is not None else []
        executed_set = set(executed_keys)

        started_at = time.time()
        checkpoint = TaskCheckpoint(
            schema_version="1.0",
            task_id=identity.task_id,
            workflow_id=identity.workflow_id,
            idempotency_key=identity.idempotency_key,
            attempt=identity.attempt,
            lease_id=identity.lease_id,
            lease_generation=identity.lease_generation,
            step_index=start_step,
            max_steps=lease.max_steps,
            status="running",
            current_url=resume_context.last_known_url if resume_context else "",
            last_action=resume_context.last_action if resume_context else None,
            classification=None,
            reason=None,
            started_at_epoch=started_at,
            updated_at_epoch=started_at,
            elapsed_seconds=0.0,
            executed_action_keys=executed_keys,
        )

        consecutive_failures = 0
        final_status = "released"
        final_classification: str | None = None
        final_reason = "encerrado"
        aborted_by_stale = False
        in_flight_exception: BaseException | None = None
        last_ckpt_path = self.checkpoint_store.save(checkpoint)

        try:
            for step in range(start_step, lease.max_steps):
                if cancel_requested is not None and cancel_requested():
                    final_status = "released"
                    final_classification = "cancelled"
                    final_reason = "Cancelamento controlado solicitado."
                    break

                if active_lease_provider is not None:
                    identity.assert_matches_active(active_lease_provider())

                elapsed = time.time() - started_at
                if elapsed >= lease.max_duration_seconds:
                    final_status = "paused"
                    final_classification = "time_limit_reached"
                    final_reason = f"Duração máxima atingida ({lease.max_duration_seconds}s)."
                    break

                snapshot = snapshot_provider()
                page_url = str(snapshot.get("url", ""))
                checkpoint.current_url = page_url
                checkpoint.step_index = step
                checkpoint.updated_at_epoch = time.time()
                checkpoint.elapsed_seconds = checkpoint.updated_at_epoch - started_at

                auth_check = detect_authorization_block(
                    url=page_url,
                    title=str(snapshot.get("title", "")),
                    visible_text=str(snapshot.get("visible_text_sample", "")),
                    has_password_input=bool(snapshot.get("has_password_input", False)),
                    policy=self.policy,
                )
                if auth_check.blocked:
                    final_status = "blocked"
                    final_classification = BLOCKED_AUTHORIZATION
                    final_reason = auth_check.reason
                    self.gateway.fail(identity, reason=final_reason, classification=BLOCKED_AUTHORIZATION)
                    break

                if page_url and page_url != "about:blank":
                    try:
                        executor.validate_page_url(page_url)
                    except ActionRejectedError as exc:
                        final_status = "blocked"
                        final_classification = "domain_not_allowed"
                        final_reason = str(exc)
                        self.gateway.fail(identity, reason=final_reason, classification=final_classification)
                        break

                self.gateway.heartbeat(identity, step_index=step)

                step_key = self._step_idempotency_key(identity, step)
                if step_key in executed_set:
                    agent_adapter.record_execution_feedback(
                        step_index=step,
                        action="skipped_idempotent_replay",
                        accepted=True,
                        detail=f"Passo já registrado com idempotency_key={step_key}; não reexecutado.",
                    )
                    continue

                shot_ref = backend.screenshot()
                if not callable(screenshot_bytes_provider):
                    final_status = "failed"
                    final_classification = SCREENSHOT_CAPTURE_INVALID
                    final_reason = (
                        "screenshot_capture_invalid: provedor obrigatório de bytes PNG ausente ou inválido."
                    )
                    self.gateway.fail(identity, reason=final_reason, classification=final_classification)
                    break
                try:
                    raw_shot_bytes = screenshot_bytes_provider()
                    shot_bytes = validate_png_screenshot_bytes(
                        raw_shot_bytes,
                        max_bytes=self.max_screenshot_bytes,
                    )
                except Exception as exc:
                    final_status = "failed"
                    final_classification = SCREENSHOT_CAPTURE_INVALID
                    final_reason = (
                        f"screenshot_capture_invalid: falha na captura PNG válida ({type(exc).__name__}: {exc})."
                    )
                    self.gateway.fail(identity, reason=final_reason, classification=final_classification)
                    break

                untrusted = wrap_untrusted_web_data(str(snapshot.get("visible_text_sample", "")))
                obs = AgentS3Observation(
                    step_index=step,
                    screenshot_ref=shot_ref,
                    screenshot_bytes=shot_bytes,
                    url=page_url,
                    title=str(snapshot.get("title", "")),
                    untrusted_text_sample=str(untrusted["content"]),
                    last_execution_feedback=dict(agent_adapter.last_feedback),
                )

                try:
                    decision = agent_adapter.request_next_decision(
                        instruction=lease.instruction,
                        observation=obs,
                    )
                except ScreenshotValidationError as exc:
                    final_status = "failed"
                    final_classification = SCREENSHOT_CAPTURE_INVALID
                    final_reason = str(exc)
                    self.gateway.fail(identity, reason=final_reason, classification=final_classification)
                    break
                except AgentS3ModelUnavailableError as exc:
                    final_status = "paused"
                    final_classification = DEPENDENCY_UNAVAILABLE
                    final_reason = str(exc)
                    break
                except (AgentS3InvalidResponseError, AgentS3AdapterError) as exc:
                    consecutive_failures += 1
                    agent_adapter.record_execution_feedback(
                        step_index=step,
                        action=None,
                        accepted=False,
                        detail="Resposta inválida do Agent S3",
                        error=str(exc),
                    )
                    if consecutive_failures >= self.max_consecutive_failures:
                        final_status = "failed"
                        final_classification = "invalid_model_response_limit"
                        final_reason = str(exc)
                        self.gateway.fail(identity, reason=final_reason, classification=final_classification)
                        break
                    last_ckpt_path = self.checkpoint_store.save(checkpoint)
                    continue

                if decision.kind == "done":
                    final_status = "completed"
                    final_classification = "ok"
                    final_reason = decision.reason or "Tarefa concluída."
                    self.gateway.complete(
                        identity,
                        summary={"steps_executed": step + 1, "reason": final_reason},
                    )
                    break

                if decision.kind == "fail":
                    final_status = "failed"
                    final_classification = "agent_reported_failure"
                    final_reason = decision.reason or "Falha reportada pelo Agent S3."
                    self.gateway.fail(identity, reason=final_reason, classification=final_classification)
                    break

                assert decision.action_payload is not None
                try:
                    result = executor.execute(decision.action_payload, backend)
                    consecutive_failures = 0
                    checkpoint.last_action = result.action
                    if result.mutating:
                        executed_set.add(step_key)
                        executed_keys.append(step_key)
                        checkpoint.executed_action_keys = executed_keys
                    agent_adapter.record_execution_feedback(
                        step_index=step,
                        action=result.action,
                        accepted=True,
                        detail=result.detail,
                    )
                except UncertainActionEffectError as exc:
                    # Efeito externo incerto em ação mutável -> nunca retry cego!
                    checkpoint.last_action = f"uncertain:{exc}"
                    final_status = "blocked"
                    final_classification = NEEDS_RECONCILIATION
                    final_reason = str(exc)
                    self.gateway.fail(identity, reason=final_reason, classification=NEEDS_RECONCILIATION)
                    break
                except ActionRejectedError as exc:
                    consecutive_failures += 1
                    checkpoint.last_action = f"rejected:{exc}"
                    agent_adapter.record_execution_feedback(
                        step_index=step,
                        action=None,
                        accepted=False,
                        detail="Ação rejeitada pela allowlist",
                        error=str(exc),
                    )
                    if consecutive_failures >= self.max_consecutive_failures:
                        final_status = "failed"
                        final_classification = "action_rejected_limit"
                        final_reason = str(exc)
                        self.gateway.fail(identity, reason=final_reason, classification=final_classification)
                        break
                    last_ckpt_path = self.checkpoint_store.save(checkpoint)
                    continue

                last_ckpt_path = self.checkpoint_store.save(checkpoint)
                self.gateway.checkpoint(identity, checkpoint_payload=checkpoint.to_dict())
            else:
                final_status = "paused"
                final_classification = "step_limit_reached"
                final_reason = f"Limite máximo de passos atingido ({lease.max_steps})."
        except (StaleLeaseError, StaleCheckpointError):
            aborted_by_stale = True
            raise
        except BaseException as exc:
            in_flight_exception = exc
            final_status = "failed"
            final_classification = "unexpected_error"
            final_reason = f"Erro inesperado no worker: {type(exc).__name__}"
            raise
        finally:
            agent_adapter.close()
            if not aborted_by_stale:
                checkpoint.status = final_status
                checkpoint.classification = final_classification
                checkpoint.reason = final_reason
                checkpoint.updated_at_epoch = time.time()
                checkpoint.elapsed_seconds = checkpoint.updated_at_epoch - started_at
                try:
                    last_ckpt_path = self.checkpoint_store.save(checkpoint)
                except StaleCheckpointError:
                    pass
                if final_status in {"paused", "released"}:
                    try:
                        self.gateway.release(
                            identity,
                            reason=final_reason,
                            classification=final_classification or final_status,
                        )
                    except Exception:
                        if in_flight_exception is None:
                            raise

        return WorkerOutcome(
            identity=identity,
            status=final_status,
            classification=final_classification,
            steps_executed=checkpoint.step_index + (1 if final_status == "completed" else 0),
            reason=final_reason,
            checkpoint_path=str(last_ckpt_path),
            reused_live_session=False,
        )
