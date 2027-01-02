"""Cliente REST real para OpenCode v2.7.0+ (validado contra binario real).

Diferencas reais descobertas na REV25 contra OpenCode v2.7.0:
- GET /global/health agora retorna a pagina HTML da UI (nao JSON!).
  Endpoint real de saude/versao: GET /api/info (JSON com version, pid, urls).
- POST /session retorna HTTP 405.
  Endpoint real: POST /api/session -> {"data": {"id": "ses_..."}}.
- POST /session/{id}/message retorna HTTP 404.
  Endpoints reais:
    1) POST /api/session/{id}/prompt com {"text": "..."}
    2) GET  /api/session/{id}/message -> {"data": [...]}
- Configuracao efetiva pode ser auditada em runtime via GET /api/config.
- Autenticacao HTTP: Basic base64("opencode:<OPENCODE_SERVER_PASSWORD>").
"""
from __future__ import annotations

import base64
import json
import os
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

from brain.opencode_bridge import (
    ALLOWED_MODES,
    DEFAULT_FALLBACK_MODEL,
    DEFAULT_OPENCODE_URL,
    DEFAULT_TARGET_MODEL,
    OpenCodeBrainError,
    _MODE_PREFIXES,
    _classify_ollama_qwen_model,
    redact_text,
    validate_service_url,
)

_MAX_RESPONSE_BYTES = 1_048_576
_MAX_MESSAGE_CHARS = 4_000
_TOOL_CONTENT_TYPES = frozenset({"tool", "tool_use", "tool_call", "tool-invocation", "tool-result", "tool_result"})


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


def _v2_http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout_seconds: float = 15.0,
) -> tuple[int, Any]:
    req_headers: dict[str, str] = {"Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    data: bytes | None = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req_headers["Content-Type"] = "application/json"

    opener = build_opener(_NoRedirectHandler())
    req = Request(url, data=data, headers=req_headers, method=method)
    try:
        with opener.open(req, timeout=timeout_seconds) as resp:
            status = int(getattr(resp, "status", 200))
            ct = str(resp.headers.get("Content-Type") or "").lower()
            raw = resp.read(_MAX_RESPONSE_BYTES + 1)
            if len(raw) > _MAX_RESPONSE_BYTES:
                raise OpenCodeBrainError("response_too_large", "Resposta excedeu limite seguro.", status_code=502)
            if "text/html" in ct:
                raise OpenCodeBrainError(
                    "invalid_response",
                    f"Endpoint '{url}' retornou HTML em vez de JSON (possivel incompatibilidade v1/v2).",
                    status_code=502,
                )
            if not raw:
                return status, {}
            return status, json.loads(raw.decode("utf-8", errors="replace"))
    except OpenCodeBrainError:
        raise
    except HTTPError as exc:
        if 300 <= exc.code < 400:
            raise OpenCodeBrainError("redirect_blocked", f"Redirect HTTP {exc.code} bloqueado.", status_code=502) from exc
        if exc.code in (401, 403):
            raise OpenCodeBrainError("unauthorized", f"Autenticacao recusada (HTTP {exc.code}).", status_code=exc.code) from exc
        detail = ""
        try:
            err_raw = exc.read(1024).decode("utf-8", errors="replace")
            detail = redact_text(err_raw)[:180]
        except Exception:
            pass
        raise OpenCodeBrainError("http_error", f"HTTP {exc.code}: {detail}".strip(": "), status_code=502) from exc
    except TimeoutError as exc:
        raise OpenCodeBrainError("timeout", "Tempo esgotado ao aguardar OpenCode v2.", status_code=504) from exc
    except json.JSONDecodeError as exc:
        raise OpenCodeBrainError("invalid_response", "OpenCode v2 retornou JSON invalido.", status_code=502) from exc
    except (URLError, OSError) as exc:
        raise OpenCodeBrainError("opencode_offline", f"OpenCode v2 indisponivel: {redact_text(str(exc))}", status_code=503) from exc


class OpenCodeV2Client:
    """Cliente compativel com o contrato real do OpenCode v2.7.0 (/api/*)."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        password: str | None = None,
        username: str = "opencode",
        expected_model: str | None = None,
        timeout_seconds: float = 180.0,
        poll_interval_seconds: float = 0.4,
    ) -> None:
        raw_url = base_url if base_url is not None else (os.environ.get("OPENCODE_SERVER_URL") or DEFAULT_OPENCODE_URL)
        allow_remote = os.environ.get("OPENCODE_ALLOW_REMOTE", "").strip() == "1"
        self.base_url = validate_service_url(raw_url, service_name="OpenCode(v2)", allow_non_loopback=allow_remote)
        self._password = (password if password is not None else os.environ.get("OPENCODE_SERVER_PASSWORD", "")).strip()
        self._username = (username or "opencode").strip() or "opencode"
        self.expected_model = (expected_model or "").strip() or None
        self.timeout_seconds = float(timeout_seconds)
        self.poll_interval_seconds = float(poll_interval_seconds)

    @staticmethod
    def _is_assistant_message_finished(msg: dict[str, Any]) -> bool:
        finish = msg.get("finish")
        if isinstance(finish, str) and finish.strip().lower() not in ("", "pending", "in-progress", "running", "streaming"):
            return True
        time_obj = msg.get("time")
        if isinstance(time_obj, dict) and time_obj.get("completed"):
            return True
        status = str(msg.get("status") or "").strip().lower()
        if status in ("completed", "done", "finished", "stop", "stopped", "error", "aborted", "cancelled"):
            return True
        return False

    def _auth_headers(self) -> dict[str, str]:
        if not self._password:
            return {}
        encoded = base64.b64encode(f"{self._username}:{self._password}".encode("utf-8")).decode("ascii")
        return {"Authorization": f"Basic {encoded}"}

    def check_health(self, *, timeout_seconds: float = 5.0) -> dict[str, Any]:
        try:
            _st, data = _v2_http_json(
                f"{self.base_url}/api/info",
                method="GET",
                headers=self._auth_headers(),
                timeout_seconds=timeout_seconds,
            )
            version = str(data.get("version") or "") if isinstance(data, dict) else ""
            healthy = bool(isinstance(data, dict) and version)
            return {
                "url": self.base_url,
                "api_generation": "v2",
                "reachable": True,
                "healthy": healthy,
                "version": version or None,
                "pid": data.get("pid") if isinstance(data, dict) else None,
                "auth_configured": bool(self._password),
                "error_code": None if healthy else "opencode_unhealthy",
            }
        except OpenCodeBrainError as exc:
            return {
                "url": self.base_url,
                "api_generation": "v2",
                "reachable": False,
                "healthy": False,
                "version": None,
                "auth_configured": bool(self._password),
                "error_code": exc.error_code,
                "detail": str(exc),
            }

    def get_config_audit(self) -> dict[str, Any]:
        """Audita fontes de configuracao e permissoes efetivas carregadas pelo OpenCode v2."""
        _st, docs = _v2_http_json(
            f"{self.base_url}/api/config",
            method="GET",
            headers=self._auth_headers(),
            timeout_seconds=10.0,
        )
        items = docs if isinstance(docs, list) else []
        sources: list[str] = []
        ask_rules: list[dict[str, Any]] = []
        repo_override_detected = False
        for entry in items:
            if not isinstance(entry, dict):
                continue
            path_str = str(entry.get("path") or "")
            if path_str:
                sources.append(path_str)
                if path_str.endswith("/opencode.json") or path_str == "opencode.json":
                    repo_override_detected = True
            info = entry.get("info") if isinstance(entry.get("info"), dict) else {}
            for perm in info.get("permissions") or []:
                if isinstance(perm, dict) and perm.get("effect") == "ask":
                    ask_rules.append({"action": perm.get("action"), "resource": perm.get("resource")})
        return {
            "ok": (not repo_override_detected and not ask_rules),
            "sources": sources,
            "repo_opencode_json_override": repo_override_detected,
            "ask_rules_count": len(ask_rules),
            "ask_rules": ask_rules[:20],
        }

    def list_mcp_servers(self) -> list[dict[str, Any]]:
        _st, data = _v2_http_json(
            f"{self.base_url}/api/mcp",
            method="GET",
            headers=self._auth_headers(),
            timeout_seconds=10.0,
        )
        raw = data.get("data") if isinstance(data, dict) else []
        return [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []

    def create_session(self, title: str = "Conversa Fundador — EDA") -> str:
        _st, data = _v2_http_json(
            f"{self.base_url}/api/session",
            method="POST",
            payload={"title": title[:120]},
            headers=self._auth_headers(),
            timeout_seconds=15.0,
        )
        session_obj = data.get("data") if isinstance(data, dict) and isinstance(data.get("data"), dict) else data
        sid = session_obj.get("id") if isinstance(session_obj, dict) else None
        if not isinstance(sid, str) or not sid.strip():
            raise OpenCodeBrainError("invalid_response", "OpenCode v2 nao retornou session id valido.", status_code=502)
        return sid.strip()

    def _get_messages(self, session_id: str) -> list[dict[str, Any]]:
        safe_sid = quote(session_id, safe="")
        _st, data = _v2_http_json(
            f"{self.base_url}/api/session/{safe_sid}/message",
            method="GET",
            headers=self._auth_headers(),
            timeout_seconds=15.0,
        )
        raw = data.get("data") if isinstance(data, dict) else []
        return [m for m in raw if isinstance(m, dict)] if isinstance(raw, list) else []

    def send_message(
        self,
        *,
        message: str,
        mode: str = "conversation",
        session_id: str | None = None,
    ) -> dict[str, Any]:
        if mode not in ALLOWED_MODES:
            raise OpenCodeBrainError(
                "invalid_mode",
                f"Modo invalido: '{mode}'. Use conversation, planning ou execution_proposal.",
                status_code=400,
            )
        text = (message or "").strip()
        if not text:
            raise OpenCodeBrainError("empty_message", "Mensagem nao pode estar vazia.", status_code=400)
        if len(text) > _MAX_MESSAGE_CHARS:
            raise OpenCodeBrainError("message_too_long", f"Mensagem excede {_MAX_MESSAGE_CHARS} caracteres.", status_code=400)

        active_session = session_id.strip() if (isinstance(session_id, str) and session_id.strip()) else self.create_session()
        safe_sid = quote(active_session, safe="")
        seen_ids: set[str] = set()
        if session_id:
            try:
                seen_ids = {str(m.get("id")) for m in self._get_messages(active_session) if m.get("id")}
            except OpenCodeBrainError:
                seen_ids = set()

        started = time.monotonic()
        composed = _MODE_PREFIXES[mode] + text
        _st, prompt_resp = _v2_http_json(
            f"{self.base_url}/api/session/{safe_sid}/prompt",
            method="POST",
            payload={"text": composed},
            headers=self._auth_headers(),
            timeout_seconds=min(self.timeout_seconds, 20.0),
        )
        if isinstance(prompt_resp, dict) and isinstance(prompt_resp.get("data"), dict):
            user_msg_id = prompt_resp["data"].get("id")
            if isinstance(user_msg_id, str):
                seen_ids.add(user_msg_id)

        deadline = time.monotonic() + self.timeout_seconds
        last_retry_error: str | None = None
        while time.monotonic() < deadline:
            msgs = self._get_messages(active_session)
            for msg in msgs:
                if msg.get("type") != "assistant":
                    continue
                mid = str(msg.get("id") or "")
                if mid and mid in seen_ids:
                    continue
                retry = msg.get("retry")
                if isinstance(retry, dict) and isinstance(retry.get("error"), dict):
                    err = retry["error"]
                    last_retry_error = f"{err.get('type')}: {redact_text(str(err.get('message') or ''))}"[:240]
                    if int(retry.get("attempt") or 0) >= 3 and not msg.get("content"):
                        raise OpenCodeBrainError(
                            "opencode_provider_error",
                            f"Falha do provedor no OpenCode v2: {last_retry_error}",
                            status_code=502,
                        )
                content = msg.get("content")
                if isinstance(content, list) and content:
                    texts: list[str] = []
                    tool_names: list[str] = []
                    for part in content:
                        if not isinstance(part, dict):
                            continue
                        ptype = str(part.get("type") or "").strip().lower()
                        if ptype == "text" and isinstance(part.get("text"), str) and part["text"].strip():
                            texts.append(part["text"].strip())
                        elif ptype in _TOOL_CONTENT_TYPES:
                            tool_names.append(redact_text(str(part.get("tool") or part.get("name") or ptype))[:48])
                    if texts and self._is_assistant_message_finished(msg):
                        latency_ms = round((time.monotonic() - started) * 1000.0, 1)
                        model_obj = msg.get("model") if isinstance(msg.get("model"), dict) else {}
                        provider_reported = redact_text(str(model_obj.get("providerID") or ""))[:80] or None
                        model_reported = redact_text(str(model_obj.get("id") or ""))[:120] or None
                        expected_target = self.expected_model or os.environ.get("OLLAMA_MODEL") or DEFAULT_TARGET_MODEL
                        model_verified, model_check_outcome = _classify_ollama_qwen_model(
                            provider_reported,
                            model_reported,
                            target_model=expected_target,
                            fallback_model=DEFAULT_FALLBACK_MODEL,
                        )
                        time_obj = msg.get("time") if isinstance(msg.get("time"), dict) else {}
                        return {
                            "ok": True,
                            "source": "opencode_v2_live",
                            "session_id": active_session,
                            "message_id": mid or None,
                            "mode": mode,
                            "reply": redact_text("\n".join(texts)),
                            "latency_ms": latency_ms,
                            "opencode_reply_verified": True,
                            "provider_reported": provider_reported,
                            "model_reported": model_reported,
                            "model_verified": model_verified,
                            "model_check_outcome": model_check_outcome,
                            "verification_status": "verified_end_to_end_qwen" if model_verified else "opencode_responded_model_unverified",
                            "tool_calls_detected": bool(tool_names),
                            "tool_call_names": tool_names[:12],
                            "executed_actions": bool(tool_names),
                            "tokens": msg.get("tokens") if isinstance(msg.get("tokens"), dict) else None,
                            "finish": msg.get("finish"),
                            "time_completed": time_obj.get("completed"),
                        }
            time.sleep(self.poll_interval_seconds)

        detail = last_retry_error or "nenhuma resposta concluida do assistente dentro do tempo limite."
        raise OpenCodeBrainError("timeout", f"OpenCode v2 nao concluiu resposta: {detail}", status_code=504)
