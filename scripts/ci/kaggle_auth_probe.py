#!/usr/bin/env python3
"""Sonda somente leitura para autenticação na API oficial do Kaggle.

Localização oficial após promoção na raiz do repositório:
  scripts/ci/kaggle_auth_probe.py

Regras de segurança:
- Lê `KAGGLE_API_TOKEN` exclusivamente da memória (`os.environ`).
- Valida o valor ORIGINAL recebido (antes de qualquer normalização; nunca faz `.strip()`).
- Rejeita espaços (inclusive nas extremidades), caracteres de controle e não-ASCII.
- Nunca imprime, grava em arquivo, registra em log ou devolve o valor do token.
- Não segue redirecionamentos HTTP (evita encaminhar `Authorization`).
- Exige HTTP 200 com JSON válido em um dos dois formatos oficiais de `GET /api/v1/kernels/list`:
  (1) array JSON na raiz (`[]` ou lista de objetos kernel com `ref` não vazio e `title` string),
      conforme observado na resposta REST real de `www.kaggle.com/api/v1/kernels/list`; ou
  (2) objeto `ApiListKernelsResponse` (`{"kernels": [...]}`, com `"nextPageToken"` string opcional).
- Rejeita objeto vazio (`{}`), paginação sem `"kernels"`, tipos inesperados e itens malformados.
- Detecta explicitamente envelopes de erro dentro de HTTP 200 antes da validação estrutural.
- Emite apenas diagnóstico estrutural sanitizado (tipos, contagens e nomes de chaves sanitizados),
  nunca valores, referências, títulos, mensagens de erro, cookies, cabeçalhos ou tokens.
- Realiza exclusivamente uma requisição HTTP GET somente leitura.
- Não cria, envia ou inicia notebooks/kernels no Kaggle.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from typing import Any

READ_ONLY_HOST = "www.kaggle.com"
READ_ONLY_PATH = "/api/v1/kernels/list"
READ_ONLY_QUERY = "group=PROFILE&page=1&pageSize=1"
READ_ONLY_ENDPOINT = f"https://{READ_ONLY_HOST}{READ_ONLY_PATH}?{READ_ONLY_QUERY}"
TIMEOUT_SECONDS = 15
_MAX_DIAG_KEYS = 20
_MAX_DIAG_KEY_LEN = 64
_BEARER_RE = re.compile(r"(?i)bearer\s+\S+")
_KGAT_RE = re.compile(r"(?i)kgat_[a-z0-9_-]*")
_COOKIE_HEADER_RE = re.compile(r"(?i)\b(set-cookie|cookie)\s*:\s*[^\r\n]*")
_SENSITIVE_KV_RE = re.compile(
    r"(?i)\b(cookie|authorization|set-cookie|x-xsrf-token)[\"']?\s*[:=]\s*"
    r"(?:[\"'][^\"'\r\n]*[\"']|(?:bearer|basic|digest|token)\s+[^\s,;}\]]+|[^\s,;}\]]+)"
)
_SAFE_KEY_CHAR_RE = re.compile(r"[^A-Za-z0-9_.-]")


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


def _redact(text: str, *secrets: str) -> str:
    safe = text
    for secret in secrets:
        if secret:
            safe = safe.replace(secret, "[REDACTED]")
    safe = _BEARER_RE.sub("Bearer [REDACTED]", safe)
    safe = _KGAT_RE.sub("KGAT_[REDACTED]", safe)
    safe = _COOKIE_HEADER_RE.sub(lambda m: f"{m.group(1)}: [REDACTED]", safe)
    safe = _SENSITIVE_KV_RE.sub(lambda m: f"{m.group(1)}=[REDACTED]", safe)
    # Remove quebras de linha e controles para evitar injeção de comandos de log no GitHub Actions.
    safe = "".join(ch if 32 <= ord(ch) <= 126 else " " for ch in safe)
    return safe[:300]


def _json_type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "str"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "dict"
    return "other"


def _is_http_error_code(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 400


def _is_error_envelope(parsed: Any) -> bool:
    """Identifica envelopes de erro em respostas HTTP 200 sem depender de valores textuais."""
    if not isinstance(parsed, dict):
        return False
    if "code" in parsed and _is_http_error_code(parsed["code"]):
        return True
    for key in ("error", "errors"):
        if key in parsed and parsed[key] not in (None, False, "", [], {}):
            return True
    return False


def _sanitize_key(key: Any, *secrets: str) -> str:
    text = str(key)
    for secret in secrets:
        if secret:
            text = text.replace(secret, "REDACTED")
    text = _BEARER_RE.sub("Bearer_REDACTED", text)
    text = _KGAT_RE.sub("KGAT_REDACTED", text)
    text = _COOKIE_HEADER_RE.sub(lambda m: f"{m.group(1)}_REDACTED", text)
    text = _SENSITIVE_KV_RE.sub(lambda m: f"{m.group(1)}_REDACTED", text)
    text = _SAFE_KEY_CHAR_RE.sub("_", text)
    return text[:_MAX_DIAG_KEY_LEN]


def _summarize_object_keys(
    obj: dict[Any, Any], *secrets: str
) -> tuple[int, list[str], dict[str, str], bool]:
    total = len(obj)
    truncated = total > _MAX_DIAG_KEYS
    keys_out: list[str] = []
    types_out: dict[str, str] = {}
    for raw_key in list(obj.keys())[:_MAX_DIAG_KEYS]:
        clean = _sanitize_key(raw_key, *secrets)
        if clean in types_out:
            suffix = 2
            while f"{clean}_{suffix}" in types_out:
                suffix += 1
            tail = f"_{suffix}"
            clean = f"{clean[: _MAX_DIAG_KEY_LEN - len(tail)]}{tail}"
        keys_out.append(clean)
        types_out[clean] = _json_type_name(obj[raw_key])
    return total, keys_out, types_out, truncated


def _emit_list_diagnostics(items: list[Any], *secrets: str) -> None:
    print(f"list_length={len(items)}")
    if not items:
        return
    first = items[0]
    print(f"first_item_type={_json_type_name(first)}")
    if isinstance(first, dict):
        count, keys, key_types, truncated = _summarize_object_keys(first, *secrets)
        print(f"first_item_key_count={count}")
        print(f"first_item_keys={json.dumps(keys, ensure_ascii=True)}")
        print(f"first_item_key_types={json.dumps(key_types, ensure_ascii=True)}")
        print(f"first_item_keys_truncated={truncated}")


def _emit_structural_diagnostics(parsed: Any, *secrets: str) -> None:
    """Emite metadados estruturais seguros do JSON recebido (sem valores, mensagens ou tokens)."""
    print(f"json_root_type={_json_type_name(parsed)}")
    print(f"has_error_envelope={_is_error_envelope(parsed)}")
    if isinstance(parsed, dict):
        count, keys, key_types, truncated = _summarize_object_keys(parsed, *secrets)
        print(f"root_key_count={count}")
        print(f"root_keys={json.dumps(keys, ensure_ascii=True)}")
        print(f"root_key_types={json.dumps(key_types, ensure_ascii=True)}")
        print(f"root_keys_truncated={truncated}")
        if "code" in parsed:
            code_val = parsed["code"]
            print(f"response_code_type={_json_type_name(code_val)}")
            print(f"response_code_is_http_error={_is_http_error_code(code_val)}")
        if "kernels" in parsed:
            kernels_val = parsed["kernels"]
            print(f"kernels_field_type={_json_type_name(kernels_val)}")
            if isinstance(kernels_val, list):
                _emit_list_diagnostics(kernels_val, *secrets)
    elif isinstance(parsed, list):
        _emit_list_diagnostics(parsed, *secrets)


def _is_valid_kernel_item(item: Any) -> bool:
    if not isinstance(item, dict):
        return False
    ref = item.get("ref")
    title = item.get("title")
    if not isinstance(ref, str) or not ref.strip():
        return False
    if not isinstance(title, str):
        return False
    return True


def _classify_kernels_list_payload(parsed: Any) -> tuple[str, int, bool] | None:
    """Classifica os formatos legítimos de `GET /api/v1/kernels/list`.

    Retorna `(response_format, item_count, has_next_page_token)` quando válido, ou `None`:
    - `json_array`: resposta REST em lista na raiz (`[]` ou lista de kernels válidos).
    - `kernels_object`: envelope `ApiListKernelsResponse` com `"kernels"` (lista de kernels
      válidos) e `"nextPageToken"` opcional do tipo `str` (nunca exposto em log).

    Rejeita explicitamente `{}`, objetos genéricos, `"nextPageToken"` sem `"kernels"`,
    tipos incorretos e itens malformados.
    """
    if isinstance(parsed, list):
        if not all(_is_valid_kernel_item(item) for item in parsed):
            return None
        return ("json_array", len(parsed), False)

    if isinstance(parsed, dict) and "kernels" in parsed:
        kernels = parsed["kernels"]
        if not isinstance(kernels, list):
            return None
        if not all(_is_valid_kernel_item(item) for item in kernels):
            return None
        has_next_page_token = False
        if "nextPageToken" in parsed:
            next_token = parsed["nextPageToken"]
            if not isinstance(next_token, str):
                return None
            has_next_page_token = bool(next_token)
        return ("kernels_object", len(kernels), has_next_page_token)

    return None


def _is_valid_kernels_list_payload(parsed: Any) -> bool:
    """Valida se o JSON corresponde a um formato legítimo de `GET /api/v1/kernels/list`."""
    return _classify_kernels_list_payload(parsed) is not None


def _is_json_content_type(content_type: str | None) -> bool:
    if not content_type:
        return False
    media_type = content_type.split(";", 1)[0].strip().lower()
    return media_type == "application/json" or media_type.endswith("+json")


def _build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoRedirectHandler())


def main() -> int:
    raw = os.environ.get("KAGGLE_API_TOKEN")
    present = "KAGGLE_API_TOKEN" in os.environ
    has_value = isinstance(raw, str) and len(raw) > 0

    print("endpoint_method=GET")
    print(f"endpoint_host={READ_ONLY_HOST}")
    print(f"token_present_in_env={present}")
    print(f"token_non_empty={has_value}")
    if not has_value:
        print("status=blocked_missing_secret")
        print("detail=Configure KAGGLE_API_TOKEN em GitHub Actions Secrets (nunca no código ou logs).")
        return 1

    # Validação estrita do valor ORIGINAL, sem `.strip()` nem qualquer correção automática.
    token = raw
    has_edge_whitespace = token[0].isspace() or token[-1].isspace()
    has_invalid_chars = any(ord(ch) < 33 or ord(ch) > 126 for ch in token)
    is_modern_prefix = token.startswith("KGAT_")
    print(f"token_matches_modern_kgat_prefix={is_modern_prefix}")
    print(f"token_has_leading_or_trailing_whitespace={has_edge_whitespace}")
    print(f"token_contains_invalid_or_whitespace_chars={has_invalid_chars}")

    if has_invalid_chars:
        print("status=invalid_token_format")
        print(
            "detail=Token original contém espaços (inclusive nas extremidades), "
            "caracteres de controle ou não-ASCII; nenhuma normalização foi aplicada."
        )
        return 1

    opener = _build_opener()
    req = urllib.request.Request(
        READ_ONLY_ENDPOINT,
        method="GET",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": "eda-kaggle-worker-auth-probe/1.0",
        },
    )

    try:
        with opener.open(req, timeout=TIMEOUT_SECONDS) as resp:
            status_code = getattr(resp, "status", None)
            if status_code is None and hasattr(resp, "getcode"):
                status_code = resp.getcode()
            content_type = resp.headers.get("Content-Type") if getattr(resp, "headers", None) else None
            ct_is_json = _is_json_content_type(content_type)
            body = resp.read().decode("utf-8", errors="replace")

            print(f"http_status={status_code}")
            print(f"content_type_is_json={ct_is_json}")

            if status_code != 200:
                print("status=unexpected_http_status")
                print("detail=Apenas HTTP 200 com JSON válido de kernels/list confirma autenticação.")
                return 1

            if not ct_is_json:
                print("status=unexpected_content_type")
                print("detail=Resposta HTTP 200 não declarou Content-Type JSON.")
                return 1

            try:
                parsed = json.loads(body)
            except json.JSONDecodeError:
                print("status=invalid_json_response")
                print("detail=Resposta HTTP 200 não contém JSON válido.")
                return 1

            if _is_error_envelope(parsed):
                print("structure_valid=False")
                _emit_structural_diagnostics(parsed, token)
                print("status=api_error_in_http_200")
                print(
                    "detail=Resposta HTTP 200 contém envelope de erro JSON; "
                    "autenticação não foi confirmada (valores omitidos por segurança)."
                )
                return 1

            classification = _classify_kernels_list_payload(parsed)
            structure_valid = classification is not None
            print(f"structure_valid={structure_valid}")
            if classification is None:
                _emit_structural_diagnostics(parsed, token)
                print("status=unexpected_response_structure")
                print(
                    "detail=JSON recebido não corresponde à resposta REST em array ([...]) nem a "
                    "ApiListKernelsResponse ({'kernels': [...]}) de /api/v1/kernels/list."
                )
                return 1

            response_format, item_count, has_next_page_token = classification
            result_kind = "empty" if item_count == 0 else "non_empty"
            print(f"response_format={response_format}")
            print(f"returned_items={item_count}")
            print(f"result_kind={result_kind}")
            print(f"has_next_page_token={has_next_page_token}")
            print("status=authenticated_read_only_ok")
            return 0
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            err_body = ""
        safe_body = _redact(err_body, token)
        print(f"http_status={exc.code}")
        print(f"http_reason={_redact(str(exc.reason), token)}")
        print(f"response_excerpt={safe_body!r}")
        print("status=authentication_failed")
        return 1
    except Exception as exc:
        print(f"error_type={type(exc).__name__}")
        print(f"error_message={_redact(str(exc), token)}")
        print("status=network_or_runtime_error")
        return 1


if __name__ == "__main__":
    sys.exit(main())
