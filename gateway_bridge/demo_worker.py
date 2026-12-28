"""Executor episódico demonstrativo (inofensivo) reutilizando os componentes reais do Kaggle Worker.

Fluxo executado:
1. `GatewayClient.claim()` (HTTPS, TLS verificado, Bearer `worker_token`).
2. Defesa em profundidade: recusa qualquer tarefa que não seja `demo_noop`.
3. Executa `EpisodicWorkerRunner.run_task()` com backend demonstrativo sem ações mutáveis,
   PNG 1x1 válido, `AgentS3SessionAdapter` (retorna apenas `DONE`) e `CheckpointStore` atômico.
4. Reporta `heartbeat` e `complete` pelo próprio Gateway HTTPS (zero acesso direto a banco).
"""

from __future__ import annotations

import json
import ssl
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from kaggle_worker.agent_s3_adapter import AgentS3SessionAdapter
from kaggle_worker.allowlist_executor import ActionBackend
from kaggle_worker.checkpoint import CheckpointStore
from kaggle_worker.config import OFFICIAL_GATEWAY_ENDPOINTS, load_allowlist_policy
from kaggle_worker.gateway_client import GatewayClient, GatewayConfig, LeaseIdentity
from kaggle_worker.safety import redact_text
from kaggle_worker.secrets_loader import SecretHandle
from kaggle_worker.worker_runner import EpisodicWorkerRunner, TaskLease, WorkerOutcome

from .protocol import DEMO_ALLOWED_DOMAINS, DEMO_TASK_KIND

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_POLICY_PATH = _REPO_ROOT / "kaggle_worker" / "config" / "allowlist.policy.json"

# PNG 1x1 transparente válido (IHDR + IDAT + IEND) gerado estaticamente para validação local.
DEMO_PNG_1X1_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4"
    b"\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


class _DemoReadOnlyBackend(ActionBackend):
    """Backend inofensivo: não abre browser, não clica, não navega e não toca rede externa."""

    def screenshot(self) -> str:
        return "demo_1x1.png"

    def click(self, x: int, y: int) -> None:  # pragma: no cover - nunca chamado no fluxo demo_noop
        raise RuntimeError("Ações mutáveis são proibidas no modo demonstrativo.")

    def double_click(self, x: int, y: int) -> None:  # pragma: no cover
        raise RuntimeError("Ações mutáveis são proibidas no modo demonstrativo.")

    def scroll(self, direction: str, amount: int) -> None:  # pragma: no cover
        raise RuntimeError("Ações mutáveis são proibidas no modo demonstrativo.")

    def press_key(self, key: str) -> None:  # pragma: no cover
        raise RuntimeError("Ações mutáveis são proibidas no modo demonstrativo.")

    def type_text(self, text: str, field_id: str) -> None:  # pragma: no cover
        raise RuntimeError("Ações mutáveis são proibidas no modo demonstrativo.")

    def wait(self, seconds: float) -> None:  # pragma: no cover
        return None


class _DemoDoneClient:
    """Stub seguro do Agent S3 que apenas sinaliza DONE sem efeitos externos."""

    def reset(self) -> None:
        return None

    def predict(self, instruction: str, observation: dict[str, Any]):
        return ({"mode": "demo_noop", "has_screenshot": bool(observation.get("screenshot"))}, ["DONE"])


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


def probe_gateway_healthz(
    gateway_base_url: str,
    *,
    ssl_context: ssl.SSLContext | None = None,
    timeout_seconds: int = 10,
) -> dict[str, Any]:
    """Verifica HTTPS, certificado TLS e identidade do Gateway em GET /healthz antes de iniciar o Worker.

    Não envia credenciais, não segue redirects e nunca desativa verificação de certificado TLS.
    """
    raw_url = str(gateway_base_url or "").strip()
    parsed = urlparse(raw_url)
    if (
        not raw_url
        or parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or "postgres" in raw_url.lower()
    ):
        return {
            "ok": False,
            "verify_tls": True,
            "status_code": None,
            "host": parsed.hostname,
            "service": None,
            "error_code": "invalid_url",
            "reason": "KW_GATEWAY_BASE_URL deve ser uma URL HTTPS limpa (sem credenciais, query ou fragmento).",
            "elapsed_ms": 0,
        }

    if ssl_context is not None and ssl_context.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError("ssl_context deve manter verify_mode=CERT_REQUIRED.")

    normalized = raw_url.rstrip("/")
    health_url = f"{normalized}/healthz"
    ctx = ssl_context if ssl_context is not None else ssl.create_default_context()
    opener = build_opener(_NoRedirectHandler(), HTTPSHandler(context=ctx))
    req = Request(health_url, headers={"Accept": "application/json"}, method="GET")
    t0 = time.monotonic()

    try:
        with opener.open(req, timeout=timeout_seconds) as resp:
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            status = int(getattr(resp, "status", 200))
            content_type = str(resp.headers.get("Content-Type", "")) if getattr(resp, "headers", None) else ""
            media_type = content_type.split(";", 1)[0].strip().lower()
            if media_type != "application/json" and not media_type.endswith("+json"):
                return {
                    "ok": False,
                    "verify_tls": True,
                    "status_code": status,
                    "host": parsed.hostname,
                    "service": None,
                    "error_code": "unexpected_response",
                    "reason": "Resposta de /healthz não é JSON (verifique se a URL do túnel mudou).",
                    "elapsed_ms": elapsed_ms,
                }
            raw_body = resp.read(65_536).decode("utf-8", errors="replace")
            try:
                data = json.loads(raw_body) if raw_body else {}
            except json.JSONDecodeError:
                return {
                    "ok": False,
                    "verify_tls": True,
                    "status_code": status,
                    "host": parsed.hostname,
                    "service": None,
                    "error_code": "unexpected_response",
                    "reason": "JSON inválido recebido de /healthz.",
                    "elapsed_ms": elapsed_ms,
                }
            if not isinstance(data, dict) or data.get("status") != "ok" or data.get("service") != "eda-gateway-minimal":
                return {
                    "ok": False,
                    "verify_tls": True,
                    "status_code": status,
                    "host": parsed.hostname,
                    "service": data.get("service") if isinstance(data, dict) else None,
                    "error_code": "unexpected_response",
                    "reason": "Serviço respondendo em /healthz não corresponde ao Gateway EDA esperado.",
                    "elapsed_ms": elapsed_ms,
                }
            return {
                "ok": True,
                "verify_tls": True,
                "status_code": status,
                "host": parsed.hostname,
                "service": str(data["service"]),
                "error_code": None,
                "reason": "Gateway HTTPS verificado com TLS válido.",
                "elapsed_ms": elapsed_ms,
            }
    except HTTPError as exc:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        if 300 <= exc.code < 400:
            return {
                "ok": False,
                "verify_tls": True,
                "status_code": int(exc.code),
                "host": parsed.hostname,
                "service": None,
                "error_code": "redirect_blocked",
                "reason": f"Redirecionamento HTTP {exc.code} bloqueado por segurança.",
                "elapsed_ms": elapsed_ms,
            }
        return {
            "ok": False,
            "verify_tls": True,
            "status_code": int(exc.code),
            "host": parsed.hostname,
            "service": None,
            "error_code": "tunnel_unreachable_or_url_changed",
            "reason": f"Gateway respondeu HTTP {exc.code}; confirme se o túnel Cloudflare está ativo e a URL não mudou.",
            "elapsed_ms": elapsed_ms,
        }
    except ssl.SSLError as exc:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        return {
            "ok": False,
            "verify_tls": True,
            "status_code": None,
            "host": parsed.hostname,
            "service": None,
            "error_code": "tls_verification_failed",
            "reason": f"Falha na validação TLS do certificado: {redact_text(type(exc).__name__)}.",
            "elapsed_ms": elapsed_ms,
        }
    except (URLError, TimeoutError, OSError) as exc:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        reason_obj = getattr(exc, "reason", None)
        if isinstance(reason_obj, ssl.SSLError):
            return {
                "ok": False,
                "verify_tls": True,
                "status_code": None,
                "host": parsed.hostname,
                "service": None,
                "error_code": "tls_verification_failed",
                "reason": f"Falha na validação TLS do certificado: {redact_text(type(reason_obj).__name__)}.",
                "elapsed_ms": elapsed_ms,
            }
        return {
            "ok": False,
            "verify_tls": True,
            "status_code": None,
            "host": parsed.hostname,
            "service": None,
            "error_code": "tunnel_unreachable_or_url_changed",
            "reason": f"Não foi possível conectar ao Gateway ({redact_text(type(exc).__name__)}); verifique se o túnel está aberto.",
            "elapsed_ms": elapsed_ms,
        }


def run_single_demo_cycle(
    *,
    gateway_base_url: str,
    worker_id: str,
    worker_token_handle: SecretHandle,
    checkpoint_dir: str | Path,
    claim_idempotency_key: str,
    ssl_context: ssl.SSLContext | None = None,
    timeout_seconds: int = 15,
    policy_path: str | Path | None = None,
) -> WorkerOutcome | None:
    """Executa um único ciclo `claim -> heartbeat -> DONE -> checkpoint -> complete`."""
    gateway = GatewayClient(
        GatewayConfig(
            base_url=gateway_base_url,
            worker_id=worker_id,
            endpoints=dict(OFFICIAL_GATEWAY_ENDPOINTS),
            request_timeout_seconds=timeout_seconds,
            max_retries=2,
            retry_backoff_seconds=0.1,
        ),
        token_handle=worker_token_handle,
        dry_run=False,
        ssl_context=ssl_context,
    )

    claim_resp = gateway.claim(
        capabilities={"mode": "demo_noop", "direct_db_access": False},
        idempotency_key=claim_idempotency_key,
    )
    if not claim_resp.get("accepted") or not claim_resp.get("task"):
        return None

    task = claim_resp["task"]
    lease_raw = claim_resp["lease"]
    identity = LeaseIdentity(
        task_id=str(lease_raw["task_id"]),
        workflow_id=str(lease_raw["workflow_id"]),
        idempotency_key=str(lease_raw["idempotency_key"]),
        attempt=int(lease_raw["attempt"]),
        lease_id=str(lease_raw["lease_id"]),
        lease_generation=int(lease_raw["lease_generation"]),
    )

    # Defesa em profundidade no Worker: recusa tarefas fora do escopo demonstrativo.
    if task.get("task_kind") != DEMO_TASK_KIND:
        reason = f"Worker em modo demo recusou task_kind={task.get('task_kind')!r}."
        gateway.fail(identity, reason=reason, classification="unauthorized_task_kind")
        raise ValueError(reason)

    domains = [str(d).lower() for d in task.get("allowed_domains", [])]
    if not domains or any(d not in DEMO_ALLOWED_DOMAINS for d in domains):
        reason = "Worker em modo demo recusou domínio fora da allowlist demonstrativa."
        gateway.fail(identity, reason=reason, classification="domain_not_allowed")
        raise ValueError(reason)

    task_lease = TaskLease(
        identity=identity,
        instruction=str(task["instruction"]),
        allowed_domains=domains,
        allowed_field_ids=[],
        allow_double_click=False,
        max_steps=min(int(task.get("max_steps", 1)), 5),
        max_duration_seconds=min(int(task.get("max_duration_seconds", 30)), 60),
    )

    policy = load_allowlist_policy(policy_path or _DEFAULT_POLICY_PATH)
    ckpt_path = Path(checkpoint_dir)
    checkpoint_store = CheckpointStore(ckpt_path, ckpt_path / "artifacts")
    runner = EpisodicWorkerRunner(
        policy=policy,
        checkpoint_store=checkpoint_store,
        gateway=gateway,
        max_consecutive_failures=2,
    )
    adapter = AgentS3SessionAdapter(
        _DemoDoneClient(),
        engine_params={
            "mode": "demo_noop",
            "safety_flags": {
                "enable_local_env": False,
                "execute_model_code": False,
                "env": None,
            },
        },
        enable_local_env=False,
        execute_model_code=False,
    )
    return runner.run_task(
        task_lease,
        backend=_DemoReadOnlyBackend(),
        snapshot_provider=lambda: {
            "url": f"https://{domains[0]}/",
            "title": "Demo Safe Page",
            "visible_text_sample": "Demonstracao inofensiva sem acoes externas.",
            "has_password_input": False,
        },
        agent_adapter=adapter,
        screenshot_bytes_provider=lambda: DEMO_PNG_1X1_BYTES,
    )
