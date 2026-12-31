"""Contratos e estado honesto da camada de memoria (MemSearch + Graphiti).

Regras:
- Nunca declarar memoria vetorial ou em grafo como operacional sem backend real.
- MemSearch (episodica): source of truth em Markdown (MIT, zilliztech/memsearch) +
  indice sombra Milvus Lite reconstruivel.
- Graphiti (factual/relacional/temporal): Apache 2.0 (getzep/graphiti) com
  backend selecionavel entre FalkorDB e Neo4j (decisao do fundador).
- SQLite permanece provisorio e nao substitui DBOS Transact + PostgreSQL.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import re
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

_REPO_ROOT = Path(__file__).resolve().parents[1]
_WORKER_SRC = _REPO_ROOT / "kaggle_worker" / "src"
if str(_WORKER_SRC) not in sys.path:
    sys.path.insert(0, str(_WORKER_SRC))

from kaggle_worker.safety import detect_policy_override_attempt, redact_text  # noqa: E402

_SAFE_SLUG_RE = re.compile(r"[^a-z0-9-]+")


def is_memory_enabled() -> bool:
    """Permite desativar gravacao de episodios Markdown via EDA_MEMORY_DISABLED=1."""
    return os.environ.get("EDA_MEMORY_DISABLED", "").strip() != "1"


@dataclass(frozen=True)
class MemoryBackendStatus:
    name: str
    role: str
    license: str
    package_installed: bool
    backend_reachable: bool
    operational: bool
    mode: str
    pending_requirements: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class MemSearchContract(Protocol):
    """Contrato esperado para integracao futura com zilliztech/memsearch."""

    def append_episode(self, *, title: str, content: str, tags: list[str] | None = None) -> dict[str, Any]: ...

    def search_episodes(self, query: str, *, limit: int = 10) -> list[dict[str, Any]]: ...


class GraphitiContract(Protocol):
    """Contrato esperado para integracao futura com getzep/graphiti (FalkorDB ou Neo4j)."""

    def add_fact_episode(self, *, name: str, body: str, source_description: str, group_id: str) -> dict[str, Any]: ...

    def search_facts(self, query: str, *, group_id: str, limit: int = 10) -> list[dict[str, Any]]: ...


GRAPH_BACKEND_COMPARISON: dict[str, Any] = {
    "decision_status": "awaiting_founder_approval",
    "options": [
        {
            "id": "falkordb",
            "name": "FalkorDB",
            "license": "SSPL (Server Side Public License) / Cloud comercial",
            "local_install": "Container Docker unico (falkordb/falkordb, protocolo RESP/Redis porta 6379) com UI embutida.",
            "resource_footprint": "Baixo consumo de RAM (GraphBLAS + matrizes esparsas); ideal para grafos pequenos/medios multi-tenant.",
            "multi_tenancy": "Nativo: milhares de grafos isolados em uma mesma instancia via group_id/chave.",
            "maintenance": "Baixa a moderada (operacao similar a Redis, sem tuning de JVM).",
            "caveat": "Revisar licenca SSPL caso a empresa ofereca FalkorDB diretamente como servico gerenciado a terceiros.",
        },
        {
            "id": "neo4j",
            "name": "Neo4j Community",
            "license": "GPLv3 (Community) / Comercial Enterprise",
            "local_install": "Container Docker oficial (neo4j) exigindo configuracao de memoria JVM (heap/pagecache).",
            "resource_footprint": "Moderado a alto (JVM); mais pesado em ambientes locais enxutos (<= 8 GB RAM).",
            "multi_tenancy": "Multi-database limitado na edicao Community; mais pesado para muitos tenants pequenos.",
            "maintenance": "Moderada a alta (tuning JVM, indices, upgrades e operacao mais complexa).",
            "caveat": "Indicada se houver necessidade futura de algoritmos avancados de Graph Data Science ou RBAC Enterprise.",
        },
    ],
    "recommendation": {
        "preferred_backend": "falkordb",
        "rationale": (
            "Recomendacao tecnica para inicio local e gratuito: FalkorDB consome menos RAM que Neo4j (sem JVM), "
            "sobe em container unico e e o backend padrao leve adotado pela comunidade do Graphiti. "
            "Neo4j permanece alternativa caso haja restricao juridica a SSPL ou necessidade de GDS/RBAC Enterprise. "
            "Nenhuma escolha foi travada sem aprovacao do fundador."
        ),
    },
}


def _has_python_module(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


_SAFE_SESSION_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")


def _clean_single_line(text: str, *, max_len: int) -> str:
    return re.sub(r"[\r\n\t]+", " ", text).strip()[:max_len]


def _normalize_session_id(session_id: str | None) -> str | None:
    if session_id is None:
        return None
    cleaned = session_id.strip()
    if not cleaned:
        return None
    if not _SAFE_SESSION_RE.match(cleaned):
        raise ValueError("session_id contem caracteres invalidos ou excede 64 caracteres.")
    return cleaned


class EpisodicMarkdownStore:
    """Armazenamento episodico provisorio em Markdown (source of truth compativel com MemSearch).

    Nao executa indexacao vetorial Milvus Lite quando `memsearch` nao esta instalado.
    """

    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _safe_target(self, filename: str) -> Path:
        resolved = (self.base_dir / filename).resolve()
        try:
            resolved.relative_to(self.base_dir)
        except ValueError as exc:
            raise ValueError("Caminho de episodio fora do diretorio autorizado.") from exc
        if resolved == self.base_dir:
            raise ValueError("Caminho de episodio fora do diretorio autorizado.")
        return resolved

    def _parse_episode_file(self, path: Path) -> dict[str, Any]:
        raw = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        title = path.stem
        stored_sha256: str | None = None
        mode = "conversation"
        tags: list[str] = []
        session_id: str | None = None
        body = raw
        if raw.startswith("---\n"):
            parts = raw.split("\n---\n", 1)
            if len(parts) == 2:
                meta_block, body = parts[0][4:], parts[1].strip()
                for line in meta_block.splitlines():
                    if ":" in line:
                        k, v = line.split(":", 1)
                        k = k.strip().lower()
                        v = v.strip()
                        if k == "title" and v:
                            title = v
                        elif k == "sha256" and v:
                            stored_sha256 = v
                        elif k == "mode" and v:
                            mode = v
                        elif k == "session_id" and v and v != "unscoped":
                            session_id = v
                        elif k == "tags" and v:
                            tags = [t.strip() for t in v.split(",") if t.strip()]
        computed_sha256 = hashlib.sha256(f"{title}\n{body}".encode("utf-8")).hexdigest()
        integrity_ok = stored_sha256 == computed_sha256 if stored_sha256 else False
        return {
            "filename": path.name,
            "title": title,
            "mode": mode,
            "session_id": session_id,
            "tags": tags,
            "sha256": stored_sha256 or computed_sha256,
            "integrity_ok": integrity_ok,
            "prompt_injection_flagged": detect_policy_override_attempt(f"{title}\n{body}"),
            "preview": body[:280],
            "_full_body": body,
            "index_mode": "markdown_only_no_vector_index",
        }

    def _find_existing_by_digest(self, digest: str, session_id: str | None) -> str | None:
        for path in sorted(self.base_dir.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True):
            parsed = self._parse_episode_file(path)
            if parsed["sha256"] == digest and parsed["session_id"] == session_id:
                return path.name
        return None

    def append_episode(
        self,
        *,
        title: str,
        content: str,
        tags: list[str] | None = None,
        mode: str = "conversation",
        session_id: str | None = None,
    ) -> dict[str, Any]:
        safe_title = _clean_single_line(redact_text(title.strip()), max_len=120)
        safe_content = redact_text(content.strip())[:8_000]
        safe_mode = _clean_single_line(redact_text(mode), max_len=40) or "conversation"
        safe_session = _normalize_session_id(session_id)
        if not safe_title or not safe_content:
            raise ValueError("Titulo e conteudo do episodio sao obrigatorios.")
        safe_tags = [
            slug
            for t in (tags or [])
            if str(t).strip()
            for slug in [_SAFE_SLUG_RE.sub("-", str(t).strip().lower()).strip("-")[:32]]
            if slug
        ][:8]
        digest = hashlib.sha256(f"{safe_title}\n{safe_content}".encode("utf-8")).hexdigest()
        existing_filename = self._find_existing_by_digest(digest, safe_session)
        if existing_filename is not None:
            return {
                "filename": existing_filename,
                "sha256": digest,
                "title": safe_title,
                "mode": safe_mode,
                "session_id": safe_session,
                "tags": safe_tags,
                "deduplicated": True,
                "index_mode": "markdown_only_no_vector_index",
            }

        slug = _SAFE_SLUG_RE.sub("-", safe_title.lower()).strip("-")[:48] or "episodio"
        date_prefix = time.strftime("%Y-%m-%d", time.gmtime())
        session_part = f"-{safe_session[:16].lower()}" if safe_session else ""
        filename = f"{date_prefix}-{slug}{session_part}-{digest[:10]}.md"
        target = self._safe_target(filename)

        markdown = "\n".join(
            [
                "---",
                f"title: {safe_title}",
                f"mode: {safe_mode}",
                f"session_id: {safe_session or 'unscoped'}",
                f"tags: {', '.join(safe_tags) if safe_tags else 'geral'}",
                f"sha256: {digest}",
                f"created_at_utc: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}",
                "index_mode: markdown_only_no_vector_index",
                "---",
                "",
                safe_content,
                "",
            ]
        )
        target.write_text(markdown, encoding="utf-8")
        try:
            target.chmod(0o600)
        except OSError:
            pass
        return {
            "filename": filename,
            "sha256": digest,
            "title": safe_title,
            "mode": safe_mode,
            "session_id": safe_session,
            "tags": safe_tags,
            "deduplicated": False,
            "index_mode": "markdown_only_no_vector_index",
        }

    def list_episodes(self, *, limit: int = 30, session_id: str | None = None) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 100))
        safe_session = _normalize_session_id(session_id)
        files = sorted(self.base_dir.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
        out: list[dict[str, Any]] = []
        for path in files:
            parsed = self._parse_episode_file(path)
            if safe_session is not None and parsed["session_id"] != safe_session:
                continue
            parsed.pop("_full_body", None)
            out.append(parsed)
            if len(out) >= safe_limit:
                break
        return out

    def search_episodes(self, query: str, *, limit: int = 10, session_id: str | None = None) -> list[dict[str, Any]]:
        q = (query or "").strip().lower()
        if not q:
            return self.list_episodes(limit=limit, session_id=session_id)
        safe_limit = max(1, min(int(limit), 50))
        safe_session = _normalize_session_id(session_id)
        files = sorted(self.base_dir.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
        matches: list[dict[str, Any]] = []
        for path in files:
            parsed = self._parse_episode_file(path)
            if safe_session is not None and parsed["session_id"] != safe_session:
                continue
            haystack = f"{parsed['title']} {parsed['_full_body']} {' '.join(parsed['tags'])}".lower()
            if q in haystack:
                parsed.pop("_full_body", None)
                matches.append(parsed)
                if len(matches) >= safe_limit:
                    break
        return matches


def build_memory_overview(episodes_dir: str | Path | None = None) -> dict[str, Any]:
    memsearch_installed = _has_python_module("memsearch")
    graphiti_installed = _has_python_module("graphiti_core")
    dbos_installed = _has_python_module("dbos")
    psycopg_installed = _has_python_module("psycopg") or _has_python_module("psycopg2")

    memsearch = MemoryBackendStatus(
        name="MemSearch",
        role="Memória episódica (Markdown source of truth + índice vetorial Milvus Lite)",
        license="MIT (zilliztech/memsearch)",
        package_installed=memsearch_installed,
        backend_reachable=False,
        operational=False,
        mode="markdown_only_provisional" if not memsearch_installed else "package_present_unverified",
        pending_requirements=[
            "Instalar pacote 'memsearch' (ou 'memsearch[onnx]' para embeddings locais).",
            "Validar índice vetorial Milvus Lite / BM25 real em ambiente local.",
        ],
    )
    graphiti = MemoryBackendStatus(
        name="Graphiti",
        role="Memória factual, relacional e temporal (grafo de conhecimento)",
        license="Apache 2.0 (getzep/graphiti)",
        package_installed=graphiti_installed,
        backend_reachable=False,
        operational=False,
        mode="contract_only_no_graph_db",
        pending_requirements=[
            "Aprovação do fundador entre FalkorDB e Neo4j.",
            "Instalar 'graphiti-core' e iniciar o container do banco de grafo selecionado.",
        ],
    )
    durable_exec = MemoryBackendStatus(
        name="DBOS Transact + PostgreSQL",
        role="Execução e estado durável definitivo de produção",
        license="MIT (DBOS) / PostgreSQL License",
        package_installed=dbos_installed and psycopg_installed,
        backend_reachable=False,
        operational=False,
        mode="provisional_sqlite_only",
        pending_requirements=[
            "Instalar PostgreSQL e DBOS Transact fora deste sandbox.",
            "SQLiteTaskStore atual é provisório e NÃO substitui DBOS/PostgreSQL.",
        ],
    )

    episode_count = 0
    if episodes_dir is not None and Path(episodes_dir).exists():
        episode_count = len(list(Path(episodes_dir).glob("*.md")))

    enabled = is_memory_enabled()
    return {
        "memory_enabled": enabled,
        "memory_disabled_by_env": not enabled,
        "persistent_memory_operational": False,
        "durable_production_backend_ready": False,
        "brain_chat_auto_memory_integrated": False,
        "cross_session_live_verified": False,
        "markdown_episodes_count": episode_count,
        "backends": [memsearch.to_dict(), graphiti.to_dict(), durable_exec.to_dict()],
        "graph_backend_comparison": GRAPH_BACKEND_COMPARISON,
    }
