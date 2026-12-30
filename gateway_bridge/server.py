"""Gateway HTTPS mínimo da Empresa Digital Autônoma (stdlib Python).

Separação estrita de papéis:
- Token OpenCode (`opencode_token`): acesso exclusivo a `/v1/opencode/*`.
- Token Worker (`worker_token`): acesso exclusivo às 6 rotas oficiais `POST /v1/worker/*`.
- `/healthz`: verificação mínima de vida sem dados sensíveis.

Sem shell, eval, exec, subprocess ou acesso direto a PostgreSQL.
"""

from __future__ import annotations

import hmac
import json
import ssl
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

from kaggle_worker.safety import redact_text

from .protocol import (
    MAX_BODY_BYTES,
    OFFICIAL_GATEWAY_ENDPOINTS,
    OPENCODE_ROUTES,
    GatewayValidationError,
    _SAFE_ID_RE,
    build_audit_event,
    is_json_content_type,
    parse_lease_identity,
    validate_opencode_submission,
    validate_worker_claim_payload,
)
from .sqlite_store import SQLiteTaskStore
from .store import InMemoryTaskStore, LeaseConflictError, TaskNotFoundError

_MIN_TOKEN_LEN = 12
_WORKER_ROUTES_SET: frozenset[str] = frozenset(OFFICIAL_GATEWAY_ENDPOINTS.values())


@dataclass(frozen=True)
class GatewayServerConfig:
    host: str = "127.0.0.1"
    port: int = 8443
    opencode_token: str = ""
    worker_token: str = ""
    certfile: str = ""
    keyfile: str = ""
    db_path: str | None = None
    lease_ttl_seconds: float = 120.0
    request_timeout_seconds: float = 15.0

    def validate(self) -> None:
        if len(self.opencode_token) < _MIN_TOKEN_LEN:
            raise ValueError(f"opencode_token deve ter ao menos {_MIN_TOKEN_LEN} caracteres.")
        if len(self.worker_token) < _MIN_TOKEN_LEN:
            raise ValueError(f"worker_token deve ter ao menos {_MIN_TOKEN_LEN} caracteres.")
        if hmac.compare_digest(self.opencode_token, self.worker_token):
            raise ValueError("opencode_token e worker_token devem ser distintos (separação de papéis).")
        if not self.certfile or not self.keyfile:
            raise ValueError("certfile e keyfile TLS são obrigatórios para o Gateway HTTPS.")


def _extract_bearer(header_value: str | None) -> str | None:
    if not header_value:
        return None
    parts = header_value.strip().split(" ")
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1]:
        return None
    return parts[1]


def _make_handler(
    config: GatewayServerConfig,
    store: SQLiteTaskStore | InMemoryTaskStore,
) -> type[BaseHTTPRequestHandler]:
    class _GatewayHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = config.request_timeout_seconds

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Evita logs brutos com headers ou tokens no stderr padrão.
            return None

        def _drain_bounded_body(self) -> None:
            raw_len = self.headers.get("Content-Length")
            if not raw_len:
                return
            try:
                remaining = int(raw_len)
            except ValueError:
                return
            if remaining <= 0 or remaining > 262_144:
                return
            try:
                self.rfile.read(remaining)
            except OSError:
                pass

        def _send_json(self, status_code: int, payload: dict[str, Any], *, drain_body: bool = False) -> None:
            if drain_body:
                self._drain_bounded_body()
            body = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()
            self.close_connection = True

        def _authenticate(self, required_role: str, route: str) -> bool:
            token = _extract_bearer(self.headers.get("Authorization"))
            if token is None:
                store.record_audit(
                    build_audit_event(
                        event="auth_missing",
                        actor="anonymous",
                        route=route,
                        status_code=401,
                        outcome="unauthorized",
                        reason="Cabeçalho Authorization Bearer ausente ou malformado.",
                    )
                )
                self._send_json(401, {"accepted": False, "error_code": "unauthorized"}, drain_body=True)
                return False

            is_opencode = hmac.compare_digest(token, config.opencode_token)
            is_worker = hmac.compare_digest(token, config.worker_token)
            if not is_opencode and not is_worker:
                store.record_audit(
                    build_audit_event(
                        event="auth_invalid",
                        actor="unknown",
                        route=route,
                        status_code=401,
                        outcome="unauthorized",
                        reason="Token Bearer inválido.",
                    )
                )
                self._send_json(401, {"accepted": False, "error_code": "unauthorized"}, drain_body=True)
                return False

            actual_role = "opencode" if is_opencode else "worker"
            if actual_role != required_role:
                store.record_audit(
                    build_audit_event(
                        event="auth_forbidden_role",
                        actor=actual_role,
                        route=route,
                        status_code=403,
                        outcome="forbidden",
                        reason=f"Papel '{actual_role}' não autorizado em rota de '{required_role}'.",
                    )
                )
                self._send_json(403, {"accepted": False, "error_code": "forbidden_role"}, drain_body=True)
                return False

            return True

        def _read_json_body(self, route: str, actor: str) -> dict[str, Any] | None:
            if not is_json_content_type(self.headers.get("Content-Type")):
                store.record_audit(
                    build_audit_event(
                        event="invalid_content_type",
                        actor=actor,
                        route=route,
                        status_code=415,
                        outcome="rejected",
                        reason="Content-Type deve ser application/json.",
                    )
                )
                self._send_json(415, {"accepted": False, "error_code": "unsupported_media_type"}, drain_body=True)
                return None

            if self.headers.get("Transfer-Encoding"):
                self._send_json(400, {"accepted": False, "error_code": "transfer_encoding_not_supported"})
                return None

            raw_len = self.headers.get("Content-Length")
            if raw_len is None:
                self._send_json(400, {"accepted": False, "error_code": "missing_content_length"})
                return None
            try:
                content_length = int(raw_len)
            except ValueError:
                self._send_json(400, {"accepted": False, "error_code": "invalid_content_length"})
                return None
            if content_length < 0:
                self._send_json(400, {"accepted": False, "error_code": "invalid_content_length"})
                return None
            if content_length > MAX_BODY_BYTES:
                store.record_audit(
                    build_audit_event(
                        event="payload_too_large",
                        actor=actor,
                        route=route,
                        status_code=413,
                        outcome="rejected",
                        reason=f"Payload excedeu {MAX_BODY_BYTES} bytes.",
                    )
                )
                self._send_json(413, {"accepted": False, "error_code": "payload_too_large"}, drain_body=True)
                return None

            raw_bytes = self.rfile.read(content_length)
            try:
                parsed = json.loads(raw_bytes.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                store.record_audit(
                    build_audit_event(
                        event="invalid_json",
                        actor=actor,
                        route=route,
                        status_code=400,
                        outcome="rejected",
                        reason="Corpo JSON inválido.",
                    )
                )
                self._send_json(400, {"accepted": False, "error_code": "invalid_json"})
                return None
            if not isinstance(parsed, dict):
                self._send_json(400, {"accepted": False, "error_code": "invalid_payload"})
                return None
            return parsed

        def do_GET(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            if path == "/healthz":
                self._send_json(200, {"status": "ok", "service": "eda-gateway-minimal"})
                return

            if path == OPENCODE_ROUTES["health"]:
                if not self._authenticate("opencode", path):
                    return
                self._send_json(200, {"status": "ok", "role": "opencode"})
                return

            if path == OPENCODE_ROUTES["list_tasks"]:
                if not self._authenticate("opencode", path):
                    return
                records = store.list_tasks(limit=50)
                self._send_json(
                    200,
                    {
                        "accepted": True,
                        "tasks": [r.to_public_dict() for r in records],
                        "storage_backend": type(store).__name__,
                    },
                )
                return

            if path == OPENCODE_ROUTES["audit"]:
                if not self._authenticate("opencode", path):
                    return
                events = store.get_audit_events()
                self._send_json(
                    200,
                    {
                        "accepted": True,
                        "events": events[-200:],
                        "total_count": len(events),
                    },
                )
                return

            if path.startswith(OPENCODE_ROUTES["task_status_prefix"]):
                if not self._authenticate("opencode", path):
                    return
                rest = path[len(OPENCODE_ROUTES["task_status_prefix"]) :]
                if rest.endswith("/checkpoints"):
                    task_id = rest[: -len("/checkpoints")]
                    if not task_id or len(task_id) > 128 or not _SAFE_ID_RE.match(task_id):
                        self._send_json(400, {"accepted": False, "error_code": "invalid_task_id"})
                        return
                    try:
                        rec = store.get_task(task_id)
                        checkpoints = store.get_checkpoints(task_id)
                    except TaskNotFoundError:
                        self._send_json(404, {"accepted": False, "error_code": "task_not_found"})
                        return
                    except RuntimeError as exc:
                        self._send_json(
                            500,
                            {
                                "accepted": False,
                                "error_code": "checkpoint_integrity_error",
                                "reason": redact_text(str(exc)),
                            },
                        )
                        return
                    store.record_audit(
                        build_audit_event(
                            event="opencode_get_checkpoints",
                            actor="opencode",
                            route=path,
                            status_code=200,
                            outcome="ok",
                            task_id=rec.task_id,
                            workflow_id=rec.workflow_id,
                            idempotency_key=rec.idempotency_key,
                        )
                    )
                    self._send_json(
                        200,
                        {
                            "accepted": True,
                            "task_id": rec.task_id,
                            "checkpoints": checkpoints,
                        },
                    )
                    return
                task_id = rest
                if not task_id or len(task_id) > 128 or not _SAFE_ID_RE.match(task_id):
                    self._send_json(400, {"accepted": False, "error_code": "invalid_task_id"})
                    return
                try:
                    rec = store.get_task(task_id)
                except TaskNotFoundError:
                    self._send_json(404, {"accepted": False, "error_code": "task_not_found"})
                    return
                store.record_audit(
                    build_audit_event(
                        event="opencode_get_task",
                        actor="opencode",
                        route=path,
                        status_code=200,
                        outcome=rec.status,
                        task_id=rec.task_id,
                        workflow_id=rec.workflow_id,
                        idempotency_key=rec.idempotency_key,
                    )
                )
                self._send_json(200, {"accepted": True, "task": rec.to_public_dict()})
                return

            if path in _WORKER_ROUTES_SET:
                self._send_json(405, {"accepted": False, "error_code": "method_not_allowed"})
                return

            self._send_json(404, {"accepted": False, "error_code": "not_found"})

        def do_POST(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path

            if path == OPENCODE_ROUTES["submit_task"]:
                if not self._authenticate("opencode", path):
                    return
                raw_payload = self._read_json_body(path, "opencode")
                if raw_payload is None:
                    return
                try:
                    validated = validate_opencode_submission(raw_payload)
                    rec, deduplicated = store.submit_task(validated)
                except GatewayValidationError as exc:
                    store.record_audit(
                        build_audit_event(
                            event="opencode_submit_rejected",
                            actor="opencode",
                            route=path,
                            status_code=400,
                            outcome="rejected",
                            reason=str(exc),
                        )
                    )
                    self._send_json(
                        400,
                        {
                            "accepted": False,
                            "error_code": "invalid_payload",
                            "reason": redact_text(str(exc)),
                        },
                    )
                    return
                except LeaseConflictError as exc:
                    store.record_audit(
                        build_audit_event(
                            event="opencode_submit_conflict",
                            actor="opencode",
                            route=path,
                            status_code=409,
                            outcome="conflict",
                            reason=str(exc),
                        )
                    )
                    self._send_json(
                        409,
                        {
                            "accepted": False,
                            "error_code": "idempotency_conflict",
                            "reason": redact_text(str(exc)),
                        },
                    )
                    return

                status_code = 200 if deduplicated else 201
                store.record_audit(
                    build_audit_event(
                        event="opencode_submit_task",
                        actor="opencode",
                        route=path,
                        status_code=status_code,
                        outcome="deduplicated" if deduplicated else "queued",
                        task_id=rec.task_id,
                        workflow_id=rec.workflow_id,
                        idempotency_key=rec.idempotency_key,
                    )
                )
                self._send_json(
                    status_code,
                    {
                        "accepted": True,
                        "deduplicated": deduplicated,
                        "task": rec.to_public_dict(),
                    },
                )
                return

            if path in _WORKER_ROUTES_SET:
                if not self._authenticate("worker", path):
                    return
                raw_payload = self._read_json_body(path, "worker")
                if raw_payload is None:
                    return
                self._handle_worker_route(path, raw_payload)
                return

            self._send_json(404, {"accepted": False, "error_code": "not_found"})

        def _handle_worker_route(self, path: str, raw_payload: dict[str, Any]) -> None:
            header_worker_id = self.headers.get("X-Worker-Id")

            if path == OFFICIAL_GATEWAY_ENDPOINTS["claim"]:
                try:
                    req_data = validate_worker_claim_payload(raw_payload, header_worker_id)
                except GatewayValidationError as exc:
                    self._send_json(
                        400,
                        {"accepted": False, "error_code": "invalid_payload", "reason": redact_text(str(exc))},
                    )
                    return
                claimed = store.claim_task(
                    worker_id=req_data["worker_id"],
                    task_id=req_data["task_id"],
                    workflow_id=req_data["workflow_id"],
                )
                if claimed is None:
                    store.record_audit(
                        build_audit_event(
                            event="worker_claim_empty",
                            actor="worker",
                            route=path,
                            status_code=200,
                            outcome="no_task_available",
                            worker_id=req_data["worker_id"],
                            idempotency_key=req_data["idempotency_key"],
                        )
                    )
                    self._send_json(200, {"accepted": False, "status": "no_task_available", "task": None})
                    return

                store.record_audit(
                    build_audit_event(
                        event="worker_claim_ok",
                        actor="worker",
                        route=path,
                        status_code=200,
                        outcome="leased",
                        worker_id=req_data["worker_id"],
                        task_id=claimed["task_id"],
                        workflow_id=claimed["workflow_id"],
                        idempotency_key=claimed["idempotency_key"],
                    )
                )
                self._send_json(
                    200,
                    {
                        "accepted": True,
                        "status": "leased",
                        "task": claimed,
                        "lease": claimed["lease"],
                    },
                )
                return

            try:
                worker_id, identity = parse_lease_identity(raw_payload, header_worker_id)
            except GatewayValidationError as exc:
                self._send_json(
                    400,
                    {"accepted": False, "error_code": "invalid_payload", "reason": redact_text(str(exc))},
                )
                return

            try:
                if path == OFFICIAL_GATEWAY_ENDPOINTS["heartbeat"]:
                    step_idx = raw_payload.get("step_index", 0)
                    if isinstance(step_idx, bool) or not isinstance(step_idx, int) or step_idx < 0:
                        raise GatewayValidationError("Campo 'step_index' deve ser inteiro >= 0.")
                    res = store.heartbeat(worker_id, identity, step_idx)
                    outcome = "heartbeat_ok"
                elif path == OFFICIAL_GATEWAY_ENDPOINTS["checkpoint"]:
                    ckpt = raw_payload.get("checkpoint")
                    if not isinstance(ckpt, dict):
                        raise GatewayValidationError("Campo 'checkpoint' deve ser um objeto JSON.")
                    res = store.checkpoint(worker_id, identity, ckpt)
                    outcome = "checkpoint_saved"
                elif path == OFFICIAL_GATEWAY_ENDPOINTS["complete"]:
                    summary = raw_payload.get("summary")
                    if not isinstance(summary, dict):
                        raise GatewayValidationError("Campo 'summary' deve ser um objeto JSON.")
                    res = store.complete(worker_id, identity, summary)
                    outcome = "completed"
                elif path == OFFICIAL_GATEWAY_ENDPOINTS["fail"]:
                    reason = str(raw_payload.get("reason", "failed"))
                    classification = str(raw_payload.get("classification", "failed"))
                    res = store.fail(worker_id, identity, reason=reason, classification=classification)
                    outcome = res["status"]
                elif path == OFFICIAL_GATEWAY_ENDPOINTS["release"]:
                    reason = str(raw_payload.get("reason", "released"))
                    classification = str(raw_payload.get("classification", "released"))
                    res = store.release(worker_id, identity, reason=reason, classification=classification)
                    outcome = "released"
                else:
                    self._send_json(404, {"accepted": False, "error_code": "not_found"})
                    return
            except GatewayValidationError as exc:
                self._send_json(
                    400,
                    {"accepted": False, "error_code": "invalid_payload", "reason": redact_text(str(exc))},
                )
                return
            except LeaseConflictError as exc:
                store.record_audit(
                    build_audit_event(
                        event="worker_lease_conflict",
                        actor="worker",
                        route=path,
                        status_code=409,
                        outcome="stale_lease",
                        reason=str(exc),
                        worker_id=worker_id,
                        identity=identity,
                    )
                )
                self._send_json(
                    409,
                    {
                        "accepted": False,
                        "error_code": "stale_lease",
                        "reason": redact_text(str(exc)),
                    },
                )
                return

            store.record_audit(
                build_audit_event(
                    event="worker_route_ok",
                    actor="worker",
                    route=path,
                    status_code=200,
                    outcome=outcome,
                    worker_id=worker_id,
                    identity=identity,
                )
            )
            self._send_json(200, res)

    return _GatewayHandler


def create_gateway_server(
    config: GatewayServerConfig,
    store: SQLiteTaskStore | InMemoryTaskStore | None = None,
) -> tuple[ThreadingHTTPServer, SQLiteTaskStore | InMemoryTaskStore]:
    """Cria o servidor HTTPS do Gateway com persistência durável (SQLiteTaskStore quando db_path definido)."""
    config.validate()
    if store is not None:
        task_store: SQLiteTaskStore | InMemoryTaskStore = store
    elif config.db_path:
        task_store = SQLiteTaskStore(
            config.db_path,
            lease_ttl_seconds=config.lease_ttl_seconds,
        )
    else:
        task_store = InMemoryTaskStore(lease_ttl_seconds=config.lease_ttl_seconds)
    handler = _make_handler(config, task_store)
    httpd = ThreadingHTTPServer((config.host, config.port), handler)
    httpd.daemon_threads = True

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(certfile=config.certfile, keyfile=config.keyfile)
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    return httpd, task_store
