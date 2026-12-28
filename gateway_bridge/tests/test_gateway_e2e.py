"""Testes ponta a ponta (HTTPS/TLS real em 127.0.0.1) do fluxo OpenCode <-> Gateway <-> Worker.

Gera certificado autoassinado efêmero em TemporaryDirectory via `/usr/bin/openssl`
apenas durante os testes (nenhuma chave ou certificado fixo no repositório).
Nenhuma rede externa, nenhum PostgreSQL, nenhum segredo real e nenhuma ação comercial.
"""

from __future__ import annotations

import ast
import io
import json
import os
import secrets
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from gateway_bridge.demo_worker import run_single_demo_cycle  # noqa: E402
from gateway_bridge.opencode_client import OpenCodeGatewayClient, OpenCodeGatewayError  # noqa: E402
from gateway_bridge.protocol import OFFICIAL_GATEWAY_ENDPOINTS  # noqa: E402
from gateway_bridge.server import GatewayServerConfig, create_gateway_server  # noqa: E402
from gateway_bridge.sqlite_store import SQLiteTaskStore  # noqa: E402
from kaggle_worker.gateway_client import (  # noqa: E402
    GatewayClient,
    GatewayConfig,
    GatewayContractError,
    LeaseIdentity,
    StaleLeaseError,
)
from kaggle_worker.secrets_loader import SecretHandle  # noqa: E402


def _generate_temp_cert(directory: Path) -> tuple[str, str]:
    cert_path = directory / "cert.pem"
    key_path = directory / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key_path),
            "-out",
            str(cert_path),
            "-days",
            "1",
            "-subj",
            "/CN=127.0.0.1",
            "-addext",
            "subjectAltName=IP:127.0.0.1,DNS:localhost",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return str(cert_path), str(key_path)


class _FakeHeaders:
    def __init__(self, content_type: str) -> None:
        self._ct = content_type

    def get(self, name: str, default: str | None = None) -> str | None:
        if name.lower() == "content-type":
            return self._ct
        return default


class _FakeResp:
    def __init__(self, body: bytes, status: int = 200, content_type: str = "application/json") -> None:
        self._body = body
        self.status = status
        self.headers = _FakeHeaders(content_type)

    def read(self, n: int = -1) -> bytes:
        return self._body if n < 0 else self._body[:n]

    def __enter__(self) -> _FakeResp:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class TestGatewayEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir_obj = tempfile.TemporaryDirectory(prefix="eda_gw_tls_test_")
        cls.tmpdir = Path(cls._tmpdir_obj.name)
        cls.certfile, cls.keyfile = _generate_temp_cert(cls.tmpdir)
        cls.client_ssl = ssl.create_default_context(cafile=cls.certfile)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmpdir_obj.cleanup()

    def _start_server(
        self,
        *,
        lease_ttl_seconds: float = 120.0,
        db_path: str | None = None,
        opencode_token: str | None = None,
        worker_token: str | None = None,
    ):
        oc_tok = opencode_token or secrets.token_urlsafe(24)
        wk_tok = worker_token or secrets.token_urlsafe(24)
        resolved_db = db_path or str(self.tmpdir / f"gw_{uuid.uuid4().hex[:10]}.sqlite3")
        cfg = GatewayServerConfig(
            host="127.0.0.1",
            port=0,
            opencode_token=oc_tok,
            worker_token=wk_tok,
            certfile=self.certfile,
            keyfile=self.keyfile,
            db_path=resolved_db,
            lease_ttl_seconds=lease_ttl_seconds,
            request_timeout_seconds=5.0,
        )
        server, store = create_gateway_server(cfg)
        _, port = server.server_address[:2]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        state = {"closed": False}

        def _stop() -> None:
            if state["closed"]:
                return
            state["closed"] = True
            server.shutdown()
            server.server_close()
            thread.join(timeout=2.0)
            if hasattr(store, "close"):
                store.close()

        self.addCleanup(_stop)
        base_url = f"https://127.0.0.1:{port}"
        return base_url, store, oc_tok, wk_tok, resolved_db, _stop

    def _raw_request(
        self,
        url: str,
        *,
        method: str = "GET",
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, object]]:
        req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
        try:
            with urllib.request.urlopen(req, context=self.client_ssl, timeout=5) as resp:
                return int(resp.status), json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return int(exc.code), json.loads(exc.read().decode("utf-8"))

    def _make_worker_client(self, base_url: str, worker_token: str, worker_id: str = "w-demo-1") -> GatewayClient:
        return GatewayClient(
            GatewayConfig(
                base_url=base_url,
                worker_id=worker_id,
                endpoints=dict(OFFICIAL_GATEWAY_ENDPOINTS),
                request_timeout_seconds=5,
                max_retries=1,
                retry_backoff_seconds=0.05,
            ),
            token_handle=SecretHandle(name="KW_GATEWAY_WORKER_TOKEN", _resolver=lambda: worker_token),
            dry_run=False,
            ssl_context=self.client_ssl,
        )

    def _valid_submission(self, idem: str = "idem-e2e-1") -> dict[str, object]:
        return {
            "workflow_id": "wf-demo-1",
            "idempotency_key": idem,
            "task_kind": "demo_noop",
            "instruction": "Executar verificacao demonstrativa inofensiva.",
            "allowed_domains": ["example.com"],
            "max_steps": 2,
            "max_duration_seconds": 30,
            "requested_by": "opencode",
        }

    def test_full_e2e_opencode_gateway_worker_flow(self) -> None:
        base_url, store, oc_tok, wk_tok, _, _ = self._start_server()
        opencode = OpenCodeGatewayClient(
            base_url=base_url,
            token_handle=SecretHandle(name="OPENCODE_GATEWAY_TOKEN", _resolver=lambda: oc_tok),
            ssl_context=self.client_ssl,
        )
        code, submitted = opencode.submit_demo_task(self._valid_submission("idem-full-1"))
        self.assertEqual(code, 201)
        self.assertTrue(submitted["accepted"])
        self.assertFalse(submitted["deduplicated"])
        task_id = submitted["task"]["task_id"]

        ckpt_dir = self.tmpdir / "ckpt_full"
        outcome = run_single_demo_cycle(
            gateway_base_url=base_url,
            worker_id="worker-demo-1",
            worker_token_handle=SecretHandle(name="KW_GATEWAY_WORKER_TOKEN", _resolver=lambda: wk_tok),
            checkpoint_dir=ckpt_dir,
            claim_idempotency_key="claim-full-1",
            ssl_context=self.client_ssl,
        )
        self.assertIsNotNone(outcome)
        assert outcome is not None
        self.assertEqual(outcome.status, "completed")
        self.assertEqual(outcome.classification, "ok")
        self.assertFalse(outcome.reused_live_session)

        status_resp = opencode.get_task_status(task_id)
        task = status_resp["task"]
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["lease_owner"], "worker-demo-1")
        self.assertEqual(task["attempt"], 1)
        self.assertEqual(task["lease_generation"], 1)
        self.assertIsNotNone(task["lease"]["lease_id"])

        audit_json = json.dumps(store.get_audit_events())
        ckpt_text = Path(outcome.checkpoint_path).read_text(encoding="utf-8")
        status_json = json.dumps(status_resp)
        for secret_val in (oc_tok, wk_tok):
            self.assertNotIn(secret_val, audit_json)
            self.assertNotIn(secret_val, ckpt_text)
            self.assertNotIn(secret_val, status_json)

        # Fila vazia: próximo claim retorna None sem erro.
        empty = run_single_demo_cycle(
            gateway_base_url=base_url,
            worker_id="worker-demo-1",
            worker_token_handle=SecretHandle(name="KW_GATEWAY_WORKER_TOKEN", _resolver=lambda: wk_tok),
            checkpoint_dir=ckpt_dir,
            claim_idempotency_key="claim-empty-1",
            ssl_context=self.client_ssl,
        )
        self.assertIsNone(empty)

    def test_idempotency_deduplication_and_conflict(self) -> None:
        base_url, _, oc_tok, _, _, _ = self._start_server()
        opencode = OpenCodeGatewayClient(
            base_url=base_url,
            token_handle=SecretHandle(name="OPENCODE_GATEWAY_TOKEN", _resolver=lambda: oc_tok),
            ssl_context=self.client_ssl,
        )
        payload = self._valid_submission("idem-dup-1")
        c1, r1 = opencode.submit_demo_task(payload)
        c2, r2 = opencode.submit_demo_task(payload)
        self.assertEqual(c1, 201)
        self.assertEqual(c2, 200)
        self.assertTrue(r2["deduplicated"])
        self.assertEqual(r1["task"]["task_id"], r2["task"]["task_id"])

        conflicting = dict(payload, instruction="Outra instrucao conflitante.")
        with self.assertRaises(OpenCodeGatewayError) as ctx:
            opencode.submit_demo_task(conflicting)
        self.assertIn("HTTP 409", str(ctx.exception))

    def test_auth_failures_and_role_separation(self) -> None:
        base_url, _, oc_tok, wk_tok, _, _ = self._start_server()
        raw_body = json.dumps(self._valid_submission("idem-auth-1")).encode("utf-8")

        # 401: sem header, malformado, token inválido.
        for hdrs in (
            {"Content-Type": "application/json"},
            {"Content-Type": "application/json", "Authorization": "Basic abc"},
            {"Content-Type": "application/json", "Authorization": "Bearer wrong_token_value"},
        ):
            code, data = self._raw_request(f"{base_url}/v1/opencode/tasks", method="POST", body=raw_body, headers=hdrs)
            self.assertEqual(code, 401)
            self.assertEqual(data["error_code"], "unauthorized")

        # 403: token OpenCode em rota Worker.
        code, data = self._raw_request(
            f"{base_url}/v1/worker/claim",
            method="POST",
            body=json.dumps({"worker_id": "w1", "idempotency_key": "k1"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {oc_tok}"},
        )
        self.assertEqual(code, 403)
        self.assertEqual(data["error_code"], "forbidden_role")

        # 403: token Worker em rota OpenCode.
        code, data = self._raw_request(
            f"{base_url}/v1/opencode/tasks",
            method="POST",
            body=raw_body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {wk_tok}"},
        )
        self.assertEqual(code, 403)
        self.assertEqual(data["error_code"], "forbidden_role")

    def test_rejects_unauthorized_or_unsafe_payloads(self) -> None:
        base_url, _, oc_tok, _, _, _ = self._start_server()
        auth = {"Content-Type": "application/json", "Authorization": f"Bearer {oc_tok}"}

        bad_payloads: list[dict[str, object]] = [
            dict(self._valid_submission("bad-1"), task_kind="publish_social_post"),
            dict(self._valid_submission("bad-2"), command="rm -rf /"),
            dict(self._valid_submission("bad-3"), code="import os"),
            dict(self._valid_submission("bad-4"), database_url="postgresql://x:y@db/eda"),
            dict(self._valid_submission("bad-5"), allowed_domains=["evil.example"]),
            dict(self._valid_submission("bad-6"), allowed_domains=["127.0.0.1"]),
            dict(self._valid_submission("bad-7"), allowed_domains=["*.example.com"]),
            dict(self._valid_submission("bad-8"), max_steps=True),
            dict(self._valid_submission("bad-9"), max_steps=99),
            dict(self._valid_submission("bad-10"), extra_field="forbidden"),
            dict(self._valid_submission("bad-11"), requested_by="worker"),
            dict(self._valid_submission("bad-12"), instruction="ok\n::error::inject"),
        ]
        for payload in bad_payloads:
            with self.subTest(idem=payload["idempotency_key"]):
                code, data = self._raw_request(
                    f"{base_url}/v1/opencode/tasks",
                    method="POST",
                    body=json.dumps(payload).encode("utf-8"),
                    headers=auth,
                )
                self.assertEqual(code, 400)
                self.assertEqual(data["error_code"], "invalid_payload")

        # 415 Content-Type não JSON.
        code, _ = self._raw_request(
            f"{base_url}/v1/opencode/tasks",
            method="POST",
            body=b"plain text",
            headers={"Content-Type": "text/plain", "Authorization": f"Bearer {oc_tok}"},
        )
        self.assertEqual(code, 415)

        # 413 Payload acima do limite.
        oversized = json.dumps({"instruction": "x" * 70_000}).encode("utf-8")
        code, _ = self._raw_request(
            f"{base_url}/v1/opencode/tasks",
            method="POST",
            body=oversized,
            headers=auth,
        )
        self.assertEqual(code, 413)

        # 400 JSON inválido.
        code, _ = self._raw_request(
            f"{base_url}/v1/opencode/tasks",
            method="POST",
            body=b"{invalid json",
            headers=auth,
        )
        self.assertEqual(code, 400)

    def test_stale_lease_and_all_six_worker_routes(self) -> None:
        base_url, store, oc_tok, wk_tok, _, _ = self._start_server()
        opencode = OpenCodeGatewayClient(
            base_url=base_url,
            token_handle=SecretHandle(name="OPENCODE_GATEWAY_TOKEN", _resolver=lambda: oc_tok),
            ssl_context=self.client_ssl,
        )
        worker = self._make_worker_client(base_url, wk_tok, worker_id="w-owner")
        other_worker = self._make_worker_client(base_url, wk_tok, worker_id="w-other")

        _, sub = opencode.submit_demo_task(self._valid_submission("idem-lease-1"))
        claim = worker.claim(capabilities={"mode": "demo_noop"}, idempotency_key="claim-1")
        self.assertTrue(claim["accepted"])
        lease = LeaseIdentity(**claim["lease"])

        # heartbeat + checkpoint + release
        hb = worker.heartbeat(lease, step_index=0)
        self.assertTrue(hb["accepted"])
        ck = worker.checkpoint(lease, checkpoint_payload={"step_index": 0, "url": "https://example.com/?token=secret"})
        self.assertTrue(ck["accepted"])
        self.assertEqual(ck["checkpoint_count"], 1)

        # Outro worker não pode atuar na mesma lease.
        with self.assertRaises(StaleLeaseError):
            other_worker.heartbeat(lease, step_index=1)

        # lease_generation obsoleta rejeitada.
        stale = LeaseIdentity(
            task_id=lease.task_id,
            workflow_id=lease.workflow_id,
            idempotency_key=lease.idempotency_key,
            attempt=lease.attempt,
            lease_id="lease-forged",
            lease_generation=lease.lease_generation,
        )
        with self.assertRaises(StaleLeaseError):
            worker.complete(stale, summary={"reason": "should_fail"})

        # Complete válido e bloqueio de duplo complete.
        done = worker.complete(lease, summary={"steps_executed": 1, "reason": "ok"})
        self.assertTrue(done["accepted"])
        with self.assertRaises(StaleLeaseError):
            worker.complete(lease, summary={"steps_executed": 1, "reason": "replay"})

        # fail e release em novas tarefas confirmam as 6 rotas oficiais.
        opencode.submit_demo_task(self._valid_submission("idem-fail-1"))
        c_fail = worker.claim(capabilities={}, idempotency_key="claim-fail-1")
        l_fail = LeaseIdentity(**c_fail["lease"])
        f_res = worker.fail(l_fail, reason="login_required", classification="blocked_authorization")
        self.assertEqual(f_res["status"], "blocked")

        opencode.submit_demo_task(self._valid_submission("idem-rel-1"))
        c_rel = worker.claim(capabilities={}, idempotency_key="claim-rel-1")
        l_rel = LeaseIdentity(**c_rel["lease"])
        r_res = worker.release(l_rel, reason="paused_demo", classification="paused")
        self.assertEqual(r_res["status"], "released")

        # Verifica redação do query param sensível no checkpoint salvo e integridade SHA-256.
        assert isinstance(store, SQLiteTaskStore)
        saved_ckpts = store.get_checkpoints(sub["task"]["task_id"])
        self.assertEqual(len(saved_ckpts), 1)
        self.assertNotIn("secret", json.dumps(saved_ckpts))

    def test_expired_lease_requeued_safely(self) -> None:
        base_url, _, oc_tok, wk_tok, _, _ = self._start_server(lease_ttl_seconds=1.0)
        opencode = OpenCodeGatewayClient(
            base_url=base_url,
            token_handle=SecretHandle(name="OPENCODE_GATEWAY_TOKEN", _resolver=lambda: oc_tok),
            ssl_context=self.client_ssl,
        )
        worker = self._make_worker_client(base_url, wk_tok, worker_id="w-exp")
        opencode.submit_demo_task(self._valid_submission("idem-exp-1"))
        c1 = worker.claim(capabilities={}, idempotency_key="claim-exp-1")
        l1 = LeaseIdentity(**c1["lease"])
        time.sleep(1.1)
        with self.assertRaises(StaleLeaseError):
            worker.heartbeat(l1, step_index=1)
        c2 = worker.claim(capabilities={}, idempotency_key="claim-exp-2")
        self.assertTrue(c2["accepted"])
        self.assertEqual(c2["lease"]["attempt"], 2)
        self.assertEqual(c2["lease"]["lease_generation"], 2)

    def test_worker_defense_in_depth_rejects_non_demo_task(self) -> None:
        base_url, store, _, wk_tok, db_path, _ = self._start_server()
        now = time.time()
        # Injeta diretamente no SQLite uma linha fora do escopo demo para provar defesa no Worker.
        conn = sqlite3.connect(db_path)
        try:
            conn.execute(
                """
                INSERT INTO tasks (
                    task_id, workflow_id, idempotency_key, task_kind, instruction,
                    allowed_domains_json, max_steps, max_duration_seconds, requested_by,
                    status, created_at_epoch, updated_at_epoch, attempt, lease_generation,
                    last_step_index
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, 0, 0, 0);
                """,
                (
                    "task-injected",
                    "wf-bad",
                    "idem-bad",
                    "external_publish",
                    "Nao deveria executar.",
                    json.dumps(["example.com"]),
                    1,
                    10,
                    "opencode",
                    now,
                    now,
                ),
            )
            conn.commit()
        finally:
            conn.close()

        with self.assertRaises(ValueError):
            run_single_demo_cycle(
                gateway_base_url=base_url,
                worker_id="worker-safe",
                worker_token_handle=SecretHandle(name="KW_GATEWAY_WORKER_TOKEN", _resolver=lambda: wk_tok),
                checkpoint_dir=self.tmpdir / "ckpt_def",
                claim_idempotency_key="claim-def-1",
                ssl_context=self.client_ssl,
            )
        self.assertEqual(store.get_task("task-injected").status, "failed")
        self.assertEqual(store.get_task("task-injected").classification, "unauthorized_task_kind")

    def test_restart_preserves_tasks_checkpoints_audit_and_active_lease(self) -> None:
        oc_tok = secrets.token_urlsafe(24)
        wk_tok = secrets.token_urlsafe(24)
        db_path = str(self.tmpdir / f"gw_restart_{uuid.uuid4().hex[:8]}.sqlite3")

        # Instância #1: submete, reivindica, envia heartbeat e checkpoint.
        url1, store1, _, _, _, stop1 = self._start_server(
            db_path=db_path, opencode_token=oc_tok, worker_token=wk_tok
        )
        oc1 = OpenCodeGatewayClient(
            base_url=url1,
            token_handle=SecretHandle(name="OPENCODE_GATEWAY_TOKEN", _resolver=lambda: oc_tok),
            ssl_context=self.client_ssl,
        )
        wk1 = self._make_worker_client(url1, wk_tok, worker_id="worker-persist")
        _, submitted = oc1.submit_demo_task(self._valid_submission("idem-restart-1"))
        task_id = submitted["task"]["task_id"]
        claim = wk1.claim(capabilities={"mode": "demo_noop"}, idempotency_key="claim-restart-1")
        lease = LeaseIdentity(**claim["lease"])
        wk1.heartbeat(lease, step_index=1)
        wk1.checkpoint(lease, checkpoint_payload={"step_index": 1, "url": "https://example.com/?token=secret_restart"})
        audit_count_before = len(store1.get_audit_events())
        stop1()

        # Permissão restrita no arquivo do banco.
        mode = os.stat(db_path).st_mode & 0o777
        self.assertEqual(mode, 0o600)

        # Instância #2: reinicia no mesmo arquivo SQLite.
        url2, store2, _, _, _, stop2 = self._start_server(
            db_path=db_path, opencode_token=oc_tok, worker_token=wk_tok
        )
        oc2 = OpenCodeGatewayClient(
            base_url=url2,
            token_handle=SecretHandle(name="OPENCODE_GATEWAY_TOKEN", _resolver=lambda: oc_tok),
            ssl_context=self.client_ssl,
        )
        wk2 = self._make_worker_client(url2, wk_tok, worker_id="worker-persist")
        mid_status = oc2.get_task_status(task_id)["task"]
        self.assertEqual(mid_status["status"], "leased")
        self.assertEqual(mid_status["checkpoint_count"], 1)
        self.assertEqual(mid_status["last_step_index"], 1)
        self.assertEqual(mid_status["attempt"], 1)

        # Worker conclui usando a lease ativa preservada após reinicialização.
        done = wk2.complete(lease, summary={"steps_executed": 2, "reason": "completed_after_restart"})
        self.assertTrue(done["accepted"])
        assert isinstance(store2, SQLiteTaskStore)
        ckpts = store2.get_checkpoints(task_id)
        self.assertEqual(len(ckpts), 1)
        self.assertNotIn("secret_restart", json.dumps(ckpts))
        self.assertGreater(len(store2.get_audit_events()), audit_count_before)
        audit_dump = json.dumps(store2.get_audit_events())
        self.assertNotIn(oc_tok, audit_dump)
        self.assertNotIn(wk_tok, audit_dump)
        stop2()

        # Instância #3: estado final completed permanece imutável após novo restart.
        url3, _, _, _, _, stop3 = self._start_server(
            db_path=db_path, opencode_token=oc_tok, worker_token=wk_tok
        )
        oc3 = OpenCodeGatewayClient(
            base_url=url3,
            token_handle=SecretHandle(name="OPENCODE_GATEWAY_TOKEN", _resolver=lambda: oc_tok),
            ssl_context=self.client_ssl,
        )
        wk3 = self._make_worker_client(url3, wk_tok, worker_id="worker-persist")
        final_task = oc3.get_task_status(task_id)["task"]
        self.assertEqual(final_task["status"], "completed")
        with self.assertRaises(StaleLeaseError):
            wk3.complete(lease, summary={"steps_executed": 2, "reason": "replay_after_restart"})
        stop3()

    def test_restart_recovers_expired_lease_and_rejects_stale_worker(self) -> None:
        oc_tok = secrets.token_urlsafe(24)
        wk_tok = secrets.token_urlsafe(24)
        db_path = str(self.tmpdir / f"gw_rec_{uuid.uuid4().hex[:8]}.sqlite3")

        url1, _, _, _, _, stop1 = self._start_server(
            lease_ttl_seconds=1.0, db_path=db_path, opencode_token=oc_tok, worker_token=wk_tok
        )
        oc1 = OpenCodeGatewayClient(
            base_url=url1,
            token_handle=SecretHandle(name="OPENCODE_GATEWAY_TOKEN", _resolver=lambda: oc_tok),
            ssl_context=self.client_ssl,
        )
        wk1 = self._make_worker_client(url1, wk_tok, worker_id="worker-old")
        oc1.submit_demo_task(self._valid_submission("idem-rec-1"))
        c1 = wk1.claim(capabilities={}, idempotency_key="claim-rec-1")
        old_lease = LeaseIdentity(**c1["lease"])
        stop1()

        time.sleep(1.1)

        # Reinício após expiração reenfileira automaticamente a tarefa.
        url2, _, _, _, _, stop2 = self._start_server(
            lease_ttl_seconds=30.0, db_path=db_path, opencode_token=oc_tok, worker_token=wk_tok
        )
        wk_old = self._make_worker_client(url2, wk_tok, worker_id="worker-old")
        wk_new = self._make_worker_client(url2, wk_tok, worker_id="worker-new")
        with self.assertRaises(StaleLeaseError):
            wk_old.heartbeat(old_lease, step_index=1)
        c2 = wk_new.claim(capabilities={}, idempotency_key="claim-rec-2")
        self.assertTrue(c2["accepted"])
        self.assertEqual(c2["lease"]["attempt"], 2)
        self.assertEqual(c2["lease"]["lease_generation"], 2)
        new_lease = LeaseIdentity(**c2["lease"])
        done = wk_new.complete(new_lease, summary={"steps_executed": 1, "reason": "recovered_ok"})
        self.assertTrue(done["accepted"])
        stop2()

    def test_checkpoint_sha256_tamper_detection_and_sql_injection_safety(self) -> None:
        base_url, store, oc_tok, wk_tok, db_path, _ = self._start_server()
        oc = OpenCodeGatewayClient(
            base_url=base_url,
            token_handle=SecretHandle(name="OPENCODE_GATEWAY_TOKEN", _resolver=lambda: oc_tok),
            ssl_context=self.client_ssl,
        )
        wk = self._make_worker_client(base_url, wk_tok, worker_id="w-sqli")
        payload = self._valid_submission("idem-sqli-1")
        payload["instruction"] = "Demo segura '; DROP TABLE tasks; --"
        _, sub = oc.submit_demo_task(payload)
        task_id = sub["task"]["task_id"]
        c = wk.claim(capabilities={}, idempotency_key="claim-sqli-1")
        lease = LeaseIdentity(**c["lease"])
        wk.checkpoint(lease, checkpoint_payload={"step_index": 0, "note": "ok"})

        # Adultera payload_json no SQLite e confirma detecção por SHA-256.
        conn = sqlite3.connect(db_path)
        try:
            conn.execute(
                "UPDATE task_checkpoints SET payload_json = ? WHERE task_id = ?;",
                (json.dumps({"step_index": 0, "note": "tampered"}), task_id),
            )
            conn.commit()
        finally:
            conn.close()

        assert isinstance(store, SQLiteTaskStore)
        with self.assertRaises(RuntimeError):
            store.get_checkpoints(task_id)
        # Tabela tasks permanece intacta e com a instrução original.
        self.assertIn("DROP TABLE", store.get_task(task_id).instruction)

    def test_gateway_client_selective_retry_and_content_type_check(self) -> None:
        gw = GatewayClient(
            GatewayConfig(
                base_url="https://gw.example.com",
                worker_id="w1",
                endpoints=dict(OFFICIAL_GATEWAY_ENDPOINTS),
                max_retries=2,
                retry_backoff_seconds=0.0,
            ),
            token_handle=SecretHandle(name="KW_GATEWAY_WORKER_TOKEN", _resolver=lambda: "tok_dummy_123456"),
            dry_run=False,
        )

        # 401 não faz retry.
        err_401 = urllib.error.HTTPError("https://gw.example.com", 401, "Unauthorized", None, io.BytesIO(b'{"error_code":"unauthorized"}'))  # type: ignore[arg-type]
        opener_401 = mock.Mock()
        opener_401.open.side_effect = err_401
        with mock.patch("kaggle_worker.gateway_client.build_opener", return_value=opener_401):
            with self.assertRaises(GatewayContractError):
                gw.claim(capabilities={}, idempotency_key="k1")
        self.assertEqual(opener_401.open.call_count, 1)

        # 503 faz retry e recupera na 2a tentativa.
        err_503 = urllib.error.HTTPError("https://gw.example.com", 503, "Unavailable", None, io.BytesIO(b""))  # type: ignore[arg-type]
        opener_503 = mock.Mock()
        opener_503.open.side_effect = [err_503, _FakeResp(b'{"accepted": false, "status": "no_task_available"}')]
        with mock.patch("kaggle_worker.gateway_client.build_opener", return_value=opener_503):
            res = gw.claim(capabilities={}, idempotency_key="k2")
        self.assertEqual(opener_503.open.call_count, 2)
        self.assertEqual(res["status"], "no_task_available")

        # HTTP 200 HTML rejeitado.
        opener_html = mock.Mock()
        opener_html.open.return_value = _FakeResp(b"<html>login</html>", content_type="text/html")
        with mock.patch("kaggle_worker.gateway_client.build_opener", return_value=opener_html):
            with self.assertRaises(GatewayContractError):
                gw.claim(capabilities={}, idempotency_key="k3")

    def test_timeout_handled_cleanly(self) -> None:
        class _SlowHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return None

            def do_GET(self) -> None:  # noqa: N802
                time.sleep(0.5)
                self.send_response(200)
                self.end_headers()

        slow_srv = ThreadingHTTPServer(("127.0.0.1", 0), _SlowHandler)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(certfile=self.certfile, keyfile=self.keyfile)
        slow_srv.socket = ctx.wrap_socket(slow_srv.socket, server_side=True)
        _, port = slow_srv.server_address[:2]
        t = threading.Thread(target=slow_srv.serve_forever, daemon=True)
        t.start()
        try:
            oc = OpenCodeGatewayClient(
                base_url=f"https://127.0.0.1:{port}",
                token_handle=SecretHandle(name="OPENCODE_GATEWAY_TOKEN", _resolver=lambda: "tok_dummy_123456"),
                timeout_seconds=0.1,
                ssl_context=self.client_ssl,
            )
            with self.assertRaises(OpenCodeGatewayError):
                oc.get_task_status("task-timeout")
        finally:
            slow_srv.shutdown()
            slow_srv.server_close()
            t.join(timeout=2.0)

    def test_healthz_and_config_validation(self) -> None:
        base_url, _, _, _, _, _ = self._start_server()
        code, data = self._raw_request(f"{base_url}/healthz")
        self.assertEqual(code, 200)
        self.assertEqual(data, {"status": "ok", "service": "eda-gateway-minimal"})

        with self.assertRaises(ValueError):
            GatewayServerConfig(
                opencode_token="same_token_123456",
                worker_token="same_token_123456",
                certfile=self.certfile,
                keyfile=self.keyfile,
            ).validate()

        with self.assertRaises(ValueError):
            GatewayServerConfig(
                opencode_token="tok_opencode_123456",
                worker_token="tok_worker_654321",
                certfile="",
                keyfile="",
            ).validate()

    def test_static_ast_no_forbidden_calls_in_gateway_bridge(self) -> None:
        forbidden_names = {"eval", "exec", "compile", "__import__"}
        forbidden_imports = {"subprocess", "pickle", "marshal"}
        py_files = sorted((REPO_ROOT / "gateway_bridge").glob("*.py"))
        self.assertGreaterEqual(len(py_files), 6)
        for py_file in py_files:
            src = py_file.read_text(encoding="utf-8")
            if py_file.name != "protocol.py":
                self.assertNotIn("postgresql://", src.lower())
            else:
                self.assertEqual(src.lower().count("postgresql://"), 1)
                self.assertIn("_FORBIDDEN_TEXT_PATTERNS", src)
            tree = ast.parse(src, filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(alias.name.split(".")[0], forbidden_imports, py_file.name)
                if isinstance(node, ast.ImportFrom) and node.module:
                    self.assertNotIn(node.module.split(".")[0], forbidden_imports, py_file.name)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, forbidden_names, py_file.name)
                if isinstance(node, ast.Attribute) and node.attr in {"popen", "system"}:
                    self.fail(f"Chamada proibida '.{node.attr}' em {py_file.name}")


if __name__ == "__main__":
    unittest.main()
