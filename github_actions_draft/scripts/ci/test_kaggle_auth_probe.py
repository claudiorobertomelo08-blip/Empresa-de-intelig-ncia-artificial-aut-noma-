"""Testes automatizados da sonda somente leitura `kaggle_auth_probe.py`.

Todos os testes usam respostas simuladas em memória e tokens fictícios sintéticos.
Nenhuma chamada real à API do Kaggle é executada e nenhum segredo é impresso ou gravado.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock

PROBE_PATH = Path(__file__).resolve().parent / "kaggle_auth_probe.py"
_SPEC = importlib.util.spec_from_file_location("kaggle_auth_probe", PROBE_PATH)
assert _SPEC is not None and _SPEC.loader is not None
probe = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(probe)

FAKE_VALID_TOKEN = "KGAT_synthetic_dummy_token_do_not_use_999"


class _FakeHeaders:
    def __init__(self, content_type: str | None) -> None:
        self._content_type = content_type

    def get(self, name: str, default: str | None = None) -> str | None:
        if name.lower() == "content-type":
            return self._content_type if self._content_type is not None else default
        return default


class _FakeHTTPResponse:
    def __init__(
        self,
        body: bytes,
        *,
        status: int = 200,
        content_type: str | None = "application/json; charset=utf-8",
    ) -> None:
        self._body = body
        self.status = status
        self.headers = _FakeHeaders(content_type)

    def read(self) -> bytes:
        return self._body

    def getcode(self) -> int:
        return self.status

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class _FakeOpener:
    def __init__(self, outcome: _FakeHTTPResponse | Exception) -> None:
        self._outcome = outcome
        self.calls = 0
        self.last_request = None

    def open(self, req, timeout: int = 15):
        self.calls += 1
        self.last_request = req
        if isinstance(self._outcome, Exception):
            raise self._outcome
        return self._outcome


class TestKaggleAuthProbe(unittest.TestCase):
    def _run_probe(self, env_token: str | None, opener: _FakeOpener) -> tuple[int, str, str]:
        env = dict(os.environ)
        if env_token is None:
            env.pop("KAGGLE_API_TOKEN", None)
        else:
            env["KAGGLE_API_TOKEN"] = env_token

        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with (
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch.object(probe, "_build_opener", return_value=opener),
            contextlib.redirect_stdout(out_buf),
            contextlib.redirect_stderr(err_buf),
        ):
            rc = probe.main()

        stdout = out_buf.getvalue()
        stderr = err_buf.getvalue()
        if env_token and env_token.strip():
            self.assertNotIn(env_token, stdout)
            self.assertNotIn(env_token, stderr)
            self.assertNotIn(env_token.strip(), stdout)
            self.assertNotIn(env_token.strip(), stderr)
        return rc, stdout, stderr

    def test_http_200_valid_json_expected_structure_succeeds(self) -> None:
        payload = json.dumps(
            {"kernels": [{"id": 123, "ref": "owner/sample-notebook", "title": "Sample"}]}
        ).encode("utf-8")
        opener = _FakeOpener(_FakeHTTPResponse(payload, status=200, content_type="application/json; charset=utf-8"))
        rc, stdout, _ = self._run_probe(FAKE_VALID_TOKEN, opener)
        self.assertEqual(rc, 0)
        self.assertEqual(opener.calls, 1)
        self.assertIn("status=authenticated_read_only_ok", stdout)
        self.assertIn("returned_items=1", stdout)
        self.assertNotIn("sample-notebook", stdout)

    def test_http_200_empty_kernels_list_succeeds(self) -> None:
        opener = _FakeOpener(_FakeHTTPResponse(b'{"kernels": []}', status=200, content_type="application/json"))
        rc, stdout, _ = self._run_probe(FAKE_VALID_TOKEN, opener)
        self.assertEqual(rc, 0)
        self.assertEqual(opener.calls, 1)
        self.assertIn("status=authenticated_read_only_ok", stdout)
        self.assertIn("returned_items=0", stdout)

    def test_request_uses_official_get_host_path_and_query_params(self) -> None:
        opener = _FakeOpener(_FakeHTTPResponse(b'{"kernels": []}', status=200, content_type="application/json"))
        rc, _, _ = self._run_probe(FAKE_VALID_TOKEN, opener)
        self.assertEqual(rc, 0)
        self.assertEqual(opener.calls, 1)
        req = opener.last_request
        self.assertIsNotNone(req)
        self.assertEqual(req.get_method(), "GET")
        parsed = urllib.parse.urlsplit(req.full_url)
        self.assertEqual(parsed.scheme, "https")
        self.assertEqual(parsed.netloc, "www.kaggle.com")
        self.assertEqual(parsed.path, "/api/v1/kernels/list")
        self.assertEqual(
            urllib.parse.parse_qs(parsed.query, strict_parsing=True),
            {"group": ["PROFILE"], "page": ["1"], "pageSize": ["1"]},
        )
        auth_header = req.get_header("Authorization")
        self.assertEqual(auth_header, f"Bearer {FAKE_VALID_TOKEN}")
        self.assertEqual(req.get_header("Accept"), "application/json")

    def test_http_200_html_fails(self) -> None:
        html = b"<!doctype html><html><body>Please sign in</body></html>"
        opener = _FakeOpener(_FakeHTTPResponse(html, status=200, content_type="text/html; charset=utf-8"))
        rc, stdout, _ = self._run_probe(FAKE_VALID_TOKEN, opener)
        self.assertEqual(rc, 1)
        self.assertEqual(opener.calls, 1)
        self.assertIn("status=unexpected_content_type", stdout)
        self.assertNotIn("authenticated_read_only_ok", stdout)

    def test_http_200_invalid_json_fails(self) -> None:
        opener = _FakeOpener(_FakeHTTPResponse(b"{not valid json", status=200, content_type="application/json"))
        rc, stdout, _ = self._run_probe(FAKE_VALID_TOKEN, opener)
        self.assertEqual(rc, 1)
        self.assertEqual(opener.calls, 1)
        self.assertIn("status=invalid_json_response", stdout)
        self.assertNotIn("authenticated_read_only_ok", stdout)

    def test_http_200_unexpected_json_structures_fail(self) -> None:
        bad_payloads = [
            b"[]",
            b'[{"ref": "owner/sample", "title": "RootListNotObject"}]',
            b'{"status": "ok"}',
            b'{"kernels": null}',
            b'{"kernels": "not-a-list"}',
            b'{"kernels": {}}',
            b'{"kernels": ["not-a-dict"]}',
            b'{"kernels": [{}]}',
            b'{"kernels": [{"ref": "", "title": "EmptyRef"}]}',
            b'{"kernels": [{"ref": "   ", "title": "BlankRef"}]}',
            b'{"kernels": [{"ref": 123, "title": "NonStringRef"}]}',
            b'{"kernels": [{"ref": "owner/slug"}]}',
            b'{"kernels": [{"ref": "owner/slug", "title": 456}]}',
            b"123",
        ]
        for body in bad_payloads:
            with self.subTest(body=body):
                opener = _FakeOpener(_FakeHTTPResponse(body, status=200, content_type="application/json"))
                rc, stdout, _ = self._run_probe(FAKE_VALID_TOKEN, opener)
                self.assertEqual(rc, 1)
                self.assertEqual(opener.calls, 1)
                self.assertIn("status=unexpected_response_structure", stdout)
                self.assertNotIn("authenticated_read_only_ok", stdout)

    def test_http_204_does_not_succeed(self) -> None:
        opener = _FakeOpener(_FakeHTTPResponse(b"[]", status=204, content_type="application/json"))
        rc, stdout, _ = self._run_probe(FAKE_VALID_TOKEN, opener)
        self.assertEqual(rc, 1)
        self.assertIn("status=unexpected_http_status", stdout)

    def test_token_with_leading_space_blocked_before_network(self) -> None:
        opener = _FakeOpener(_FakeHTTPResponse(b"[]"))
        rc, stdout, _ = self._run_probe(f" {FAKE_VALID_TOKEN}", opener)
        self.assertEqual(rc, 1)
        self.assertEqual(opener.calls, 0)
        self.assertIn("token_has_leading_or_trailing_whitespace=True", stdout)
        self.assertIn("status=invalid_token_format", stdout)

    def test_token_with_trailing_space_blocked_before_network(self) -> None:
        opener = _FakeOpener(_FakeHTTPResponse(b"[]"))
        rc, stdout, _ = self._run_probe(f"{FAKE_VALID_TOKEN} ", opener)
        self.assertEqual(rc, 1)
        self.assertEqual(opener.calls, 0)
        self.assertIn("token_has_leading_or_trailing_whitespace=True", stdout)
        self.assertIn("status=invalid_token_format", stdout)

    def test_token_with_control_or_non_ascii_chars_blocked_before_network(self) -> None:
        bad_tokens = [
            f"{FAKE_VALID_TOKEN}\n",
            f"\t{FAKE_VALID_TOKEN}",
            "KGAT_ctrl\rvalue",
            "KGAT_ctrl\x1bvalue",
            "KGAT_mid space",
            "KGAT_não_ascii",
        ]
        for bad in bad_tokens:
            with self.subTest(kind=repr(bad[:8])):
                opener = _FakeOpener(_FakeHTTPResponse(b"[]"))
                rc, stdout, _ = self._run_probe(bad, opener)
                self.assertEqual(rc, 1)
                self.assertEqual(opener.calls, 0)
                self.assertIn("status=invalid_token_format", stdout)

        # NUL byte não cabe em os.environ no Linux; valida defensivamente via dict em memória.
        opener = _FakeOpener(_FakeHTTPResponse(b"[]"))
        out_buf = io.StringIO()
        with (
            mock.patch.object(probe.os, "environ", {"KAGGLE_API_TOKEN": "KGAT_ctrl\x00value"}),
            mock.patch.object(probe, "_build_opener", return_value=opener),
            contextlib.redirect_stdout(out_buf),
        ):
            rc = probe.main()
        self.assertEqual(rc, 1)
        self.assertEqual(opener.calls, 0)
        self.assertIn("status=invalid_token_format", out_buf.getvalue())
        self.assertNotIn("KGAT_ctrl", out_buf.getvalue())

    def test_missing_and_empty_token_blocked_before_network(self) -> None:
        for val in (None, ""):
            with self.subTest(val=val):
                opener = _FakeOpener(_FakeHTTPResponse(b"[]"))
                rc, stdout, _ = self._run_probe(val, opener)
                self.assertEqual(rc, 1)
                self.assertEqual(opener.calls, 0)
                self.assertIn("status=blocked_missing_secret", stdout)

    def test_http_error_redacts_echoed_token_and_bearer(self) -> None:
        body = f"bad auth {FAKE_VALID_TOKEN} and Bearer another_secret\n::error::inj".encode("utf-8")
        err = urllib.error.HTTPError(
            probe.READ_ONLY_ENDPOINT,
            401,
            f"Unauthorized {FAKE_VALID_TOKEN}",
            hdrs=None,  # type: ignore[arg-type]
            fp=io.BytesIO(body),
        )
        opener = _FakeOpener(err)
        rc, stdout, _ = self._run_probe(FAKE_VALID_TOKEN, opener)
        self.assertEqual(rc, 1)
        self.assertIn("status=authentication_failed", stdout)
        self.assertIn("[REDACTED]", stdout)
        self.assertNotIn("another_secret", stdout)
        self.assertNotIn("\n::error::", stdout)

    def test_redirect_handler_blocks_redirects(self) -> None:
        handler = probe._NoRedirectHandler()
        self.assertIsNone(handler.redirect_request(None, None, 302, "Found", {}, "https://evil.example/"))


if __name__ == "__main__":
    unittest.main()
