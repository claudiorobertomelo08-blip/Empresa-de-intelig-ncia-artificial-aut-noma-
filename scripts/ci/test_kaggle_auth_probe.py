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
        self.assertIn("response_format=kernels_object", stdout)
        self.assertIn("returned_items=1", stdout)
        self.assertIn("result_kind=non_empty", stdout)
        self.assertIn("has_next_page_token=False", stdout)
        self.assertNotIn("sample-notebook", stdout)

    def test_http_200_empty_kernels_list_succeeds(self) -> None:
        opener = _FakeOpener(_FakeHTTPResponse(b'{"kernels": []}', status=200, content_type="application/json"))
        rc, stdout, _ = self._run_probe(FAKE_VALID_TOKEN, opener)
        self.assertEqual(rc, 0)
        self.assertEqual(opener.calls, 1)
        self.assertIn("status=authenticated_read_only_ok", stdout)
        self.assertIn("response_format=kernels_object", stdout)
        self.assertIn("returned_items=0", stdout)
        self.assertIn("result_kind=empty", stdout)
        self.assertIn("has_next_page_token=False", stdout)

    def test_http_200_empty_json_array_succeeds(self) -> None:
        opener = _FakeOpener(_FakeHTTPResponse(b"[]", status=200, content_type="application/json; charset=utf-8"))
        rc, stdout, _ = self._run_probe(FAKE_VALID_TOKEN, opener)
        self.assertEqual(rc, 0)
        self.assertEqual(opener.calls, 1)
        self.assertIn("structure_valid=True", stdout)
        self.assertIn("response_format=json_array", stdout)
        self.assertIn("returned_items=0", stdout)
        self.assertIn("result_kind=empty", stdout)
        self.assertIn("has_next_page_token=False", stdout)
        self.assertIn("status=authenticated_read_only_ok", stdout)

    def test_http_200_root_array_with_valid_kernels_succeeds(self) -> None:
        payload = json.dumps(
            [
                {"id": 10, "ref": "owner/secret-notebook-1", "title": "Secret One"},
                {"id": 11, "ref": "owner/secret-notebook-2", "title": ""},
            ]
        ).encode("utf-8")
        opener = _FakeOpener(_FakeHTTPResponse(payload, status=200, content_type="application/json"))
        rc, stdout, stderr = self._run_probe(FAKE_VALID_TOKEN, opener)
        self.assertEqual(rc, 0)
        self.assertEqual(opener.calls, 1)
        self.assertIn("structure_valid=True", stdout)
        self.assertIn("response_format=json_array", stdout)
        self.assertIn("returned_items=2", stdout)
        self.assertIn("result_kind=non_empty", stdout)
        self.assertIn("has_next_page_token=False", stdout)
        self.assertIn("status=authenticated_read_only_ok", stdout)
        for forbidden in ("secret-notebook-1", "secret-notebook-2", "Secret One"):
            self.assertNotIn(forbidden, stdout)
            self.assertNotIn(forbidden, stderr)

    def test_http_200_kernels_object_pagination_succeeds_without_leaking_token(self) -> None:
        cases = [
            ({"kernels": [], "nextPageToken": "secret_page_tok_empty"}, 0, "empty", True),
            (
                {"kernels": [{"ref": "owner/secret-nb", "title": "Secret Title"}], "nextPageToken": "secret_page_tok_full"},
                1,
                "non_empty",
                True,
            ),
            ({"kernels": [], "nextPageToken": ""}, 0, "empty", False),
        ]
        for payload_obj, expected_count, expected_kind, expected_has_next in cases:
            with self.subTest(kind=expected_kind, has_next=expected_has_next):
                body = json.dumps(payload_obj).encode("utf-8")
                opener = _FakeOpener(_FakeHTTPResponse(body, status=200, content_type="application/json"))
                rc, stdout, stderr = self._run_probe(FAKE_VALID_TOKEN, opener)
                self.assertEqual(rc, 0)
                self.assertIn("response_format=kernels_object", stdout)
                self.assertIn(f"returned_items={expected_count}", stdout)
                self.assertIn(f"result_kind={expected_kind}", stdout)
                self.assertIn(f"has_next_page_token={expected_has_next}", stdout)
                self.assertIn("status=authenticated_read_only_ok", stdout)
                for forbidden in ("secret_page_tok_empty", "secret_page_tok_full", "secret-nb", "Secret Title"):
                    self.assertNotIn(forbidden, stdout)
                    self.assertNotIn(forbidden, stderr)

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
            b'["not-a-dict"]',
            b"[{}]",
            b'[{"ref": "", "title": "EmptyRef"}]',
            b'[{"ref": "   ", "title": "BlankRef"}]',
            b'[{"ref": 123, "title": "NonStringRef"}]',
            b'[{"ref": "owner/slug"}]',
            b'[{"ref": "owner/slug", "title": 456}]',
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
            b'{"kernels": [], "nextPageToken": 123}',
            b'{"kernels": [], "nextPageToken": null}',
            b'{"kernels": [], "nextPageToken": []}',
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

    def test_http_200_error_envelopes_fail_without_leaking_values(self) -> None:
        cases = [
            ({"code": 401, "message": "secret_msg_401"}, True),
            ({"code": 500, "message": "internal_secret_500"}, True),
            ({"error": "secret_err_text"}, False),
            ({"error": {"detail": "nested_secret_err"}}, False),
            ({"errors": ["list_secret_err"]}, False),
            ({"kernels": [], "error": "Unauthorized_secret"}, False),
            ({"kernels": [], "nextPageToken": "page_tok_err", "error": "Unauthorized_secret"}, False),
            ({"kernels": [{"ref": "owner/secret-nb", "title": "SecretTitle"}], "code": 403}, True),
        ]
        secrets_to_hide = [
            "secret_msg_401",
            "internal_secret_500",
            "secret_err_text",
            "nested_secret_err",
            "list_secret_err",
            "Unauthorized_secret",
            "page_tok_err",
            "secret-nb",
            "SecretTitle",
        ]
        for payload_obj, has_code in cases:
            with self.subTest(keys=sorted(payload_obj.keys())):
                body = json.dumps(payload_obj).encode("utf-8")
                opener = _FakeOpener(_FakeHTTPResponse(body, status=200, content_type="application/json"))
                rc, stdout, stderr = self._run_probe(FAKE_VALID_TOKEN, opener)
                self.assertEqual(rc, 1)
                self.assertIn("structure_valid=False", stdout)
                self.assertIn("has_error_envelope=True", stdout)
                self.assertIn("status=api_error_in_http_200", stdout)
                self.assertNotIn("authenticated_read_only_ok", stdout)
                if has_code:
                    self.assertIn("response_code_type=int", stdout)
                    self.assertIn("response_code_is_http_error=True", stdout)
                for leaked in secrets_to_hide:
                    self.assertNotIn(leaked, stdout)
                    self.assertNotIn(leaked, stderr)

    def test_http_200_boolean_and_non_error_code_handling(self) -> None:
        cases = [
            ({"code": True, "message": "secret_bool_true"}, "bool"),
            ({"code": False, "message": "secret_bool_false"}, "bool"),
            ({"code": 200, "message": "secret_int_200"}, "int"),
            ({"code": "401", "message": "secret_str_401"}, "str"),
            ({"code": 400.0, "message": "secret_float_400"}, "float"),
        ]
        for payload_obj, expected_type in cases:
            with self.subTest(code=payload_obj["code"], code_type=expected_type):
                body = json.dumps(payload_obj).encode("utf-8")
                opener = _FakeOpener(_FakeHTTPResponse(body, status=200, content_type="application/json"))
                rc, stdout, stderr = self._run_probe(FAKE_VALID_TOKEN, opener)
                self.assertEqual(rc, 1)
                self.assertIn("has_error_envelope=False", stdout)
                self.assertIn(f"response_code_type={expected_type}", stdout)
                self.assertIn("response_code_is_http_error=False", stdout)
                self.assertIn("status=unexpected_response_structure", stdout)
                self.assertNotIn(payload_obj["message"], stdout)
                self.assertNotIn(payload_obj["message"], stderr)

    def test_error_envelope_empty_values_not_classified_as_api_error(self) -> None:
        cases = [
            {"error": ""},
            {"error": None},
            {"error": False},
            {"errors": []},
            {"error": {}},
        ]
        for payload_obj in cases:
            with self.subTest(payload=payload_obj):
                body = json.dumps(payload_obj).encode("utf-8")
                opener = _FakeOpener(_FakeHTTPResponse(body, status=200, content_type="application/json"))
                rc, stdout, _ = self._run_probe(FAKE_VALID_TOKEN, opener)
                self.assertEqual(rc, 1)
                self.assertIn("has_error_envelope=False", stdout)
                self.assertIn("status=unexpected_response_structure", stdout)

    def test_http_200_empty_dict_and_next_page_token_diagnostics(self) -> None:
        opener = _FakeOpener(_FakeHTTPResponse(b"{}", status=200, content_type="application/json"))
        rc, stdout, _ = self._run_probe(FAKE_VALID_TOKEN, opener)
        self.assertEqual(rc, 1)
        self.assertIn("status=unexpected_response_structure", stdout)
        self.assertIn("json_root_type=dict", stdout)
        self.assertIn("root_key_count=0", stdout)
        self.assertIn("root_keys=[]", stdout)
        self.assertIn("root_key_types={}", stdout)
        self.assertIn("root_keys_truncated=False", stdout)

        body = json.dumps({"nextPageToken": "opaque_secret_page_tok"}).encode("utf-8")
        opener = _FakeOpener(_FakeHTTPResponse(body, status=200, content_type="application/json"))
        rc, stdout, stderr = self._run_probe(FAKE_VALID_TOKEN, opener)
        self.assertEqual(rc, 1)
        self.assertIn("status=unexpected_response_structure", stdout)
        self.assertIn("root_key_count=1", stdout)
        self.assertIn('root_keys=["nextPageToken"]', stdout)
        self.assertIn('root_key_types={"nextPageToken": "str"}', stdout)
        self.assertNotIn("opaque_secret_page_tok", stdout)
        self.assertNotIn("opaque_secret_page_tok", stderr)

    def test_http_200_root_list_diagnostics_without_leaking_values(self) -> None:
        body = json.dumps([{"ref": "owner/secret-nb", "title": None}]).encode("utf-8")
        opener = _FakeOpener(_FakeHTTPResponse(body, status=200, content_type="application/json"))
        rc, stdout, stderr = self._run_probe(FAKE_VALID_TOKEN, opener)
        self.assertEqual(rc, 1)
        self.assertIn("status=unexpected_response_structure", stdout)
        self.assertIn("json_root_type=list", stdout)
        self.assertIn("list_length=1", stdout)
        self.assertIn("first_item_type=dict", stdout)
        self.assertIn("first_item_key_count=2", stdout)
        self.assertIn('first_item_keys=["ref", "title"]', stdout)
        self.assertIn('first_item_key_types={"ref": "str", "title": "null"}', stdout)
        self.assertNotIn("secret-nb", stdout)
        self.assertNotIn("secret-nb", stderr)

    def test_http_200_malformed_kernels_items_emit_safe_diagnostics(self) -> None:
        cases = [
            ({"kernels": [{"ref": "owner/private-slug"}]}, 'first_item_keys=["ref"]', 'first_item_key_types={"ref": "str"}'),
            (
                {"kernels": [{"ref": "owner/private-slug", "title": None}]},
                'first_item_keys=["ref", "title"]',
                'first_item_key_types={"ref": "str", "title": "null"}',
            ),
            (
                {"kernels": [{"ref": 12345, "title": "TopSecret"}]},
                'first_item_keys=["ref", "title"]',
                'first_item_key_types={"ref": "int", "title": "str"}',
            ),
        ]
        for payload_obj, expected_keys, expected_types in cases:
            with self.subTest(payload=payload_obj):
                body = json.dumps(payload_obj).encode("utf-8")
                opener = _FakeOpener(_FakeHTTPResponse(body, status=200, content_type="application/json"))
                rc, stdout, stderr = self._run_probe(FAKE_VALID_TOKEN, opener)
                self.assertEqual(rc, 1)
                self.assertIn("status=unexpected_response_structure", stdout)
                self.assertIn("kernels_field_type=list", stdout)
                self.assertIn("list_length=1", stdout)
                self.assertIn("first_item_type=dict", stdout)
                self.assertIn(expected_keys, stdout)
                self.assertIn(expected_types, stdout)
                for secret_val in ("private-slug", "12345", "TopSecret"):
                    self.assertNotIn(secret_val, stdout)
                    self.assertNotIn(secret_val, stderr)

    def test_http_200_key_sanitization_truncation_and_injection_protection(self) -> None:
        payload_obj: dict[str, object] = {
            "bad\n::error::inj": "val_inj",
            "KGAT_secret_in_key": "val_kgat",
            "Bearer tok_in_key": "val_bearer",
            "Cookie=sess_secret": "val_cookie",
            "X-XSRF-Token=xsrf_secret": "val_xsrf",
            "ansi\x1b[31mred": "val_ansi",
            "\u0430dmin_key": "val_unicode",
            "a:b": 1,
            "a;b": "two",
            "k" * 90: "val_long",
        }
        for i in range(15):
            payload_obj[f"extra_{i}"] = i
        body = json.dumps(payload_obj).encode("utf-8")
        opener = _FakeOpener(_FakeHTTPResponse(body, status=200, content_type="application/json"))
        rc, stdout, stderr = self._run_probe(FAKE_VALID_TOKEN, opener)
        self.assertEqual(rc, 1)
        self.assertIn("status=unexpected_response_structure", stdout)
        self.assertIn("root_key_count=25", stdout)
        self.assertIn("root_keys_truncated=True", stdout)

        keys_line = next(line for line in stdout.splitlines() if line.startswith("root_keys="))
        types_line = next(line for line in stdout.splitlines() if line.startswith("root_key_types="))
        logged_keys = json.loads(keys_line.split("=", 1)[1])
        logged_types = json.loads(types_line.split("=", 1)[1])
        self.assertEqual(len(logged_keys), 20)
        self.assertEqual(len(logged_types), 20)
        for key in logged_keys:
            self.assertLessEqual(len(key), 64)
            self.assertRegex(key, r"^[A-Za-z0-9_.-]*$")

        for forbidden in (
            "::error::",
            "secret_in_key",
            "tok_in_key",
            "sess_secret",
            "xsrf_secret",
            "\x1b",
            "\u0430",
            "val_inj",
            "val_kgat",
            "val_long",
        ):
            self.assertNotIn(forbidden, stdout)
            self.assertNotIn(forbidden, stderr)

    def test_http_200_primitive_json_roots_emit_safe_type_only(self) -> None:
        cases = [
            (b"true", "bool", []),
            (b"false", "bool", []),
            (b"null", "null", []),
            (b'"secret_root_string"', "str", ["secret_root_string"]),
            (b"123456", "int", ["123456"]),
            (b"3.14159", "float", ["3.14159"]),
        ]
        for body, expected_type, forbidden_vals in cases:
            with self.subTest(body=body):
                opener = _FakeOpener(_FakeHTTPResponse(body, status=200, content_type="application/json"))
                rc, stdout, stderr = self._run_probe(FAKE_VALID_TOKEN, opener)
                self.assertEqual(rc, 1)
                self.assertIn(f"json_root_type={expected_type}", stdout)
                self.assertIn("has_error_envelope=False", stdout)
                self.assertIn("status=unexpected_response_structure", stdout)
                for forbidden in forbidden_vals:
                    self.assertNotIn(forbidden, stdout)
                    self.assertNotIn(forbidden, stderr)

    def test_http_error_redacts_cookies_headers_and_kgat(self) -> None:
        body = (
            "Cookie: sid=abc_secret; theme=dark_secret\n"
            "Set-Cookie: auth=def_secret; HttpOnly\n"
            "Authorization: Basic dXNlcjpwYXNz_secret\n"
            "X-XSRF-Token: xsrf_secret_val\n"
            "token KGAT_another_leaked_token_123\n"
            "::error::workflow_injection"
        ).encode("utf-8")
        err = urllib.error.HTTPError(
            probe.READ_ONLY_ENDPOINT,
            403,
            "Forbidden Cookie: hdr=hdr_secret",
            hdrs=None,  # type: ignore[arg-type]
            fp=io.BytesIO(body),
        )
        opener = _FakeOpener(err)
        rc, stdout, stderr = self._run_probe(FAKE_VALID_TOKEN, opener)
        self.assertEqual(rc, 1)
        self.assertIn("status=authentication_failed", stdout)
        self.assertIn("[REDACTED]", stdout)
        for forbidden in (
            "abc_secret",
            "dark_secret",
            "def_secret",
            "dXNlcjpwYXNz_secret",
            "xsrf_secret_val",
            "another_leaked_token_123",
            "hdr_secret",
            "\n::error::",
        ):
            self.assertNotIn(forbidden, stdout)
            self.assertNotIn(forbidden, stderr)


if __name__ == "__main__":
    unittest.main()
