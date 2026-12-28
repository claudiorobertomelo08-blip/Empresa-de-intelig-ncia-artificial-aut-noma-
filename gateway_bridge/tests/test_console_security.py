"""Testes de segurança administrativa, separação de papéis, CSRF e TLS do Console Express."""

from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

REPO_ROOT = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(
    method: str,
    url: str,
    *,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> tuple[int, dict[str, Any]]:
    req_headers = {"Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    data: bytes | None = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = Request(url, data=data, headers=req_headers, method=method)
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return int(resp.status), json.loads(raw) if raw else {}
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            parsed = {"raw": raw}
        return int(exc.code), parsed


class TestConsoleAdminSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory(prefix="eda_console_sec_")
        cls.tmp_path = Path(cls._tmpdir.name)
        cls.port = _free_port()
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.admin_password = f"adm-{secrets.token_urlsafe(18)}"
        cls.opencode_token = f"oc-{secrets.token_urlsafe(18)}"
        cls.worker_token = f"wk-{secrets.token_urlsafe(18)}"
        cls.db_path = str(cls.tmp_path / "sec_gateway.sqlite3")

        env = dict(
            os.environ,
            PORT=str(cls.port),
            NODE_ENV="production",
            CONSOLE_ADMIN_PASSWORD=cls.admin_password,
            OPENCODE_GATEWAY_TOKEN=cls.opencode_token,
            KW_GATEWAY_WORKER_TOKEN=cls.worker_token,
            GATEWAY_DB_PATH=cls.db_path,
        )
        cls._proc = subprocess.Popen(
            ["tsx", "server.ts"],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        deadline = time.time() + 15.0
        ready = False
        while time.time() < deadline:
            try:
                code, _ = _http_json("GET", f"{cls.base_url}/healthz", timeout=2.0)
                if code == 200:
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(0.2)
        if not ready:
            cls._proc.terminate()
            err = cls._proc.stderr.read().decode("utf-8", errors="replace") if cls._proc.stderr else ""
            raise RuntimeError(f"server.ts não iniciou a tempo. stderr={err}")

    @classmethod
    def tearDownClass(cls) -> None:
        if cls._proc.poll() is None:
            cls._proc.terminate()
            try:
                cls._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls._proc.kill()
        cls._tmpdir.cleanup()

    def test_admin_routes_require_auth_and_block_worker_and_opencode_tokens(self) -> None:
        # Unauthenticated calls must all fail with 401.
        for method, path in (
            ("GET", "/api/gateway/overview"),
            ("GET", "/api/gateway/tunnel/status"),
            ("POST", "/api/gateway/restart"),
            ("POST", "/api/gateway/worker/run-once"),
            ("POST", "/api/gateway/tasks"),
        ):
            code, _ = _http_json(
                method,
                f"{self.base_url}{path}",
                body={} if method == "POST" else None,
                headers={"X-Requested-With": "eda-console"},
            )
            self.assertEqual(code, 401, f"Rota desprotegida: {method} {path}")

        # Worker token MUST NOT access any admin route (403 forbidden_role).
        for method, path in (
            ("GET", "/api/gateway/overview"),
            ("POST", "/api/gateway/restart"),
            ("POST", "/api/gateway/worker/run-once"),
        ):
            code, data = _http_json(
                method,
                f"{self.base_url}{path}",
                body={} if method == "POST" else None,
                headers={
                    "Authorization": f"Bearer {self.worker_token}",
                    "X-Requested-With": "eda-console",
                },
            )
            self.assertEqual(code, 403, f"Worker escalou privilégio em {path}")
            self.assertEqual(data.get("error_code"), "forbidden_role")

        # OpenCode token MUST NOT restart the Gateway.
        code, data = _http_json(
            "POST",
            f"{self.base_url}/api/gateway/restart",
            body={},
            headers={
                "Authorization": f"Bearer {self.opencode_token}",
                "X-Requested-With": "eda-console",
            },
        )
        self.assertEqual(code, 403)
        self.assertEqual(data.get("error_code"), "forbidden_role")

    def test_admin_setup_locked_when_env_set_and_csrf_enforced(self) -> None:
        code, data = _http_json(
            "POST",
            f"{self.base_url}/api/auth/setup",
            body={"password": "another-strong-password-123"},
            headers={"X-Requested-With": "eda-console"},
        )
        self.assertEqual(code, 409)
        self.assertEqual(data.get("error_code"), "already_configured")

        # Valid login returns opaque session token.
        code, login = _http_json(
            "POST",
            f"{self.base_url}/api/auth/login",
            body={"password": self.admin_password},
            headers={"X-Requested-With": "eda-console"},
        )
        self.assertEqual(code, 200)
        token = login["token"]
        self.assertNotIn(self.admin_password, json.dumps(login))

        # Mismatched Origin on POST /api/gateway/restart MUST fail CSRF check (403).
        code, csrf_data = _http_json(
            "POST",
            f"{self.base_url}/api/gateway/restart",
            body={},
            headers={
                "Authorization": f"Bearer {token}",
                "Origin": "https://evil.example.net",
            },
        )
        self.assertEqual(code, 403)
        self.assertEqual(csrf_data.get("error_code"), "csrf_rejected")

        # Missing X-Requested-With without Origin MUST also fail CSRF check (403).
        code, csrf_missing = _http_json(
            "POST",
            f"{self.base_url}/api/gateway/restart",
            body={},
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(code, 403)
        self.assertEqual(csrf_missing.get("error_code"), "csrf_rejected")

        # Authorized overview + submit + idempotent deduplication + worker + restart + logout.
        code, ov = _http_json(
            "GET",
            f"{self.base_url}/api/gateway/overview",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(code, 200)
        ov_str = json.dumps(ov)
        self.assertNotIn(self.admin_password, ov_str)
        self.assertNotIn(self.opencode_token, ov_str)
        self.assertNotIn(self.worker_token, ov_str)

        submit_body = {
            "workflow_id": "wf-sec-e2e",
            "idempotency_key": "idem-sec-unique-001",
            "instruction": "Validar fluxo autenticado e deduplicacao.",
        }
        code1, sub1 = _http_json(
            "POST",
            f"{self.base_url}/api/gateway/tasks",
            body=submit_body,
            headers={"Authorization": f"Bearer {token}", "X-Requested-With": "eda-console"},
        )
        self.assertEqual(code1, 201)
        code2, sub2 = _http_json(
            "POST",
            f"{self.base_url}/api/gateway/tasks",
            body=submit_body,
            headers={"Authorization": f"Bearer {token}", "X-Requested-With": "eda-console"},
        )
        self.assertEqual(code2, 200)
        self.assertTrue(sub2.get("deduplicated"))
        self.assertEqual(sub1["task"]["task_id"], sub2["task"]["task_id"])

        code_w, w_res = _http_json(
            "POST",
            f"{self.base_url}/api/gateway/worker/run-once",
            body={"worker_id": "sec-test-worker"},
            headers={"Authorization": f"Bearer {token}", "X-Requested-With": "eda-console"},
        )
        self.assertEqual(code_w, 200)
        self.assertEqual(w_res.get("status"), "completed")

        code_r, r_res = _http_json(
            "POST",
            f"{self.base_url}/api/gateway/restart",
            body={},
            headers={"Authorization": f"Bearer {token}", "X-Requested-With": "eda-console"},
        )
        self.assertEqual(code_r, 200)
        self.assertTrue(r_res.get("preserved"))
        self.assertNotEqual(r_res.get("beforePid"), r_res.get("afterPid"))

        # Logout revokes session token immediately.
        code_lo, _ = _http_json(
            "POST",
            f"{self.base_url}/api/auth/logout",
            body={},
            headers={"Authorization": f"Bearer {token}", "X-Requested-With": "eda-console"},
        )
        self.assertEqual(code_lo, 200)
        code_after, _ = _http_json(
            "GET",
            f"{self.base_url}/api/gateway/overview",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(code_after, 401)

    def test_worker_role_route_enforces_token_and_blocks_opencode(self) -> None:
        code, _ = _http_json("POST", f"{self.base_url}/v1/worker/claim", body={})
        self.assertEqual(code, 401)
        code, _ = _http_json(
            "POST",
            f"{self.base_url}/v1/worker/claim",
            body={},
            headers={"Authorization": f"Bearer {self.opencode_token}"},
        )
        self.assertEqual(code, 403)
        code, data = _http_json(
            "POST",
            f"{self.base_url}/v1/worker/claim",
            body={
                "worker_id": "remote-worker-check",
                "idempotency_key": "claim-sec-check-001",
                "capabilities": {"mode": "demo_noop"},
            },
            headers={
                "Authorization": f"Bearer {self.worker_token}",
                "X-Worker-Id": "remote-worker-check",
            },
        )
        self.assertEqual(code, 200)
        self.assertEqual(data.get("status"), "no_task_available")

    def test_no_disabled_tls_verification_anywhere(self) -> None:
        targets = (
            list((REPO_ROOT / "gateway_bridge").glob("*.py"))
            + list((REPO_ROOT / "kaggle_worker" / "src" / "kaggle_worker").glob("*.py"))
            + [
                REPO_ROOT / "server.ts",
                REPO_ROOT / "kaggle_worker" / "notebooks" / "colab_worker_runner.ipynb",
                REPO_ROOT / "kaggle_worker" / "notebooks" / "kaggle_worker_live_demo.ipynb",
            ]
        )
        for p in targets:
            txt = p.read_text(encoding="utf-8")
            self.assertNotIn("verify=False", txt, str(p))
            self.assertNotIn("--no-tls-verify", txt, str(p))
            self.assertNotIn("rejectUnauthorized: false", txt, str(p))
            self.assertNotIn("CERT_NONE", txt, str(p))


if __name__ == "__main__":
    unittest.main()
