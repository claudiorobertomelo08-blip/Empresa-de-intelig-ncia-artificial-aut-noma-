#!/usr/bin/env python3
"""Preparação, validação e sincronização segura do notebook Kaggle via API oficial.

Regras de segurança:
- Modo padrão é somente leitura/preparação local (`prepare` em dry-run).
- Nunca executa o notebook no Kaggle: qualquer push usa obrigatoriamente `--no-run`.
- Nunca cria um notebook novo como fallback: antes de qualquer push, consulta a conta
  autenticada (`kaggle kernels list --mine --search <slug> --page-size 50 --csv`) e exige
  correspondência EXATA de `owner/slug` (proprietário e identificador).
- Protege `enable_internet`: mantém `false` por padrão e exige autorização independente
  (`authorize_internet=True` / `--authorize-internet`) tanto na geração do bundle quanto no push.
- Fixa a versão verificada da CLI oficial (`kaggle==2.2.6`, com hash SHA-256 da wheel).
- Recusa enviar qualquer alteração à conta Kaggle sem:
  (1) `--execute-push`,
  (2) `--authorize-kaggle-write`,
  (3) owner/slug válidos e confirmados na conta Kaggle, e
  (4) credenciais válidas no ambiente (`KAGGLE_USERNAME` + `KAGGLE_KEY` ou `KAGGLE_API_TOKEN`).
- Nunca exibe, copia, registra em log ou grava valores de tokens/senhas/Secrets.
"""

from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_NOTEBOOK = REPO_ROOT / "kaggle_worker" / "notebooks" / "kaggle_worker_live_demo.ipynb"
DEFAULT_SLUG = "notebook47bff6217d"
DEFAULT_TITLE = "EDA Kaggle Worker Live Demo"
DEFAULT_PINNED_SHA = "cfa75ee87f51c372f178d43b9b1b5d5933a3b9dc"

# Versão estável oficial verificada em PyPI e GitHub Releases (Kaggle/kaggle-cli v2.2.6).
PINNED_KAGGLE_CLI_VERSION = "2.2.6"
PINNED_KAGGLE_CLI_WHEEL_SHA256 = "71dd551e44b85a7fb0e763dc094d262bdc1fcfb9a9df40c667f38e789eab2cbc"
PINNED_KAGGLE_CLI_SDIST_SHA256 = "b791a0b238e7fb542695ac303d84f7a72919bb8a5d5c95c0232e4bbefa73649d"

_SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
_KAGGLE_OWNER_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_KAGGLE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,99}$")

REQUIRED_FALSE_DEFAULTS = (
    "RUN_SYSTEM_INSTALL",
    "RUN_PYTHON_INSTALL",
    "ALLOW_UNLOCKED_REQUIREMENTS_INSTALL",
    "RUN_DISPLAY_CHECK",
    "RUN_GATEWAY_PROBE",
    "RUN_LIVE_WORKER",
    "ALLOW_LIVE_EXECUTION",
)

FORBIDDEN_TLS_LITERALS = (
    "verify=False",
    "--no-tls-verify",
    "CERT_NONE",
    "check_hostname = False",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _strip_input(value: str) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()


def validate_kaggle_id(owner: str, slug: str) -> str:
    clean_owner = _strip_input(owner)
    clean_slug = _strip_input(slug)
    if not _KAGGLE_OWNER_RE.match(clean_owner):
        raise ValueError(
            "Owner Kaggle inválido. Use letras minúsculas, dígitos e hífens (sem espaços ou underscores)."
        )
    if not _KAGGLE_SLUG_RE.match(clean_slug):
        raise ValueError(
            "Slug Kaggle inválido. Use apenas letras minúsculas, dígitos e hífens (ex.: notebook47bff6217d)."
        )
    return f"{clean_owner}/{clean_slug}"


def parse_kaggle_id(kernel_id: str) -> tuple[str, str]:
    clean_id = _strip_input(kernel_id)
    if not clean_id or clean_id.count("/") != 1:
        raise ValueError("Identificador Kaggle inválido (esperado 'owner/slug').")
    owner, slug = clean_id.split("/", 1)
    clean_owner, clean_slug = validate_kaggle_id(owner, slug).split("/", 1)
    return clean_owner, clean_slug


def _extract_top_level_assignments(tree: ast.Module) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            key = node.targets[0].id
            if isinstance(node.value, ast.Constant):
                found[key] = node.value.value
    return found


def validate_notebook(notebook_path: Path, expected_sha: str | None = None) -> dict[str, Any]:
    if not notebook_path.is_file():
        raise FileNotFoundError(f"Notebook não encontrado: {notebook_path}")
    raw = notebook_path.read_text(encoding="utf-8")
    data = json.loads(raw)

    errors: list[str] = []
    if data.get("nbformat") != 4:
        errors.append("nbformat deve ser 4.")

    for literal in FORBIDDEN_TLS_LITERALS:
        if literal in raw:
            errors.append(f"Padrão proibido de TLS encontrado: {literal}")

    cells = data.get("cells")
    if not isinstance(cells, list) or not cells:
        errors.append("Notebook não contém células válidas.")
        cells = []

    assignments: dict[str, Any] = {}
    code_cell_count = 0
    for idx, cell in enumerate(cells):
        if cell.get("cell_type") != "code":
            continue
        code_cell_count += 1
        src = "".join(cell.get("source", [])) if isinstance(cell.get("source"), list) else str(cell.get("source", ""))
        try:
            tree = ast.parse(src, filename=f"{notebook_path.name}#cell-{idx}")
        except SyntaxError as exc:
            errors.append(f"Erro de sintaxe na célula {idx}: linha {exc.lineno}: {exc.msg}")
            continue
        assignments.update(_extract_top_level_assignments(tree))

    for flag in REQUIRED_FALSE_DEFAULTS:
        if flag not in assignments:
            errors.append(f"Flag obrigatória ausente no notebook: {flag}")
        elif assignments[flag] is not False:
            errors.append(f"Padrão inseguro: {flag} deve ser False (encontrado {assignments[flag]!r}).")

    pinned_sha = assignments.get("PINNED_COMMIT_SHA")
    clean_expected_sha = _strip_input(expected_sha) if expected_sha is not None else None
    if not isinstance(pinned_sha, str) or not _SHA40_RE.match(pinned_sha):
        errors.append("PINNED_COMMIT_SHA ausente ou inválido (esperados 40 hex minúsculos).")
    elif clean_expected_sha and (not _SHA40_RE.match(clean_expected_sha) or pinned_sha != clean_expected_sha):
        errors.append(f"PINNED_COMMIT_SHA ({pinned_sha}) difere do esperado ({clean_expected_sha}).")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "notebook_path": str(notebook_path),
        "notebook_sha256": sha256_file(notebook_path),
        "code_cells": code_cell_count,
        "pinned_commit_sha": pinned_sha if isinstance(pinned_sha, str) else None,
        "safe_defaults": {k: assignments.get(k) for k in REQUIRED_FALSE_DEFAULTS},
    }


def build_kernel_metadata(
    *,
    owner: str,
    slug: str = DEFAULT_SLUG,
    title: str = DEFAULT_TITLE,
    code_file: str = "kaggle_worker_live_demo.ipynb",
    is_private: bool = True,
    enable_gpu: bool = False,
    enable_internet: bool = False,
    authorize_internet: bool = False,
) -> dict[str, Any]:
    kernel_id = validate_kaggle_id(owner, slug)
    if Path(code_file).name != code_file or not code_file.endswith(".ipynb"):
        raise ValueError("code_file deve ser apenas o nome do arquivo .ipynb.")
    if enable_internet and not authorize_internet:
        raise ValueError(
            "Habilitação de Internet bloqueada: enable_internet=true exige autorização independente "
            "(authorize_internet=True / --authorize-internet)."
        )
    return {
        "id": kernel_id,
        "title": title.strip()[:50] or DEFAULT_TITLE,
        "code_file": code_file,
        "language": "python",
        "kernel_type": "notebook",
        "is_private": bool(is_private),
        "enable_gpu": bool(enable_gpu),
        "enable_tpu": False,
        "enable_internet": bool(enable_internet),
        "dataset_sources": [],
        "competition_sources": [],
        "kernel_sources": [],
        "model_sources": [],
    }


def prepare_bundle(
    *,
    notebook_path: Path,
    out_dir: Path,
    owner: str,
    slug: str = DEFAULT_SLUG,
    title: str = DEFAULT_TITLE,
    is_private: bool = True,
    enable_gpu: bool = False,
    enable_internet: bool = False,
    authorize_internet: bool = False,
    expected_sha: str | None = None,
) -> dict[str, Any]:
    validation = validate_notebook(notebook_path, expected_sha=expected_sha)
    if not validation["valid"]:
        raise ValueError("Notebook reprovado na validação: " + "; ".join(validation["errors"]))

    metadata = build_kernel_metadata(
        owner=owner,
        slug=slug,
        title=title,
        code_file=notebook_path.name,
        is_private=is_private,
        enable_gpu=enable_gpu,
        enable_internet=enable_internet,
        authorize_internet=authorize_internet,
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    dst_nb = out_dir / notebook_path.name
    dst_meta = out_dir / "kernel-metadata.json"
    if dst_nb.resolve() != notebook_path.resolve():
        shutil.copyfile(notebook_path, dst_nb)
    dst_meta.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

    return {
        "mode": "dry_run_prepared",
        "executed_on_kaggle": False,
        "auto_run_enabled": False,
        "allow_create_new_notebook": False,
        "kernel_id": metadata["id"],
        "enable_internet": metadata["enable_internet"],
        "internet_authorization_required": True,
        "internet_authorized": bool(authorize_internet),
        "is_private": metadata["is_private"],
        "pinned_commit_sha": validation["pinned_commit_sha"],
        "pinned_kaggle_cli_version": PINNED_KAGGLE_CLI_VERSION,
        "bundle_dir": str(out_dir),
        "files": {
            notebook_path.name: sha256_file(dst_nb),
            "kernel-metadata.json": sha256_file(dst_meta),
        },
        "command_preview": ["kaggle", "kernels", "push", "-p", str(out_dir), "--no-run"],
    }


def has_kaggle_cli_credentials(env: dict[str, str] | None = None) -> tuple[bool, str]:
    target = os.environ if env is None else env
    user_ok = bool(target.get("KAGGLE_USERNAME"))
    key_ok = bool(target.get("KAGGLE_KEY"))
    tok_ok = bool(target.get("KAGGLE_API_TOKEN"))
    kaggle_json = any(
        Path(p).is_file()
        for p in (
            os.path.expanduser("~/.kaggle/kaggle.json"),
            os.path.expanduser("~/.config/kaggle/kaggle.json"),
        )
    )
    if user_ok and key_ok:
        return True, "env_username_key"
    if tok_ok:
        return True, "env_api_token"
    if kaggle_json:
        return True, "kaggle_json"
    return False, "missing"


def verify_existing_kernel(
    *,
    expected_owner: str,
    expected_slug: str,
    env: dict[str, str] | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """Confirma via CLI oficial (--mine) se owner/slug já existe na conta autenticada.

    Bloqueia fail-closed em qualquer divergência, ausência, falha de rede ou saída ambígua.
    Nunca revela stdout/stderr bruto que possa conter dados sensíveis.
    """
    clean_owner = _strip_input(expected_owner)
    clean_slug = _strip_input(expected_slug)
    expected_id = validate_kaggle_id(clean_owner, clean_slug)
    cmd = [
        "kaggle",
        "kernels",
        "list",
        "--mine",
        "--search",
        clean_slug,
        "--page-size",
        "50",
        "--csv",
    ]
    exec_fn = runner or subprocess.run
    try:
        proc = exec_fn(
            cmd,
            env=dict(os.environ if env is None else env),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except Exception as exc:
        return {
            "verified": False,
            "read_only": True,
            "write_attempted": False,
            "status": "kernel_identity_unconfirmed",
            "expected_id": expected_id,
            "error_type": type(exc).__name__,
            "reason": "Falha ao consultar a conta Kaggle para confirmar existência do notebook.",
        }

    if proc.returncode != 0:
        return {
            "verified": False,
            "read_only": True,
            "write_attempted": False,
            "status": "kernel_lookup_failed",
            "expected_id": expected_id,
            "returncode": proc.returncode,
            "reason": "CLI oficial retornou erro ao listar notebooks da conta autenticada.",
        }

    raw_csv = (proc.stdout or "").strip()
    if not raw_csv:
        return {
            "verified": False,
            "read_only": True,
            "write_attempted": False,
            "status": "kernel_identity_unconfirmed",
            "expected_id": expected_id,
            "reason": "Resposta vazia ao consultar notebooks da conta Kaggle.",
        }

    reader = csv.DictReader(io.StringIO(raw_csv))
    if not reader.fieldnames or "ref" not in reader.fieldnames:
        return {
            "verified": False,
            "read_only": True,
            "write_attempted": False,
            "status": "kernel_identity_unconfirmed",
            "expected_id": expected_id,
            "reason": "Formato inesperado na listagem da CLI (coluna 'ref' ausente).",
        }

    refs: list[str] = []
    for row in reader:
        ref = (row.get("ref") or "").strip()
        if ref:
            refs.append(ref)

    exact_matches = [r for r in refs if r == expected_id]
    if len(exact_matches) == 1:
        return {
            "verified": True,
            "read_only": True,
            "write_attempted": False,
            "status": "kernel_identity_confirmed",
            "expected_id": expected_id,
            "matched_id": expected_id,
            "listed_candidates": len(refs),
        }

    if len(exact_matches) > 1:
        return {
            "verified": False,
            "read_only": True,
            "write_attempted": False,
            "status": "kernel_identity_unconfirmed",
            "expected_id": expected_id,
            "reason": "Listagem retornou múltiplas entradas idênticas ambíguas.",
        }

    same_slug_other_owner = [
        r for r in refs if "/" in r and r.split("/", 1)[1] == clean_slug and r.split("/", 1)[0] != clean_owner
    ]
    if same_slug_other_owner:
        return {
            "verified": False,
            "read_only": True,
            "write_attempted": False,
            "status": "blocked_owner_mismatch",
            "expected_id": expected_id,
            "reason": "Slug encontrado sob proprietário diferente do esperado; operação interrompida.",
        }

    return {
        "verified": False,
        "read_only": True,
        "write_attempted": False,
        "status": "blocked_kernel_not_found",
        "expected_id": expected_id,
        "listed_candidates": len(refs),
        "reason": "Notebook existente não encontrado na conta autenticada; criação automática proibida.",
    }


def push_bundle(
    *,
    bundle_dir: Path,
    execute_push: bool,
    authorize_kaggle_write: bool,
    expected_owner: str | None = None,
    expected_slug: str = DEFAULT_SLUG,
    authorize_internet: bool = False,
    env: dict[str, str] | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    which_fn: Callable[[str], str | None] = shutil.which,
) -> dict[str, Any]:
    if not (execute_push and authorize_kaggle_write):
        return {
            "pushed": False,
            "push_attempted": False,
            "status": "blocked_authorization_required",
            "reason": "Envio à conta Kaggle requer --execute-push e --authorize-kaggle-write explícitos.",
            "auto_run_enabled": False,
            "allow_create_new_notebook": False,
        }

    meta_path = bundle_dir / "kernel-metadata.json"
    if not meta_path.is_file():
        return {
            "pushed": False,
            "push_attempted": False,
            "status": "missing_metadata",
            "reason": f"kernel-metadata.json ausente em {bundle_dir}.",
        }
    meta = json.loads(meta_path.read_text(encoding="utf-8"))

    try:
        meta_owner, meta_slug = parse_kaggle_id(str(meta.get("id", "")))
    except ValueError as exc:
        return {
            "pushed": False,
            "push_attempted": False,
            "status": "invalid_kernel_id",
            "reason": str(exc),
        }

    clean_expected_slug = _strip_input(expected_slug) if expected_slug is not None else ""
    clean_expected_owner = _strip_input(expected_owner) if expected_owner is not None else None

    if clean_expected_slug and meta_slug != clean_expected_slug:
        return {
            "pushed": False,
            "push_attempted": False,
            "status": "blocked_slug_mismatch",
            "reason": "Slug em kernel-metadata.json difere do slug esperado; operação interrompida.",
        }

    if clean_expected_owner is not None and meta_owner != clean_expected_owner:
        return {
            "pushed": False,
            "push_attempted": False,
            "status": "blocked_owner_mismatch",
            "reason": "Proprietário em kernel-metadata.json difere do proprietário esperado.",
        }

    if meta.get("enable_internet") is True and not authorize_internet:
        return {
            "pushed": False,
            "push_attempted": False,
            "status": "blocked_internet_not_authorized",
            "reason": "enable_internet=true exige autorização independente (--authorize-internet).",
            "auto_run_enabled": False,
        }

    nb_path = bundle_dir / str(meta.get("code_file", ""))
    validation = validate_notebook(nb_path)
    if not validation["valid"]:
        return {
            "pushed": False,
            "push_attempted": False,
            "status": "validation_failed",
            "errors": validation["errors"],
        }

    creds_ok, creds_source = has_kaggle_cli_credentials(env)
    if not creds_ok:
        return {
            "pushed": False,
            "push_attempted": False,
            "status": "blocked_missing_credentials",
            "reason": "Nenhuma credencial Kaggle configurada (KAGGLE_USERNAME+KAGGLE_KEY, KAGGLE_API_TOKEN ou kaggle.json).",
            "credentials_source": creds_source,
        }

    if not which_fn("kaggle"):
        return {
            "pushed": False,
            "push_attempted": False,
            "status": "blocked_missing_cli",
            "reason": "CLI oficial 'kaggle' não está instalado no ambiente.",
            "credentials_source": creds_source,
        }

    # Trava obrigatória anti-criação: confirma existência e propriedade ANTES de qualquer push.
    identity = verify_existing_kernel(
        expected_owner=meta_owner,
        expected_slug=meta_slug,
        env=env,
        runner=runner,
    )
    if not identity.get("verified"):
        return {
            "pushed": False,
            "push_attempted": False,
            "status": identity["status"],
            "reason": identity.get("reason"),
            "identity_check": identity,
            "credentials_source": creds_source,
            "allow_create_new_notebook": False,
        }

    # Sempre usa --no-run: atualiza o notebook existente sem disparar execução remota.
    cmd = ["kaggle", "kernels", "push", "-p", str(bundle_dir), "--no-run"]
    exec_fn = runner or subprocess.run
    proc = exec_fn(
        cmd,
        env=dict(os.environ if env is None else env),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return {
        "pushed": proc.returncode == 0,
        "push_attempted": True,
        "status": "pushed_no_run_ok" if proc.returncode == 0 else "push_failed",
        "returncode": proc.returncode,
        "auto_run_enabled": False,
        "allow_create_new_notebook": False,
        "credentials_source": creds_source,
        "identity_check": identity,
        "command": cmd,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Valida e prepara sincronização segura do notebook Kaggle.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="Valida integridade, padrões seguros e commit SHA do notebook.")
    p_val.add_argument("--notebook", type=Path, default=DEFAULT_NOTEBOOK)
    p_val.add_argument("--expected-sha", default=DEFAULT_PINNED_SHA)

    p_prep = sub.add_parser("prepare", help="Monta bundle local com kernel-metadata.json (dry-run).")
    p_prep.add_argument("--notebook", type=Path, default=DEFAULT_NOTEBOOK)
    p_prep.add_argument("--out-dir", type=Path, required=True)
    p_prep.add_argument("--owner", required=True, help="Username Kaggle (sem token/senha).")
    p_prep.add_argument("--slug", default=DEFAULT_SLUG)
    p_prep.add_argument("--title", default=DEFAULT_TITLE)
    p_prep.add_argument("--enable-internet", action="store_true", default=False)
    p_prep.add_argument(
        "--authorize-internet",
        action="store_true",
        default=False,
        help="Autorização independente obrigatória se --enable-internet for solicitado.",
    )
    p_prep.add_argument("--expected-sha", default=DEFAULT_PINNED_SHA)

    p_verify = sub.add_parser("verify-kernel", help="Consulta somente leitura confirmando existência de owner/slug.")
    p_verify.add_argument("--owner", required=True)
    p_verify.add_argument("--slug", default=DEFAULT_SLUG)

    p_push = sub.add_parser("push", help="Envia bundle já validado com --no-run (exige autorização explícita).")
    p_push.add_argument("--bundle-dir", type=Path, required=True)
    p_push.add_argument("--expected-owner", default=None)
    p_push.add_argument("--expected-slug", default=DEFAULT_SLUG)
    p_push.add_argument("--execute-push", action="store_true", default=False)
    p_push.add_argument("--authorize-kaggle-write", action="store_true", default=False)
    p_push.add_argument("--authorize-internet", action="store_true", default=False)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "validate":
        res = validate_notebook(args.notebook, expected_sha=args.expected_sha or None)
        print(json.dumps(res, indent=2))
        return 0 if res["valid"] else 1

    if args.command == "prepare":
        manifest = prepare_bundle(
            notebook_path=args.notebook,
            out_dir=args.out_dir,
            owner=args.owner,
            slug=args.slug,
            title=args.title,
            enable_internet=args.enable_internet,
            authorize_internet=args.authorize_internet,
            expected_sha=args.expected_sha or None,
        )
        print(json.dumps(manifest, indent=2))
        return 0

    if args.command == "verify-kernel":
        creds_ok, creds_source = has_kaggle_cli_credentials()
        if not creds_ok:
            print(
                json.dumps(
                    {
                        "verified": False,
                        "read_only": True,
                        "write_attempted": False,
                        "status": "blocked_missing_credentials",
                        "credentials_source": creds_source,
                        "reason": "Nenhuma credencial Kaggle configurada (KAGGLE_USERNAME+KAGGLE_KEY, KAGGLE_API_TOKEN ou kaggle.json).",
                    },
                    indent=2,
                )
            )
            return 1
        if not shutil.which("kaggle"):
            print(
                json.dumps(
                    {
                        "verified": False,
                        "read_only": True,
                        "write_attempted": False,
                        "status": "blocked_missing_cli",
                        "credentials_source": creds_source,
                        "reason": "CLI oficial 'kaggle' não está instalado no ambiente.",
                    },
                    indent=2,
                )
            )
            return 1
        res = verify_existing_kernel(expected_owner=args.owner, expected_slug=args.slug)
        res["credentials_source"] = creds_source
        print(json.dumps(res, indent=2))
        return 0 if res["verified"] else 1

    if args.command == "push":
        res = push_bundle(
            bundle_dir=args.bundle_dir,
            execute_push=args.execute_push,
            authorize_kaggle_write=args.authorize_kaggle_write,
            expected_owner=args.expected_owner,
            expected_slug=args.expected_slug,
            authorize_internet=args.authorize_internet,
        )
        print(json.dumps(res, indent=2))
        return 0 if res["pushed"] else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
