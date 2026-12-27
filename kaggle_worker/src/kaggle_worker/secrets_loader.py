"""Interface futura para Kaggle Secrets — NÃO cria, armazena ou registra valores reais.

Regras:
- Segredos nunca são gravados em disco, checkpoints, logs ou tracebacks.
- Em repr()/str(), qualquer valor carregado é mascarado.
- Fora do Kaggle, só lê variáveis de ambiente se explicitamente autorizado em teste controlado.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable


class SecretUnavailableError(RuntimeError):
    """Lançado quando um secret obrigatório não está configurado."""


@dataclass(frozen=True)
class SecretHandle:
    """Referência segura a um secret sem expor seu valor em repr/logs."""

    name: str
    _resolver: Callable[[], str]

    def __repr__(self) -> str:
        return f"SecretHandle(name={self.name!r}, value='[REDACTED]')"

    def __str__(self) -> str:
        return f"<SecretHandle:{self.name}:[REDACTED]>"

    def resolve(self) -> str:
        value = self._resolver()
        if not value:
            raise SecretUnavailableError(f"Secret '{self.name}' vazio ou indisponível.")
        return value


def _read_from_kaggle_secrets(name: str) -> str:
    try:
        from kaggle_secrets import UserSecretsClient  # type: ignore[import-not-found]
    except ImportError as exc:
        raise SecretUnavailableError(
            "Módulo 'kaggle_secrets' não disponível neste ambiente."
        ) from exc

    client = UserSecretsClient()
    value = client.get_secret(name)
    return str(value or "").strip()


def _read_from_env(name: str) -> str:
    return os.environ.get(name, "").strip()


def build_secret_handle(name: str, *, allow_env_fallback: bool = False) -> SecretHandle:
    """Constrói um handle lazy para leitura sob demanda de um secret nomeado."""
    if not name or not name.replace("_", "").isalnum():
        raise ValueError(f"Nome de secret inválido: {name!r}")

    def _resolve() -> str:
        try:
            return _read_from_kaggle_secrets(name)
        except SecretUnavailableError:
            if allow_env_fallback:
                val = _read_from_env(name)
                if val:
                    return val
            raise

    return SecretHandle(name=name, _resolver=_resolve)


def check_secret_presence(names: list[str], *, allow_env_fallback: bool = False) -> dict[str, bool]:
    """Verifica presença dos secrets SEM retornar seus valores."""
    status: dict[str, bool] = {}
    for name in names:
        handle = build_secret_handle(name, allow_env_fallback=allow_env_fallback)
        try:
            _ = handle.resolve()
            status[name] = True
        except Exception:
            status[name] = False
    return status
