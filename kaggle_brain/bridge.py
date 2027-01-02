"""Ponte privada e autenticada Gemini <-> Cerebro (OpenCode + Ollama + Qwen).

Implementa dois transportes privados sobre o mesmo contrato estrito de seguranca:
1. BridgeHTTPServer / BridgeClient: HTTP apenas em loopback (127.0.0.1) por padrao
   ou HTTPS obrigatorio para chamadas remotas, autenticacao Bearer em tempo constante
   (hmac.compare_digest), assinatura HMAC-SHA256 opcional com janela anti-replay,
   sem CORS curinga, sem exec/eval/shell e sem vazamento de credenciais.
2. FileMissionQueue: fila privada baseada em arquivos JSONL (inbox/outbox) para
   comunicacao assincrona auditavel no Kaggle quando conexoes diretas de entrada
   nao sao viaveis sem tunel publico inseguro.

Todos os modos respeitam separacao estrita:
- conversation
- planning
- execution_proposal (proposta humana apenas — nunca executa comandos)
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from brain.opencode_bridge import (
    ALLOWED_MODES,
    OpenCodeBrainClient,
    OpenCodeBrainError,
    redact_text,
    validate_service_url,
)
from kaggle_brain.persistence import MissionLedger, ensure_state_dirs

DEFAULT_BRIDGE_PORT = 4097
MIN_TOKEN_LENGTH = 24
MAX_REQUEST_BYTES = 32_768
MAX_PROMPT_CHARS = 4_000
REPLAY_WINDOW_SECONDS = 300

BRIDGE_ALLOWED_MODES: frozenset[str] = frozenset(ALLOWED_MODES)


class BridgeError(RuntimeError):
    """Erro classificado da ponte privada Gemini <-> Cerebro."""

    def __init__(self, code: str, message: str, *, status_code: int = 400) -> None:
        super().__init__(redact_text(message))
        self.code = code
        self.status_code = status_code


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


def _contains_secret_material(text: str) -> bool:
    """Detecta e bloqueia envio de credenciais/tokens no conteudo da missao."""
    if not text:
        return False
    return redact_text(text) != text


def validate_mission_request(payload: Any) -> dict[str, str]:
    """Valida contrato da missao (fail-closed contra modos invalidos e segredos no payload)."""
    if not isinstance(payload, dict):
        raise BridgeError("invalid_payload", "Corpo da missao deve ser um objeto JSON.", status_code=400)
    mission_id = str(payload.get("mission_id") or "").strip()
    clean_id = "".join(ch for ch in mission_id if ch.isalnum() or ch in "-_.")
    if not clean_id or clean_id != mission_id or len(clean_id) > 80:
        raise BridgeError(
            "invalid_mission_id",
            "mission_id obrigatorio (apenas letras, numeros, '-', '_' e '.', max 80 caracteres).",
            status_code=400,
        )
    mode = str(payload.get("mode") or "").strip()
    if mode not in BRIDGE_ALLOWED_MODES:
        raise BridgeError(
            "invalid_mode",
            f"Modo nao permitido: {mode!r}. Use conversation, planning ou execution_proposal.",
            status_code=400,
        )
    prompt = str(payload.get("prompt") or "").strip()
    if not prompt:
        raise BridgeError("empty_prompt", "O campo prompt nao pode estar vazio.", status_code=400)
    if len(prompt) > MAX_PROMPT_CHARS:
        raise BridgeError("prompt_too_long", f"prompt excede {MAX_PROMPT_CHARS} caracteres.", status_code=400)
    if _contains_secret_material(prompt):
        raise BridgeError(
            "secret_in_mission_payload",
            "Credencial ou token detectado no conteudo da missao; envio bloqueado por seguranca.",
            status_code=400,
        )
    session_id = str(payload.get("session_id") or "").strip()
    if session_id and (len(session_id) > 128 or any(ord(c) < 32 or ord(c) == 127 for c in session_id)):
        raise BridgeError("invalid_session_id", "session_id invalido.", status_code=400)
    return {
        "mission_id": clean_id,
        "mode": mode,
        "prompt": prompt,
        "session_id": session_id,
    }


def compute_hmac_signature(token: str, timestamp: str, body_bytes: bytes) -> str:
    msg = timestamp.encode("utf-8") + b"." + body_bytes
    return hmac.new(token.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def verify_hmac_signature(
    token: str,
    timestamp: str | None,
    signature: str | None,
    body_bytes: bytes,
    *,
    now_epoch: float | None = None,
    max_skew_seconds: int = REPLAY_WINDOW_SECONDS,
) -> bool:
    if not timestamp or not signature:
        return False
    try:
        ts_val = float(timestamp)
    except ValueError:
        return False
    current = time.time() if now_epoch is None else now_epoch
    if abs(current - ts_val) > max_skew_seconds:
        return False
    expected = compute_hmac_signature(token, timestamp, body_bytes)
    return hmac.compare_digest(expected, signature.strip().lower())


def execute_bridge_mission(
    *,
    payload: dict[str, Any],
    opencode_client: OpenCodeBrainClient,
    ledger: MissionLedger,
) -> dict[str, Any]:
    """Executa uma missao validada via OpenCode com idempotencia estrita no MissionLedger."""
    clean = validate_mission_request(payload)
    mission_id = clean["mission_id"]
    mode = clean["mode"]
    prompt = clean["prompt"]
    session_id = clean["session_id"] or None

    payload_sha = ledger.compute_payload_sha256(mode, prompt)
    existing = ledger.get_mission(mission_id)
    if existing is not None:
        if existing.get("payload_sha256") != payload_sha:
            raise BridgeError(
                "idempotency_conflict",
                f"mission_id={mission_id!r} ja registrado com payload diferente.",
                status_code=409,
            )
        return {"ok": True, "deduplicated": True, "mission": existing}

    try:
        resp = opencode_client.send_message(message=prompt, mode=mode, session_id=session_id)
    except OpenCodeBrainError as exc:
        raise BridgeError(exc.error_code, str(exc), status_code=exc.status_code) from exc

    recorded = ledger.record_mission_result(
        mission_id=mission_id,
        mode=mode,
        prompt=prompt,
        response=resp,
    )
    return {
        "ok": True,
        "deduplicated": bool(recorded.get("deduplicated")),
        "mission": recorded.get("entry"),
    }


def _resolve_bridge_token(explicit_token: str | None) -> tuple[str, bool]:
    """Le token da env var EDA_BRIDGE_TOKEN ou gera efemero em memoria (nunca grava em disco)."""
    candidate = (explicit_token if explicit_token is not None else os.environ.get("EDA_BRIDGE_TOKEN", "")).strip()
    if candidate:
        if len(candidate) < MIN_TOKEN_LENGTH:
            raise BridgeError(
                "weak_bridge_token",
                f"EDA_BRIDGE_TOKEN deve ter pelo menos {MIN_TOKEN_LENGTH} caracteres.",
                status_code=400,
            )
        return candidate, False
    return secrets.token_urlsafe(32), True


def create_bridge_http_server(
    *,
    opencode_client: OpenCodeBrainClient,
    state_root: str | Path,
    host: str = "127.0.0.1",
    port: int = DEFAULT_BRIDGE_PORT,
    auth_token: str | None = None,
    require_hmac_signature: bool = False,
) -> tuple[ThreadingHTTPServer, dict[str, Any]]:
    """Cria servidor HTTP privado da ponte (loopback 127.0.0.1 apenas por padrao)."""
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise BridgeError(
            "insecure_bind_host",
            "BridgeHTTPServer aceita bind apenas em loopback (127.0.0.1/::1/localhost); "
            "para acesso remoto use proxy HTTPS privado autenticado.",
            status_code=400,
        )
    token, is_ephemeral = _resolve_bridge_token(auth_token)
    ledger = MissionLedger(state_root)

    class _BridgeHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def _send_json(self, status_code: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)

        def _authenticate(self, body_bytes: bytes = b"", *, check_hmac: bool = False) -> bool:
            auth_header = (self.headers.get("Authorization") or "").strip()
            if not auth_header.startswith("Bearer "):
                self._send_json(401, {"ok": False, "error": "unauthorized", "detail": "Bearer token obrigatorio."})
                return False
            supplied = auth_header[7:].strip()
            if not hmac.compare_digest(supplied, token):
                self._send_json(403, {"ok": False, "error": "forbidden", "detail": "Token invalido."})
                return False
            if check_hmac and require_hmac_signature:
                ts = self.headers.get("X-EDA-Timestamp")
                sig = self.headers.get("X-EDA-Signature")
                if not verify_hmac_signature(token, ts, sig, body_bytes):
                    self._send_json(
                        403,
                        {"ok": False, "error": "invalid_signature", "detail": "Assinatura HMAC ausente, expirada ou invalida."},
                    )
                    return False
            return True

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            if not self._authenticate(check_hmac=False):
                return
            if path == "/v1/health":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "bridge": "eda-private-brain-bridge",
                        "allowed_modes": sorted(BRIDGE_ALLOWED_MODES),
                        "hmac_required": require_hmac_signature,
                        "missions_count": len(ledger.list_missions()),
                    },
                )
                return
            if path == "/v1/missions":
                self._send_json(200, {"ok": True, "missions": ledger.list_missions()})
                return
            if path.startswith("/v1/missions/"):
                mid = path[len("/v1/missions/") :]
                entry = ledger.get_mission(mid)
                if entry is None:
                    self._send_json(404, {"ok": False, "error": "not_found"})
                    return
                self._send_json(200, {"ok": True, "mission": entry})
                return
            self._send_json(404, {"ok": False, "error": "not_found"})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path.rstrip("/") != "/v1/missions":
                self._send_json(404, {"ok": False, "error": "not_found"})
                return
            try:
                content_len = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                self._send_json(400, {"ok": False, "error": "invalid_content_length"})
                return
            if content_len <= 0 or content_len > MAX_REQUEST_BYTES:
                self._send_json(413, {"ok": False, "error": "payload_too_large"})
                return
            raw_body = self.rfile.read(content_len)
            if not self._authenticate(raw_body, check_hmac=True):
                return
            try:
                data = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(400, {"ok": False, "error": "invalid_json"})
                return
            try:
                result = execute_bridge_mission(payload=data, opencode_client=opencode_client, ledger=ledger)
                self._send_json(200 if result.get("deduplicated") else 201, result)
            except BridgeError as exc:
                self._send_json(exc.status_code, {"ok": False, "error": exc.code, "detail": str(exc)})

    server = ThreadingHTTPServer((host, port), _BridgeHandler)
    bound_host, bound_port = server.server_address
    meta = {
        "base_url": f"http://{bound_host}:{bound_port}",
        "host": bound_host,
        "port": bound_port,
        "ephemeral_token": is_ephemeral,
        "hmac_required": require_hmac_signature,
        "token_in_memory_only": True,
        "_token": token,
    }
    return server, meta


class BridgeClient:
    """Cliente autenticado para enviar missoes da Gemini para a ponte privada do cerebro."""

    def __init__(
        self,
        *,
        base_url: str,
        auth_token: str,
        allow_non_loopback_https: bool = False,
        sign_requests: bool = False,
        timeout_seconds: float = 180.0,
    ) -> None:
        self.base_url = validate_service_url(
            base_url,
            service_name="BrainBridge",
            allow_non_loopback=allow_non_loopback_https,
        )
        token = (auth_token or "").strip()
        if len(token) < MIN_TOKEN_LENGTH:
            raise BridgeError("weak_bridge_token", f"Token deve ter >= {MIN_TOKEN_LENGTH} caracteres.")
        self._token = token
        self.sign_requests = sign_requests
        self.timeout_seconds = float(timeout_seconds)

    def _headers(self, body_bytes: bytes = b"") -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {self._token}",
        }
        if body_bytes:
            headers["Content-Type"] = "application/json"
        if self.sign_requests:
            ts = str(round(time.time(), 3))
            headers["X-EDA-Timestamp"] = ts
            headers["X-EDA-Signature"] = compute_hmac_signature(self._token, ts, body_bytes)
        return headers

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        body_bytes = b""
        if payload is not None:
            body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = Request(
            f"{self.base_url}{path}",
            data=body_bytes if payload is not None else None,
            headers=self._headers(body_bytes),
            method=method,
        )
        opener = build_opener(_NoRedirectHandler())
        try:
            with opener.open(req, timeout=self.timeout_seconds) as resp:
                raw = resp.read(MAX_REQUEST_BYTES * 4)
                return int(getattr(resp, "status", 200)), json.loads(raw.decode("utf-8"))
        except HTTPError as exc:
            raw = exc.read(MAX_REQUEST_BYTES)
            try:
                parsed = json.loads(raw.decode("utf-8", errors="replace")) if raw else {}
            except json.JSONDecodeError:
                parsed = {"ok": False, "error": f"http_{exc.code}"}
            return int(exc.code), parsed
        except (URLError, OSError, json.JSONDecodeError) as exc:
            raise BridgeError("bridge_unreachable", f"Falha ao contatar ponte privada: {exc}", status_code=503) from exc

    def health(self) -> tuple[int, dict[str, Any]]:
        return self._request("GET", "/v1/health")

    def submit_mission(
        self,
        *,
        mission_id: str,
        mode: str,
        prompt: str,
        session_id: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        payload: dict[str, Any] = {
            "mission_id": mission_id,
            "mode": mode,
            "prompt": prompt,
        }
        if session_id:
            payload["session_id"] = session_id
        validate_mission_request(payload)
        return self._request("POST", "/v1/missions", payload=payload)

    def get_mission(self, mission_id: str) -> tuple[int, dict[str, Any]]:
        safe_id = quote(mission_id.strip(), safe="")
        return self._request("GET", f"/v1/missions/{safe_id}")


class FileMissionQueue:
    """Fila privada assincrona (inbox/outbox JSONL) para Kaggle sem exposicao de porta."""

    def __init__(self, state_root: str | Path) -> None:
        dirs = ensure_state_dirs(state_root)
        self.inbox_path = dirs["missions"] / "inbox.jsonl"
        self.outbox_path = dirs["missions"] / "outbox.jsonl"
        self.ledger = MissionLedger(state_root)

    def enqueue(
        self,
        *,
        mission_id: str,
        mode: str,
        prompt: str,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"mission_id": mission_id, "mode": mode, "prompt": prompt}
        if session_id:
            payload["session_id"] = session_id
        clean = validate_mission_request(payload)
        record = {
            **clean,
            "payload_sha256": self.ledger.compute_payload_sha256(clean["mode"], clean["prompt"]),
            "enqueued_at_unix": round(time.time(), 3),
        }
        self.inbox_path.parent.mkdir(parents=True, exist_ok=True)
        with self.inbox_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record

    def process_inbox(self, opencode_client: OpenCodeBrainClient) -> dict[str, Any]:
        """Processa missoes pendentes da fila privada com idempotencia e redacao de segredos."""
        if not self.inbox_path.is_file():
            return {"processed": 0, "deduplicated": 0, "errors": 0, "results": []}

        processed = 0
        deduplicated = 0
        errors = 0
        results: list[dict[str, Any]] = []

        for line in self.inbox_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
                res = execute_bridge_mission(payload=payload, opencode_client=opencode_client, ledger=self.ledger)
                if res.get("deduplicated"):
                    deduplicated += 1
                    entry = {"status": "ok", "deduplicated": True, "mission": res.get("mission")}
                else:
                    processed += 1
                    entry = {"status": "ok", "deduplicated": False, "mission": res.get("mission")}
                    with self.outbox_path.open("a", encoding="utf-8") as fh:
                        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            except (json.JSONDecodeError, BridgeError) as exc:
                errors += 1
                entry = {"status": "error", "error": redact_text(str(exc))[:240]}
                with self.outbox_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            results.append(entry)

        return {
            "processed": processed,
            "deduplicated": deduplicated,
            "errors": errors,
            "results": results,
        }
