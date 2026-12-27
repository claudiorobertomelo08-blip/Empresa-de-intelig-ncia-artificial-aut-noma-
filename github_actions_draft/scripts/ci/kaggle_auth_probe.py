#!/usr/bin/env python3
"""Sonda somente leitura para autenticação na API oficial do Kaggle.

Draft isolado para revisão do fundador (Opção B).
Destino futuro no repositório oficial (somente após aprovação):
  scripts/ci/kaggle_auth_probe.py

Regras de segurança:
- Lê `KAGGLE_API_TOKEN` exclusivamente da memória (`os.environ`).
- Nunca imprime, grava em arquivo, registra em log ou devolve o valor do token.
- Realiza exclusivamente uma requisição HTTP GET somente leitura.
- Não cria, envia ou inicia notebooks/kernels no Kaggle.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

READ_ONLY_ENDPOINT = "https://www.kaggle.com/api/v1/kernels/list?mine=true&pageSize=1"
TIMEOUT_SECONDS = 15


def _redact(text: str, secret: str) -> str:
    if secret and secret in text:
        return text.replace(secret, "[REDACTED]")
    return text


def main() -> int:
    raw = os.environ.get("KAGGLE_API_TOKEN")
    present = "KAGGLE_API_TOKEN" in os.environ
    has_value = bool(raw and raw.strip())

    print(f"token_present_in_env={present}")
    print(f"token_non_empty={has_value}")
    if not has_value:
        print("status=blocked_missing_secret")
        print("detail=Configure KAGGLE_API_TOKEN em GitHub Actions Secrets (nunca no código ou logs).")
        return 1

    token = raw.strip()
    is_modern_prefix = token.startswith("KGAT_")
    has_whitespace = any(ch.isspace() for ch in token)
    print(f"token_matches_modern_kgat_prefix={is_modern_prefix}")
    print(f"token_contains_internal_whitespace={has_whitespace}")

    if has_whitespace:
        print("status=invalid_token_format")
        print("detail=Token contém espaços internos inesperados; verifique o Secret.")
        return 1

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
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(body)
                item_count = len(parsed) if isinstance(parsed, list) else -1
                print(f"http_status={resp.status}")
                print(f"response_is_list={isinstance(parsed, list)}")
                print(f"returned_items={item_count}")
            except json.JSONDecodeError:
                print(f"http_status={resp.status}")
                print(f"response_non_json_length={len(body)}")
            print("status=authenticated_read_only_ok")
            return 0
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            err_body = ""
        safe_body = _redact(err_body, token)[:300]
        print(f"http_status={exc.code}")
        print(f"http_reason={_redact(str(exc.reason), token)}")
        print(f"response_excerpt={safe_body!r}")
        print("status=authentication_failed")
        return 1
    except Exception as exc:
        print(f"error_type={type(exc).__name__}")
        print(f"error_message={_redact(str(exc), token)[:300]}")
        print("status=network_or_runtime_error")
        return 1


if __name__ == "__main__":
    sys.exit(main())
