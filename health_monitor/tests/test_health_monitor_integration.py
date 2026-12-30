"""Testes de integracao HTTP real do GX IA Health Monitor contra `tsx server.ts` (REV19 Frente C).

Cobre integralmente:
- Autenticacao administrativa obrigatoria e bloqueio de tokens Worker/OpenCode e CSRF.
- Persistencia de estado em memoria entre chamadas HTTP (incidentes, dedup, ocorrencias,
  Circuit Breakers, fallback, recuperacao, reincidencia e Audit Ledger).
- Separacao real dos 5 estados: gerado -> inbox -> entregue a UI -> renderizado -> ciente.
- Falha de entrega nunca marcada como sucesso e impossivel de confirmar como renderizada.
- Contrato de confirmacao DOM em `HealthMonitorSection.tsx` e badge mobile em `src/App.tsx`.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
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
CSRF_HEADER = {"X-Requested-With": "eda-console"}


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


@unittest.skipUnless(shutil.which("tsx"), "tsx nao encontrado no PATH")
class TestHealthMonitorHttpIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="eda_health_it_")
        self.admin_pass = f"adm-{secrets.token_urlsafe(16)}"
        self.worker_token = f"wrk-{secrets.token_urlsafe(24)}"
        self.opencode_token = f"opc-{secrets.token_urlsafe(24)}"
        port = _free_port()
        self.base_url = f"http://127.0.0.1:{port}"

        env = dict(os.environ)
        env["PORT"] = str(port)
        env["CONSOLE_ADMIN_PASSWORD"] = self.admin_pass
        env["KW_GATEWAY_WORKER_TOKEN"] = self.worker_token
        env["OPENCODE_GATEWAY_TOKEN"] = self.opencode_token
        env["KW_GATEWAY_DB_PATH"] = str(Path(self._tmpdir.name) / "gw_test.sqlite3")
        env.pop("K_SERVICE", None)
        env.pop("K_REVISION", None)
        env.pop("TRUST_PROXY", None)

        self.proc = subprocess.Popen(
            ["tsx", "server.ts"],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        deadline = time.time() + 25.0
        ready = False
        while time.time() < deadline:
            if self.proc.poll() is not None:
                break
            try:
                code, _ = _http_json("GET", f"{self.base_url}/healthz", timeout=2.0)
                if code == 200:
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(0.2)
        if not ready:
            out = self.proc.stdout.read().decode("utf-8", errors="replace") if self.proc.stdout else ""
            err = self.proc.stderr.read().decode("utf-8", errors="replace") if self.proc.stderr else ""
            self.fail(f"server.ts nao iniciou a tempo. stdout={out} stderr={err}")

        code, login_data = _http_json(
            "POST",
            f"{self.base_url}/api/auth/login",
            body={"password": self.admin_pass},
            headers=CSRF_HEADER,
        )
        self.assertEqual(code, 200, login_data)
        self.admin_token = str(login_data.get("token") or "")
        self.assertTrue(len(self.admin_token) >= 16)
        self.admin_headers = {"Authorization": f"Bearer {self.admin_token}", **CSRF_HEADER}

    def tearDown(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.communicate(timeout=5)
        self._tmpdir.cleanup()

    def test_auth_csrf_and_role_separation(self) -> None:
        routes = [
            ("GET", "/api/health-monitor/overview", None),
            ("POST", "/api/health-monitor/evaluate", {"provider_id": "p", "available": True}),
            ("POST", "/api/health-monitor/confirm-rendered", {"alerts": [{"alert_id": "x", "receipt_id": "y"}]}),
            ("POST", "/api/health-monitor/acknowledge", {"alert_id": "x"}),
        ]
        for method, path, body in routes:
            with self.subTest(case="unauth", method=method, path=path):
                code, _ = _http_json(method, f"{self.base_url}{path}", body=body, headers=CSRF_HEADER)
                self.assertEqual(code, 401)
            with self.subTest(case="worker_token", method=method, path=path):
                code, data = _http_json(
                    method,
                    f"{self.base_url}{path}",
                    body=body,
                    headers={"Authorization": f"Bearer {self.worker_token}", **CSRF_HEADER},
                )
                self.assertEqual(code, 403)
                self.assertEqual(data.get("error_code"), "forbidden_role")
            with self.subTest(case="opencode_token", method=method, path=path):
                code, data = _http_json(
                    method,
                    f"{self.base_url}{path}",
                    body=body,
                    headers={"Authorization": f"Bearer {self.opencode_token}", **CSRF_HEADER},
                )
                self.assertEqual(code, 403)
                self.assertEqual(data.get("error_code"), "forbidden_role")
            if method == "POST":
                with self.subTest(case="missing_csrf", method=method, path=path):
                    code, data = _http_json(
                        method,
                        f"{self.base_url}{path}",
                        body=body,
                        headers={"Authorization": f"Bearer {self.admin_token}"},
                    )
                    self.assertEqual(code, 403)
                    self.assertEqual(data.get("error_code"), "csrf_rejected")

    def test_full_stateful_lifecycle_dedup_recovery_recurrence_and_render_ack(self) -> None:
        # 1. Primeira avaliacao gera 1 alerta no inbox (ainda NAO entregue nem renderizado).
        code, r1 = _http_json(
            "POST",
            f"{self.base_url}/api/health-monitor/evaluate",
            body={
                "provider_id": "api_provider",
                "component": "gateway",
                "available": True,
                "latency_ms": 3100,
                "observed_at_epoch": 1000.0,
            },
            headers=self.admin_headers,
        )
        self.assertEqual(code, 200, r1)
        self.assertEqual(len(r1["alerts_emitted"]), 1)
        self.assertTrue(r1["all_inbox_received"])
        self.assertFalse(r1["all_notifications_delivered"])
        a1 = r1["alerts_emitted"][0]
        self.assertEqual(a1["lifecycle_stage"], "received_by_inbox")
        self.assertTrue(a1["inbox_received"])
        self.assertFalse(a1["delivered_to_ui"])
        self.assertFalse(a1["rendered_in_ui"])
        self.assertFalse(a1["acknowledged"])
        a1_id = a1["alert_id"]
        a1_receipt = a1["receipt_id"]

        # 2. Segunda avaliacao do mesmo incidente incrementa ocorrencias SEM duplicar alerta.
        code, r2 = _http_json(
            "POST",
            f"{self.base_url}/api/health-monitor/evaluate",
            body={
                "provider_id": "api_provider",
                "component": "gateway",
                "available": True,
                "latency_ms": 3250,
                "observed_at_epoch": 1010.0,
            },
            headers=self.admin_headers,
        )
        self.assertEqual(code, 200, r2)
        self.assertEqual(len(r2["alerts_emitted"]), 0)
        self.assertEqual(len(r2["suppressed_duplicates"]), 1)
        self.assertEqual(r2["suppressed_duplicates"][0]["occurrence_count"], 2)
        self.assertEqual(r2["active_incidents_count"], 1)

        # 3. Novo incidente de dimensao diferente (cota critica -> abre CB) NAO e ocultado.
        code, r3 = _http_json(
            "POST",
            f"{self.base_url}/api/health-monitor/evaluate",
            body={
                "provider_id": "api_provider",
                "component": "gateway",
                "available": True,
                "latency_ms": 3300,
                "quota_used_ratio": 0.97,
                "observed_at_epoch": 1020.0,
            },
            headers=self.admin_headers,
        )
        self.assertEqual(code, 200, r3)
        self.assertEqual(len(r3["alerts_emitted"]), 1)
        self.assertEqual(r3["alerts_emitted"][0]["dimension"], "quota")
        self.assertEqual(r3["active_incidents_count"], 2)
        self.assertEqual(r3["circuit_breakers"]["api_provider"]["state"], "open")

        # 4. Falha de entrega simulada NUNCA e declarada entregue.
        code, r_fail = _http_json(
            "POST",
            f"{self.base_url}/api/health-monitor/evaluate",
            body={
                "provider_id": "failing_provider",
                "component": "brain_runtime",
                "available": False,
                "simulate_delivery_failure": True,
                "observed_at_epoch": 1030.0,
            },
            headers=self.admin_headers,
        )
        self.assertEqual(code, 200, r_fail)
        self.assertFalse(r_fail["all_inbox_received"])
        self.assertFalse(r_fail["all_notifications_delivered"])
        fail_alert = r_fail["alerts_emitted"][0]
        self.assertEqual(fail_alert["delivery_status"], "delivery_failed")
        self.assertFalse(fail_alert["inbox_received"])
        self.assertFalse(fail_alert["rendered_in_ui"])
        self.assertFalse(fail_alert["notification_delivered"])

        # 5. GET /overview entrega alertas validos a UI autenticada, mas NAO confirma renderizacao.
        code, ov = _http_json("GET", f"{self.base_url}/api/health-monitor/overview", headers=self.admin_headers)
        self.assertEqual(code, 200, ov)
        by_id = {item["alert_id"]: item for item in ov["alerts"]}
        self.assertEqual(by_id[a1_id]["occurrence_count"], 3)
        self.assertEqual(by_id[a1_id]["lifecycle_stage"], "delivered_to_ui")
        self.assertTrue(by_id[a1_id]["delivered_to_ui"])
        self.assertFalse(by_id[a1_id]["rendered_in_ui"])
        self.assertFalse(by_id[a1_id]["notification_delivered"])
        self.assertEqual(ov["circuit_breakers"]["api_provider"]["state"], "open")
        self.assertTrue(ov["render_pending_count"] >= 2)
        self.assertEqual(ov["delivery_failed_count"], 1)

        # 6. confirm-rendered com receipt_id errado ou alerta com falha deve ser rejeitado.
        code, bad_confirm = _http_json(
            "POST",
            f"{self.base_url}/api/health-monitor/confirm-rendered",
            body={
                "alerts": [
                    {"alert_id": a1_id, "receipt_id": "invalid-receipt"},
                    {"alert_id": fail_alert["alert_id"], "receipt_id": "fake"},
                ]
            },
            headers=self.admin_headers,
        )
        self.assertEqual(code, 200, bad_confirm)
        self.assertEqual(bad_confirm["confirmed_count"], 0)
        self.assertEqual(len(bad_confirm["rejected"]), 2)

        # Sem confirmacao valida, o alerta permanece pendente de renderizacao.
        code, ov_pending = _http_json("GET", f"{self.base_url}/api/health-monitor/overview", headers=self.admin_headers)
        self.assertEqual(code, 200)
        self.assertFalse(next(a for a in ov_pending["alerts"] if a["alert_id"] == a1_id)["rendered_in_ui"])

        # 7. confirm-rendered valido marca renderizado, mas NAO marca ciencia do fundador.
        code, conf = _http_json(
            "POST",
            f"{self.base_url}/api/health-monitor/confirm-rendered",
            body={
                "alerts": [{"alert_id": a1_id, "receipt_id": a1_receipt}],
                "surface": "painel_soberano_saude",
            },
            headers=self.admin_headers,
        )
        self.assertEqual(code, 200, conf)
        self.assertEqual(conf["confirmed_count"], 1)
        rendered_item = conf["confirmed"][0]
        self.assertEqual(rendered_item["lifecycle_stage"], "rendered_in_ui")
        self.assertTrue(rendered_item["rendered_in_ui"])
        self.assertTrue(rendered_item["notification_delivered"])
        self.assertFalse(rendered_item["acknowledged"])

        # 8. Ciencia explicita do fundador preserva timestamps anteriores.
        code, ack = _http_json(
            "POST",
            f"{self.base_url}/api/health-monitor/acknowledge",
            body={"alert_id": a1_id},
            headers=self.admin_headers,
        )
        self.assertEqual(code, 200, ack)
        acked = ack["alert"]
        self.assertTrue(acked["acknowledged"])
        self.assertEqual(acked["lifecycle_stage"], "acknowledged")
        self.assertIsNotNone(acked["delivered_to_ui_at_epoch"])
        self.assertIsNotNone(acked["rendered_in_ui_at_epoch"])
        self.assertIsNotNone(acked["acknowledged_at_epoch"])

        # 9. Recuperacao antes do cooldown (1020 -> 1040) leva CB a half_open e encerra incidentes.
        code, r_rec = _http_json(
            "POST",
            f"{self.base_url}/api/health-monitor/evaluate",
            body={
                "provider_id": "api_provider",
                "component": "gateway",
                "available": True,
                "latency_ms": 400,
                "quota_used_ratio": 0.2,
                "observed_at_epoch": 1040.0,
            },
            headers=self.admin_headers,
        )
        self.assertEqual(code, 200, r_rec)
        self.assertEqual(len(r_rec["recoveries"]), 2)
        self.assertEqual(r_rec["circuit_breakers"]["api_provider"]["state"], "half_open")
        self.assertEqual(r_rec["active_incidents_count"], 1)  # failing_provider ainda ativo

        # Nova avaliacao saudavel apos cooldown fecha CB completamente.
        code, r_closed = _http_json(
            "POST",
            f"{self.base_url}/api/health-monitor/evaluate",
            body={
                "provider_id": "api_provider",
                "component": "gateway",
                "available": True,
                "latency_ms": 380,
                "quota_used_ratio": 0.2,
                "observed_at_epoch": 1150.0,
            },
            headers=self.admin_headers,
        )
        self.assertEqual(code, 200, r_closed)
        self.assertEqual(r_closed["circuit_breakers"]["api_provider"]["state"], "closed")

        # 10. Reincidencia apos recuperacao gera NOVO alerta (occurrence_count=1, alert_id novo).
        code, r_re = _http_json(
            "POST",
            f"{self.base_url}/api/health-monitor/evaluate",
            body={
                "provider_id": "api_provider",
                "component": "gateway",
                "available": True,
                "latency_ms": 3400,
                "observed_at_epoch": 1200.0,
            },
            headers=self.admin_headers,
        )
        self.assertEqual(code, 200, r_re)
        self.assertEqual(len(r_re["alerts_emitted"]), 1)
        re_alert = r_re["alerts_emitted"][0]
        self.assertNotEqual(re_alert["alert_id"], a1_id)
        self.assertEqual(re_alert["occurrence_count"], 1)

        # Audit ledger mantem historico completo da sessao.
        code, ov_end = _http_json("GET", f"{self.base_url}/api/health-monitor/overview", headers=self.admin_headers)
        self.assertEqual(code, 200)
        events = {e["event"] for e in ov_end["audit_entries"]}
        self.assertIn("alert_received_by_inbox", events)
        self.assertIn("alert_deduplicated", events)
        self.assertIn("alert_delivery_failed", events)
        self.assertIn("alert_delivered_to_ui", events)
        self.assertIn("alert_rendered_in_ui", events)
        self.assertIn("alert_acknowledged", events)
        self.assertIn("incident_recovered", events)

    def test_ui_contracts_render_confirmation_and_mobile_badge(self) -> None:
        health_ui = (REPO_ROOT / "src" / "components" / "HealthMonitorSection.tsx").read_text(encoding="utf-8")
        app_tsx = (REPO_ROOT / "src" / "App.tsx").read_text(encoding="utf-8")

        self.assertIn("/api/health-monitor/confirm-rendered", health_ui)
        self.assertIn("data-health-alert-id", health_ui)
        self.assertIn("data-receipt-id", health_ui)
        self.assertIn("listContainerRef", health_ui)

        # Ambas as navegacoes (desktop e mobile) exibem o contador de avisos nao reconhecidos.
        badge_expr = "`${item.label} (${healthUnackCount})`"
        self.assertEqual(app_tsx.count(badge_expr), 2)


if __name__ == "__main__":
    unittest.main()
