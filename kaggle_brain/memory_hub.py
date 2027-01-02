"""Hub estruturado de memoria em 3 camadas acoplado a conversa (REV30).

Separa explicitamente:
1. `operational` — estado de trabalho, pendencias e contexto temporario de tarefas.
2. `conversation` — historico de turnos/resumos por sessao.
3. `permanent_decisions` — decisoes autoritativas do fundador/arquitetura.

Garantias:
- Tagging obrigatorio de `origin` (founder/brain/mission/external_data) e
  `reliability` (verified/inferred/untrusted).
- Prevencao de contradicoes/obsoletos via `conflict_key` + `supersedes_id`
  (entradas antigas ficam marcadas como `superseded` e excluidas do recall padrao).
- Privacidade e exclusao (`forget_record`, `purge_layer`) com trilha auditavel
  sem manter o conteudo apagado.
- Respeita `EDA_MEMORY_DISABLED=1`, redige segredos (`redact_text`) e sinaliza
  tentativas de prompt injection (`detect_policy_override_attempt`).
- Vive dentro de `state_root/memory/hub/` para ser automaticamente preservado
  pelo backup/restauracao SHA-256 oficial (`STATE_SUBDIRS["episodic_memory"]`).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sys
import time
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
_KW_SRC = _REPO_ROOT / "kaggle_worker" / "src"
if str(_KW_SRC) not in sys.path:
    sys.path.insert(0, str(_KW_SRC))

from brain.memory import is_memory_enabled  # noqa: E402
from kaggle_worker.safety import detect_policy_override_attempt, redact_text  # noqa: E402

MEMORY_LAYERS: tuple[str, ...] = ("operational", "conversation", "permanent_decisions")
ALLOWED_ORIGINS: frozenset[str] = frozenset({"founder", "brain", "mission", "external_data"})
ALLOWED_RELIABILITY: frozenset[str] = frozenset({"verified", "inferred", "untrusted"})
ALLOWED_STATUS: frozenset[str] = frozenset({"active", "superseded", "deleted"})

_LAYER_PRIORITY: dict[str, int] = {
    "permanent_decisions": 3,
    "operational": 2,
    "conversation": 1,
}
_SAFE_KEY_RE = re.compile(r"[^a-z0-9._:-]+")
_TOKEN_RE = re.compile(r"[a-z0-9à-ú_:-]{3,}", flags=re.IGNORECASE)
_STOPWORDS: frozenset[str] = frozenset(
    {
        "que",
        "para",
        "com",
        "por",
        "uma",
        "uns",
        "das",
        "dos",
        "nao",
        "não",
        "como",
        "qual",
        "quais",
        "isso",
        "esta",
        "está",
        "esse",
        "este",
        "sobre",
        "entre",
        "mais",
        "menos",
        "muito",
        "pode",
        "quero",
        "preciso",
        "voce",
        "você",
        "nosso",
        "nossa",
        "onde",
        "quando",
        "the",
        "and",
        "for",
        "with",
    }
)


def _normalize_key(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = _SAFE_KEY_RE.sub("-", str(value).strip().lower()).strip("-")[:80]
    return cleaned or None


def _tokenize(text: str) -> set[str]:
    return {
        tok.lower()
        for tok in _TOKEN_RE.findall(text or "")
        if tok.lower() not in _STOPWORDS
    }


def _now_utc() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _safe_chmod(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f"{path.suffix}.tmp.{secrets.token_hex(4)}")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _safe_chmod(tmp)
    tmp.replace(path)
    _safe_chmod(path)


class MemoryHub:
    """Armazenamento local separado em 3 camadas com proveniencia, conflito e exclusao."""

    def __init__(self, hub_dir: str | Path) -> None:
        self.hub_dir = Path(hub_dir).resolve()
        self.hub_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.hub_dir / "index.json"
        self.audit_path = self.hub_dir / "deletion_audit.jsonl"
        for layer in MEMORY_LAYERS:
            (self.hub_dir / layer).mkdir(parents=True, exist_ok=True)

    def _load_records(self) -> list[dict[str, Any]]:
        if not self.index_path.is_file():
            return []
        try:
            raw = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        if isinstance(raw, dict) and isinstance(raw.get("records"), list):
            return [r for r in raw["records"] if isinstance(r, dict)]
        return []

    def _save_records(self, records: list[dict[str, Any]]) -> None:
        _write_json_atomic(
            self.index_path,
            {
                "schema_version": 1,
                "layers": list(MEMORY_LAYERS),
                "updated_at_utc": _now_utc(),
                "records": records,
            },
        )

    def _record_file_path(self, layer: str, record_id: str) -> Path:
        if layer not in MEMORY_LAYERS:
            raise ValueError(f"Camada invalida: {layer!r}")
        safe_id = _normalize_key(record_id)
        if not safe_id:
            raise ValueError("record_id invalido.")
        target = (self.hub_dir / layer / f"{safe_id}.md").resolve()
        base = (self.hub_dir / layer).resolve()
        target.relative_to(base)
        return target

    def _append_audit(self, event: dict[str, Any]) -> None:
        line = json.dumps(
            {
                "timestamp_utc": _now_utc(),
                **event,
            },
            ensure_ascii=False,
        )
        with self.audit_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        _safe_chmod(self.audit_path)

    def record(
        self,
        *,
        layer: str,
        title: str,
        content: str,
        origin: str = "founder",
        reliability: str = "verified",
        tags: list[str] | None = None,
        session_id: str | None = None,
        conflict_key: str | None = None,
        supersedes_id: str | None = None,
    ) -> dict[str, Any]:
        """Registra uma entrada em camada especifica, com redacao e resolucao de conflito."""
        if not is_memory_enabled():
            return {"ok": False, "stored": False, "reason": "memory_disabled_by_env"}
        if layer not in MEMORY_LAYERS:
            raise ValueError(f"Camada invalida: {layer!r}. Use {MEMORY_LAYERS}.")
        if origin not in ALLOWED_ORIGINS:
            raise ValueError(f"Origem invalida: {origin!r}. Use {sorted(ALLOWED_ORIGINS)}.")
        if reliability not in ALLOWED_RELIABILITY:
            raise ValueError(f"Confiabilidade invalida: {reliability!r}. Use {sorted(ALLOWED_RELIABILITY)}.")

        safe_title = re.sub(r"[\r\n\t]+", " ", redact_text((title or "").strip())).strip()[:120]
        safe_content = redact_text((content or "").strip())[:6_000]
        if not safe_title or not safe_content:
            raise ValueError("Titulo e conteudo sao obrigatorios.")

        clean_tags = sorted(
            {
                slug
                for t in (tags or [])
                if (slug := _normalize_key(str(t)))
            }
        )[:10]
        norm_conflict_key = _normalize_key(conflict_key)
        clean_session = _normalize_key(session_id) or "unscoped"
        digest = hashlib.sha256(
            f"{layer}\n{safe_title}\n{safe_content}\n{norm_conflict_key or ''}".encode("utf-8")
        ).hexdigest()
        injection_flagged = detect_policy_override_attempt(f"{safe_title}\n{safe_content}")

        records = self._load_records()
        # Deduplicacao exata dentro da mesma camada e sessao ativa
        for existing in reversed(records):
            if (
                existing.get("status") == "active"
                and existing.get("layer") == layer
                and existing.get("sha256") == digest
                and existing.get("conflict_key") == norm_conflict_key
            ):
                return {"ok": True, "stored": True, "deduplicated": True, "record": dict(existing)}

        now_iso = _now_utc()
        now_unix = round(time.time(), 3)
        record_id = f"{layer[:3]}-{int(now_unix)}-{digest[:8]}"

        superseded_ids: list[str] = []
        # Resolucao automatica de conflito: nova entrada verified substitui anteriores ativas com mesma conflict_key.
        if (norm_conflict_key and reliability == "verified") or supersedes_id:
            for existing in records:
                if existing.get("status") != "active":
                    continue
                same_explicit = bool(supersedes_id and existing.get("record_id") == supersedes_id)
                same_key = bool(
                    norm_conflict_key
                    and existing.get("layer") == layer
                    and existing.get("conflict_key") == norm_conflict_key
                )
                if same_explicit or same_key:
                    existing["status"] = "superseded"
                    existing["superseded_by"] = record_id
                    existing["updated_at_utc"] = now_iso
                    superseded_ids.append(str(existing["record_id"]))

        md_path = self._record_file_path(layer, record_id)
        md_text = "\n".join(
            [
                "---",
                f"record_id: {record_id}",
                f"layer: {layer}",
                f"title: {safe_title}",
                f"origin: {origin}",
                f"reliability: {reliability}",
                "status: active",
                f"session_id: {clean_session}",
                f"conflict_key: {norm_conflict_key or ''}",
                f"supersedes: {', '.join(superseded_ids) if superseded_ids else ''}",
                f"tags: {', '.join(clean_tags) if clean_tags else 'geral'}",
                f"prompt_injection_flagged: {str(injection_flagged).lower()}",
                f"sha256: {digest}",
                f"created_at_utc: {now_iso}",
                "---",
                "",
                safe_content,
                "",
            ]
        )
        md_path.write_text(md_text, encoding="utf-8")
        _safe_chmod(md_path)

        entry: dict[str, Any] = {
            "record_id": record_id,
            "layer": layer,
            "title": safe_title,
            "content": safe_content,
            "origin": origin,
            "reliability": reliability,
            "status": "active",
            "session_id": clean_session,
            "conflict_key": norm_conflict_key,
            "supersedes": superseded_ids,
            "superseded_by": None,
            "tags": clean_tags,
            "prompt_injection_flagged": injection_flagged,
            "sha256": digest,
            "file": f"{layer}/{md_path.name}",
            "created_at_utc": now_iso,
            "updated_at_utc": now_iso,
            "created_at_unix": now_unix,
        }
        records.append(entry)
        self._save_records(records)
        return {
            "ok": True,
            "stored": True,
            "deduplicated": False,
            "superseded_ids": superseded_ids,
            "record": dict(entry),
        }

    def forget_record(self, record_id: str, *, reason: str = "founder_request") -> dict[str, Any]:
        """Remove conteudo sensivel/indesejado mantendo apenas trilha auditavel sem texto."""
        records = self._load_records()
        target = next((r for r in records if r.get("record_id") == record_id), None)
        if target is None:
            return {"ok": False, "error": "record_not_found"}
        if target.get("status") == "deleted":
            return {"ok": True, "already_deleted": True, "record_id": record_id}

        layer = str(target.get("layer") or "")
        md_removed = False
        if layer in MEMORY_LAYERS:
            try:
                md_path = self._record_file_path(layer, record_id)
                if md_path.is_file():
                    md_path.unlink()
                    md_removed = True
            except ValueError:
                md_removed = False

        safe_reason = redact_text(str(reason or "founder_request"))[:160]
        now_iso = _now_utc()
        target["title"] = "[REMOVIDO]"
        target["content"] = ""
        target["status"] = "deleted"
        target["deleted_reason"] = safe_reason
        target["updated_at_utc"] = now_iso
        self._save_records(records)
        self._append_audit(
            {
                "action": "forget_record",
                "record_id": record_id,
                "layer": layer,
                "reason": safe_reason,
                "markdown_file_removed": md_removed,
            }
        )
        return {
            "ok": True,
            "record_id": record_id,
            "layer": layer,
            "markdown_file_removed": md_removed,
            "status": "deleted",
        }

    def purge_layer(self, layer: str, *, reason: str = "privacy_cleanup") -> dict[str, Any]:
        """Apaga todas as entradas ativas/obsoletas de uma camada com auditoria."""
        if layer not in MEMORY_LAYERS:
            raise ValueError(f"Camada invalida: {layer!r}.")
        records = self._load_records()
        purged_ids = [
            str(r["record_id"])
            for r in records
            if r.get("layer") == layer and r.get("status") != "deleted"
        ]
        for rid in purged_ids:
            self.forget_record(rid, reason=reason)
        return {"ok": True, "layer": layer, "purged_count": len(purged_ids), "purged_ids": purged_ids}

    def list_records(
        self,
        *,
        layer: str | None = None,
        include_superseded: bool = False,
        include_deleted: bool = False,
        session_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        if layer is not None and layer not in MEMORY_LAYERS:
            raise ValueError(f"Camada invalida: {layer!r}.")
        norm_sid = _normalize_key(session_id) if session_id else None
        out: list[dict[str, Any]] = []
        for rec in reversed(self._load_records()):
            st = rec.get("status")
            if st == "deleted" and not include_deleted:
                continue
            if st == "superseded" and not include_superseded:
                continue
            if layer is not None and rec.get("layer") != layer:
                continue
            if norm_sid is not None and rec.get("session_id") != norm_sid:
                continue
            out.append(dict(rec))
            if len(out) >= max(1, min(int(limit), 200)):
                break
        return out

    def recall_context(
        self,
        query: str,
        *,
        layers: tuple[str, ...] = MEMORY_LAYERS,
        max_hits: int = 4,
        max_chars: int = 1_400,
        include_untrusted: bool = False,
        include_superseded: bool = False,
        min_score: int = 1,
    ) -> dict[str, Any]:
        """Recupera memoria relevante, ativa, confiavel e sanitizada antes da resposta."""
        if not is_memory_enabled():
            return {
                "memory_enabled": False,
                "hits_count": 0,
                "hits": [],
                "context_text": "",
                "prompt_injection_flagged": False,
                "layers_used": [],
            }
        q_clean = (query or "").strip()
        q_lower = q_clean.lower()
        q_tokens = _tokenize(q_clean)
        candidates: list[tuple[tuple[int, int, float], dict[str, Any]]] = []

        for rec in self._load_records():
            layer = str(rec.get("layer") or "")
            if layer not in layers:
                continue
            st = rec.get("status")
            if st == "deleted":
                continue
            if st == "superseded" and not include_superseded:
                continue
            if rec.get("reliability") == "untrusted" and not include_untrusted:
                continue

            hay_title = str(rec.get("title") or "")
            hay_content = str(rec.get("content") or "")
            hay_tags = " ".join(str(t) for t in (rec.get("tags") or []))
            hay_conflict = str(rec.get("conflict_key") or "")
            hay_all = f"{hay_title} {hay_content} {hay_tags} {hay_conflict}".lower()

            score = 0
            if q_lower and len(q_lower) >= 3 and q_lower in hay_all:
                score += 6
            if q_tokens:
                rec_tokens = _tokenize(f"{hay_title} {hay_content} {hay_tags} {hay_conflict}")
                overlap = q_tokens & rec_tokens
                score += len(overlap) * 2
                if hay_conflict and any(tok in hay_conflict for tok in q_tokens):
                    score += 2
            if score < min_score:
                continue

            rank = (score, _LAYER_PRIORITY.get(layer, 0), float(rec.get("created_at_unix") or 0.0))
            candidates.append((rank, rec))

        candidates.sort(key=lambda item: item[0], reverse=True)
        selected = [rec for _rank, rec in candidates[: max(1, min(int(max_hits), 10))]]

        chunks: list[str] = []
        used_chars = 0
        flagged_any = False
        layers_used: list[str] = []
        safe_hits: list[dict[str, Any]] = []
        for rec in selected:
            layer = str(rec["layer"])
            if layer not in layers_used:
                layers_used.append(layer)
            flagged = bool(rec.get("prompt_injection_flagged"))
            flagged_any = flagged_any or flagged
            line = (
                f"[{layer} | origem={rec.get('origin')} | confiabilidade={rec.get('reliability')}] "
                f"{redact_text(str(rec.get('title') or ''))}: {redact_text(str(rec.get('content') or ''))[:400]}"
            )
            if used_chars + len(line) + 1 > max_chars:
                remaining = max_chars - used_chars
                if remaining > 40:
                    chunks.append(line[:remaining])
                break
            chunks.append(line)
            used_chars += len(line) + 1
            safe_hits.append(
                {
                    "record_id": rec.get("record_id"),
                    "layer": layer,
                    "title": rec.get("title"),
                    "origin": rec.get("origin"),
                    "reliability": rec.get("reliability"),
                    "conflict_key": rec.get("conflict_key"),
                    "prompt_injection_flagged": flagged,
                }
            )

        return {
            "memory_enabled": True,
            "hits_count": len(safe_hits),
            "hits": safe_hits,
            "context_text": "\n".join(chunks),
            "prompt_injection_flagged": flagged_any,
            "layers_used": layers_used,
            "excluded_superseded": not include_superseded,
            "excluded_untrusted": not include_untrusted,
        }

    def stats(self) -> dict[str, Any]:
        records = self._load_records()
        by_layer: dict[str, dict[str, int]] = {}
        for layer in MEMORY_LAYERS:
            lrecs = [r for r in records if r.get("layer") == layer]
            by_layer[layer] = {
                "active": sum(1 for r in lrecs if r.get("status") == "active"),
                "superseded": sum(1 for r in lrecs if r.get("status") == "superseded"),
                "deleted": sum(1 for r in lrecs if r.get("status") == "deleted"),
            }
        audit_count = 0
        if self.audit_path.is_file():
            audit_count = sum(1 for ln in self.audit_path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip())
        return {
            "memory_enabled": is_memory_enabled(),
            "hub_dir": str(self.hub_dir),
            "total_records": len(records),
            "by_layer": by_layer,
            "deletion_audit_events": audit_count,
        }
