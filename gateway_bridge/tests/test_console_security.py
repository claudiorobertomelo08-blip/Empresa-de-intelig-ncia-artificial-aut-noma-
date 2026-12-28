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


OFFICIAL_WORKER_ROUTES = (
    "/v1/worker/claim",
    "/v1/worker/heartbeat",
    "/v1/worker/checkpoint",
    "/v1/worker/complete",
    "/v1/worker/fail",
    "/v1/worker/release",
)


def _spawn_console_server(
    cwd: Path,
    *,
    env_overrides: dict[str, str],
) -> tuple[subprocess.Popen[bytes], str, int]:
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = dict(os.environ)
    env["PORT"] = str(port)
    # Ensure ambient Cloud Run variables do not skew local proxy tests unless explicitly passed.
    env.pop("K_SERVICE", None)
    env.pop("K_REVISION", None)
    env.pop("TRUST_PROXY", None)
    env.update(env_overrides)

    proc = subprocess.Popen(
        ["tsx", "server.ts"],
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    deadline = time.time() + 20.0
    ready = False
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        try:
            code, _ = _http_json("GET", f"{base_url}/healthz", timeout=2.0)
            if code == 200:
                ready = True
                break
        except Exception:
            pass
        time.sleep(0.2)
    if not ready:
        proc.terminate()
        out = proc.stdout.read().decode("utf-8", errors="replace") if proc.stdout else ""
        err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        raise RuntimeError(f"server.ts não iniciou a tempo. stdout={out} stderr={err}")
    return proc, base_url, port


def _stop_proc(proc: subprocess.Popen[bytes]) -> tuple[str, str]:
    if proc.poll() is None:
        proc.terminate()
        try:
            stdout_b, stderr_b = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            stdout_b, stderr_b = proc.communicate(timeout=5)
    else:
        stdout_b = proc.stdout.read() if proc.stdout else b""
        stderr_b = proc.stderr.read() if proc.stderr else b""
    return stdout_b.decode("utf-8", errors="replace"), stderr_b.decode("utf-8", errors="replace")


class TestConsoleAdminSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory(prefix="eda_console_sec_")
        cls.tmp_path = Path(cls._tmpdir.name)
        cls.admin_password = f"adm-{secrets.token_urlsafe(18)}"
        cls.opencode_token = f"oc-{secrets.token_urlsafe(18)}"
        cls.worker_token = f"wk-{secrets.token_urlsafe(18)}"
        cls.db_path = str(cls.tmp_path / "sec_gateway.sqlite3")

        cls._proc, cls.base_url, cls.port = _spawn_console_server(
            REPO_ROOT,
            env_overrides={
                "NODE_ENV": "production",
                "CONSOLE_ADMIN_PASSWORD": cls.admin_password,
                "OPENCODE_GATEWAY_TOKEN": cls.opencode_token,
                "KW_GATEWAY_WORKER_TOKEN": cls.worker_token,
                "GATEWAY_DB_PATH": cls.db_path,
            },
        )

    @classmethod
    def tearDownClass(cls) -> None:
        out, err = _stop_proc(cls._proc)
        cls._tmpdir.cleanup()
        # Ensure secrets were never written to server stdout/stderr logs.
        combined = f"{out}\n{err}"
        for secret in (cls.admin_password, cls.opencode_token, cls.worker_token):
            if secret in combined:
                raise AssertionError("Credencial vazou nos logs do servidor.")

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
        self.assertEqual(
            set(ov["gateway"]["officialWorkerRoutes"]),
            set(OFFICIAL_WORKER_ROUTES),
        )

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

        # Readiness endpoint returns safe statuses without leaking any credentials.
        code_rd, rd = _http_json(
            "GET",
            f"{self.base_url}/api/gateway/readiness",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(code_rd, 200)
        rd_str = json.dumps(rd)
        self.assertNotIn(self.admin_password, rd_str)
        self.assertNotIn(self.opencode_token, rd_str)
        self.assertNotIn(self.worker_token, rd_str)
        self.assertFalse(rd.get("secretsExposed"))
        self.assertEqual(rd["secrets"]["CONSOLE_ADMIN_PASSWORD"]["status"], "CONFIGURADO")
        self.assertEqual(rd["secrets"]["OPENCODE_GATEWAY_TOKEN"]["status"], "CONFIGURADO")
        self.assertEqual(rd["secrets"]["KW_GATEWAY_WORKER_TOKEN"]["status"], "CONFIGURADO")
        self.assertEqual(rd["secrets"]["roleSeparation"], "CONFIGURADO")
        self.assertEqual(rd["checks"]["gatewayHttps"], "CONEXÃO APROVADA")
        self.assertEqual(rd["checks"]["tlsCertificate"], "TLS APROVADO")
        self.assertEqual(rd["checks"]["opencodeAuth"], "CONEXÃO APROVADA")
        self.assertEqual(rd["checks"]["workerAuth"], "CONEXÃO APROVADA")
        self.assertEqual(rd["checks"]["officialWorkerRoutes"], "CONFIGURADO")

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

    def test_all_six_worker_routes_enforce_worker_token_only(self) -> None:
        for route in OFFICIAL_WORKER_ROUTES:
            code_no_auth, _ = _http_json("POST", f"{self.base_url}{route}", body={})
            self.assertEqual(code_no_auth, 401, f"{route} permitiu acesso sem token")
            code_oc, _ = _http_json(
                "POST",
                f"{self.base_url}{route}",
                body={},
                headers={"Authorization": f"Bearer {self.opencode_token}"},
            )
            self.assertEqual(code_oc, 403, f"{route} aceitou token OpenCode")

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

    def test_no_disabled_tls_verification_or_unrestricted_trust_proxy(self) -> None:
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

        server_txt = (REPO_ROOT / "server.ts").read_text(encoding="utf-8")
        self.assertNotIn("app.set('trust proxy', true)", server_txt)
        self.assertIn("LOGIN_MAX_TRACKED_KEYS", server_txt)
        self.assertIn("setup_disabled_in_production", server_txt)


class TestConsoleSetupAndRateLimitHardening(unittest.TestCase):
    def test_production_without_admin_password_blocks_setup_and_login(self) -> None:
        with tempfile.TemporaryDirectory(prefix="eda_prod_unconf_") as tmpdir:
            opencode_tok = f"oc-{secrets.token_urlsafe(16)}"
            worker_tok = f"wk-{secrets.token_urlsafe(16)}"
            proc, base_url, _ = _spawn_console_server(
                REPO_ROOT,
                env_overrides={
                    "NODE_ENV": "production",
                    "CONSOLE_ADMIN_PASSWORD": "",
                    "OPENCODE_GATEWAY_TOKEN": opencode_tok,
                    "KW_GATEWAY_WORKER_TOKEN": worker_tok,
                    "GATEWAY_DB_PATH": str(Path(tmpdir) / "gw.sqlite3"),
                },
            )
            try:
                code_st, st = _http_json("GET", f"{base_url}/api/auth/status")
                self.assertEqual(code_st, 200)
                self.assertEqual(st.get("mode"), "unconfigured")
                self.assertFalse(st.get("configured"))
                self.assertFalse(st.get("setupEnabled"))

                code_su, su = _http_json(
                    "POST",
                    f"{base_url}/api/auth/setup",
                    body={"password": "attacker-initial-password-123"},
                    headers={"X-Requested-With": "eda-console"},
                )
                self.assertEqual(code_su, 403)
                self.assertEqual(su.get("error_code"), "setup_disabled_in_production")

                for candidate in ("", "admin", "password12345", opencode_tok, worker_tok):
                    code_li, li = _http_json(
                        "POST",
                        f"{base_url}/api/auth/login",
                        body={"password": candidate},
                        headers={"X-Requested-With": "eda-console"},
                    )
                    self.assertEqual(code_li, 503)
                    self.assertEqual(li.get("error_code"), "admin_password_not_configured")

                code_ov, _ = _http_json("GET", f"{base_url}/api/gateway/overview")
                self.assertEqual(code_ov, 401)
                code_rs, _ = _http_json(
                    "POST",
                    f"{base_url}/api/gateway/restart",
                    body={},
                    headers={"X-Requested-With": "eda-console"},
                )
                self.assertEqual(code_rs, 401)
            finally:
                out, err = _stop_proc(proc)
                combined = f"{out}\n{err}"
                self.assertNotIn(opencode_tok, combined)
                self.assertNotIn(worker_tok, combined)

    def test_rate_limit_resistant_to_spoofed_ip_headers_direct_and_invalid_trust_proxy(self) -> None:
        with tempfile.TemporaryDirectory(prefix="eda_rl_direct_") as tmpdir:
            admin_pw = f"adm-{secrets.token_urlsafe(18)}"
            proc, base_url, _ = _spawn_console_server(
                REPO_ROOT,
                env_overrides={
                    "NODE_ENV": "production",
                    "TRUST_PROXY": "true",  # Must be ignored safely!
                    "CONSOLE_ADMIN_PASSWORD": admin_pw,
                    "GATEWAY_DB_PATH": str(Path(tmpdir) / "gw.sqlite3"),
                },
            )
            try:
                for i in range(1, 6):
                    code, data = _http_json(
                        "POST",
                        f"{base_url}/api/auth/login",
                        body={"password": f"wrong-password-{i}"},
                        headers={
                            "X-Requested-With": "eda-console",
                            "X-Forwarded-For": f"198.51.100.{i}",
                            "X-Real-IP": f"203.0.113.{i}",
                            "CF-Connecting-IP": f"192.0.2.{i}",
                        },
                    )
                    self.assertEqual(code, 401)
                    self.assertEqual(data.get("error_code"), "invalid_credentials")

                # 6th attempt MUST be rate limited even with a brand new spoofed IP and valid password.
                code_6, data_6 = _http_json(
                    "POST",
                    f"{base_url}/api/auth/login",
                    body={"password": admin_pw},
                    headers={
                        "X-Requested-With": "eda-console",
                        "X-Forwarded-For": "10.9.8.7",
                        "X-Real-IP": "10.9.8.6",
                        "CF-Connecting-IP": "10.9.8.5",
                    },
                )
                self.assertEqual(code_6, 429)
                self.assertEqual(data_6.get("error_code"), "rate_limited")
            finally:
                out, err = _stop_proc(proc)
                self.assertNotIn(admin_pw, f"{out}\n{err}")

    def test_rate_limit_ignores_leftmost_spoofed_ip_with_trust_proxy_one_hop(self) -> None:
        with tempfile.TemporaryDirectory(prefix="eda_rl_hop1_") as tmpdir:
            admin_pw = f"adm-{secrets.token_urlsafe(18)}"
            proc, base_url, _ = _spawn_console_server(
                REPO_ROOT,
                env_overrides={
                    "NODE_ENV": "production",
                    "TRUST_PROXY": "1",
                    "CONSOLE_ADMIN_PASSWORD": admin_pw,
                    "GATEWAY_DB_PATH": str(Path(tmpdir) / "gw.sqlite3"),
                },
            )
            try:
                for i in range(1, 6):
                    code, _ = _http_json(
                        "POST",
                        f"{base_url}/api/auth/login",
                        body={"password": f"wrong-hop-{i}"},
                        headers={
                            "X-Requested-With": "eda-console",
                            "X-Forwarded-For": f"198.51.100.{i}, 203.0.113.10",
                        },
                    )
                    self.assertEqual(code, 401)

                # Same rightmost proxy-appended IP with different leftmost spoofed IP MUST be blocked (429).
                code_blocked, data_blocked = _http_json(
                    "POST",
                    f"{base_url}/api/auth/login",
                    body={"password": admin_pw},
                    headers={
                        "X-Requested-With": "eda-console",
                        "X-Forwarded-For": "198.51.100.99, 203.0.113.10",
                    },
                )
                self.assertEqual(code_blocked, 429)
                self.assertEqual(data_blocked.get("error_code"), "rate_limited")

                # Different rightmost real IP MUST still be able to authenticate.
                code_other, data_other = _http_json(
                    "POST",
                    f"{base_url}/api/auth/login",
                    body={"password": admin_pw},
                    headers={
                        "X-Requested-With": "eda-console",
                        "X-Forwarded-For": "203.0.113.77",
                    },
                )
                self.assertEqual(code_other, 200)
                self.assertTrue(data_other.get("accepted"))
            finally:
                out, err = _stop_proc(proc)
                self.assertNotIn(admin_pw, f"{out}\n{err}")

    def test_dev_setup_isolated_works_once_and_locks(self) -> None:
        with tempfile.TemporaryDirectory(prefix="eda_dev_setup_") as tmpdir:
            iso_root = Path(tmpdir)
            (iso_root / "server.ts").write_text(
                (REPO_ROOT / "server.ts").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            for name in (
                "node_modules",
                "gateway_bridge",
                "kaggle_worker",
                "package.json",
                "tsconfig.json",
                "vite.config.ts",
                "index.html",
                "src",
            ):
                src_path = REPO_ROOT / name
                if src_path.exists():
                    os.symlink(src_path, iso_root / name)

            dev_pw = f"dev-{secrets.token_urlsafe(18)}"
            proc, base_url, _ = _spawn_console_server(
                iso_root,
                env_overrides={
                    "NODE_ENV": "development",
                    "CONSOLE_ADMIN_PASSWORD": "",
                    "GATEWAY_DB_PATH": str(iso_root / ".runtime" / "dev_gw.sqlite3"),
                },
            )
            try:
                code_st, st = _http_json("GET", f"{base_url}/api/auth/status")
                self.assertEqual(code_st, 200)
                self.assertEqual(st.get("mode"), "unclaimed")
                self.assertTrue(st.get("setupEnabled"))

                code_weak, _ = _http_json(
                    "POST",
                    f"{base_url}/api/auth/setup",
                    body={"password": "short"},
                    headers={"X-Requested-With": "eda-console"},
                )
                self.assertEqual(code_weak, 400)

                code_ok, ok_data = _http_json(
                    "POST",
                    f"{base_url}/api/auth/setup",
                    body={"password": dev_pw},
                    headers={"X-Requested-With": "eda-console"},
                )
                self.assertEqual(code_ok, 201)
                self.assertEqual(ok_data.get("mode"), "claimed")
                self.assertNotIn(dev_pw, json.dumps(ok_data))

                auth_file = iso_root / ".runtime" / "console_auth.json"
                self.assertTrue(auth_file.exists())
                self.assertEqual(oct(auth_file.stat().st_mode & 0o777), "0o600")
                self.assertNotIn(dev_pw, auth_file.read_text(encoding="utf-8"))

                # Subsequent setup attempts MUST fail with 409 already_configured.
                code_dup, dup_data = _http_json(
                    "POST",
                    f"{base_url}/api/auth/setup",
                    body={"password": "second-attempt-strong-123"},
                    headers={"X-Requested-With": "eda-console"},
                )
                self.assertEqual(code_dup, 409)
                self.assertEqual(dup_data.get("error_code"), "already_configured")

                code_li, li_data = _http_json(
                    "POST",
                    f"{base_url}/api/auth/login",
                    body={"password": dev_pw},
                    headers={"X-Requested-With": "eda-console"},
                )
                self.assertEqual(code_li, 200)
                self.assertTrue(li_data.get("accepted"))
            finally:
                out, err = _stop_proc(proc)
                self.assertNotIn(dev_pw, f"{out}\n{err}")


if __name__ == "__main__":
    unittest.main()
