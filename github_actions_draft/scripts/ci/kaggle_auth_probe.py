#!/usr/bin/env python3
"""Sonda somente leitura para autenticação na API oficial do Kaggle.

Draft isolado para revisão do fundador (Opção B).
Localização atual (quarentena — não ativo):
  github_actions_draft/scripts/ci/kaggle_auth_probe.py
Destino futuro no repositório oficial (somente após aprovação):
  scripts/ci/kaggle_auth_probe.py

Regras de segurança:
- Lê `KAGGLE_API_TOKEN` exclusivamente da memória (`os.environ`).
- Valida o valor ORIGINAL recebido (antes de qualquer normalização; nunca faz `.strip()`).
- Rejeita espaços (inclusive nas extremidades), caracteres de controle e não-ASCII.
- Nunca imprime, grava em arquivo, registra em log ou devolve o valor do token.
- Não segue redirecionamentos HTTP (evita encaminhar `Authorization`).
- Exige HTTP 200 com JSON válido no formato oficial `ApiListKernelsResponse` (`{"kernels": [...]}`).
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
_BEARER_RE = re.compile(r"(?i)bearer\s+\S+")


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


def _redact(text: str, *secrets: str) -> str:
    safe = text
    for secret in secrets:
        if secret:
            safe = safe.replace(secret, "[REDACTED]")
    safe = _BEARER_RE.sub("Bearer [REDACTED]", safe)
    # Remove quebras de linha e controles para evitar injeção de comandos de log no GitHub Actions.
    safe = "".join(ch if 32 <= ord(ch) <= 126 else " " for ch in safe)
    return safe[:300]


def _is_valid_kernels_list_payload(parsed: Any) -> bool:
    """Valida se o JSON corresponde ao formato oficial `ApiListKernelsResponse` de `GET /api/v1/kernels/list`.

    Estrutura esperada: objeto JSON contendo a chave `"kernels"` com uma lista de objetos kernel
    (lista `"kernels": []` é válida quando a conta autenticada não possui kernels). Quando não
    vazia, cada item precisa ser um objeto (`dict`) com `"ref"` (string não vazia) e `"title"` (string).
    """
    if not isinstance(parsed, dict) or "kernels" not in parsed:
        return False
    kernels = parsed["kernels"]
    if not isinstance(kernels, list):
        return False
    for item in kernels:
        if not isinstance(item, dict):
            return False
        ref = item.get("ref")
        title = item.get("title")
        if not isinstance(ref, str) or not ref.strip():
            return False
        if not isinstance(title, str):
            return False
    return True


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

            structure_valid = _is_valid_kernels_list_payload(parsed)
            print(f"structure_valid={structure_valid}")
            if not structure_valid:
                print("status=unexpected_response_structure")
                print(
                    "detail=JSON recebido não corresponde a ApiListKernelsResponse "
                    "({'kernels': [...]}) de /api/v1/kernels/list."
                )
                return 1

            print(f"returned_items={len(parsed['kernels'])}")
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
