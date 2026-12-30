"""Gerenciador de ciclo de sessão temporária (9h / checkpoint 7h), backup verificável e retomada segura.

Princípios arquiteturais:
- Kaggle é um worker episódico, nunca servidor permanente.
- Nenhum arquivo de segredo, token, chave privada, cookie ou perfil de navegador entra no backup.
- Textos (.json, .log, .txt, .md, .csv) exportados passam por redação automática de segredos.
- Backups são gravados atomicamente (.tar.gz + .manifest.json com SHA-256 individual e global).
- A restauração verifica integridade e segurança do tar ANTES de extrair e faz merge monotônico
  nos checkpoints (tentativas/gerações antigas nunca sobrescrevem o estado mais recente).
- Um ledger de deduplicação impede reexecução de tarefas já concluídas e preserva bloqueios
  `needs_reconciliation` e `blocked_authorization`.
- Zero acesso direto a banco de dados e zero dependências fora da biblioteca padrão Python.
"""

from __future__ import annotations

import fnmatch
import hashlib
import io
import json
import os
import tarfile
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from .checkpoint import CheckpointError, CheckpointStore, StaleCheckpointError, TaskCheckpoint, sha256_file
from .safety import redact_mapping, redact_text

BACKUP_SCHEMA_VERSION = "1.0"
DEFAULT_MAX_SESSION_SECONDS = 9 * 3600           # 32400s (~9h)
DEFAULT_PREVENTIVE_CHECKPOINT_SECONDS = 7 * 3600  # 25200s (~7h)
DEFAULT_SHUTDOWN_MARGIN_SECONDS = 15 * 60         # 900s (15 min)
DEFAULT_MAX_SINGLE_FILE_BYTES = 10 * 1024 * 1024
DEFAULT_MAX_TOTAL_UNCOMPRESSED_BYTES = 250 * 1024 * 1024
DEFAULT_MAX_FILES = 2000

DEFAULT_CATEGORY_SUBDIRS: dict[str, str] = {
    "checkpoints": "checkpoints",
    "artifacts": "artifacts",
    "episodic_memory": "memory",
    "logs": "logs",
    "session_state": "session_state",
}

DEFAULT_EXCLUDED_PATTERNS: tuple[str, ...] = (
    ".env",
    ".env.*",
    "kaggle.json",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*cookie*",
    "*cookies*",
    "*chromium_profile*",
    "*credentials*",
    "*.sqlite3-shm",
    "*.sqlite3-wal",
    "*.token",
    ".git",
    "__pycache__",
    "node_modules",
)

DEFAULT_REDACT_EXTENSIONS: frozenset[str] = frozenset({".json", ".log", ".txt", ".md", ".csv"})

_STOP_ON_RESUME_CLASSIFICATIONS = frozenset({"needs_reconciliation", "blocked_authorization"})


class SessionBackupError(RuntimeError):
    """Erro operacional ao criar, inspecionar ou restaurar backup de sessão Kaggle."""


class BackupIntegrityError(SessionBackupError):
    """Erro de integridade, hash SHA-256 ou tentativa insegura dentro do arquivo de backup."""


@dataclass(frozen=True)
class SessionBudgetConfig:
    """Política temporal para sessões efêmeras do Kaggle."""

    max_session_seconds: int = DEFAULT_MAX_SESSION_SECONDS
    preventive_checkpoint_seconds: int = DEFAULT_PREVENTIVE_CHECKPOINT_SECONDS
    graceful_shutdown_margin_seconds: int = DEFAULT_SHUTDOWN_MARGIN_SECONDS

    def __post_init__(self) -> None:
        if self.max_session_seconds <= 0:
            raise ValueError("max_session_seconds deve ser > 0.")
        if self.preventive_checkpoint_seconds <= 0 or self.preventive_checkpoint_seconds >= self.max_session_seconds:
            raise ValueError("preventive_checkpoint_seconds deve estar entre 1 e max_session_seconds - 1.")
        if self.graceful_shutdown_margin_seconds < 0 or self.graceful_shutdown_margin_seconds >= self.max_session_seconds:
            raise ValueError("graceful_shutdown_margin_seconds deve estar entre 0 e max_session_seconds - 1.")


@dataclass(frozen=True)
class SessionBudgetSnapshot:
    """Fotografia legível do relógio da sessão Kaggle."""

    session_id: str
    state: str
    elapsed_seconds: float
    remaining_seconds: float
    seconds_until_checkpoint: float
    checkpoint_due: bool
    shutdown_imminent: bool
    expired: bool
    preventive_checkpoint_seconds: int
    max_session_seconds: int
    graceful_shutdown_margin_seconds: int
    recommended_action: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SessionBudgetTracker:
    """Acompanha o orçamento de uma sessão temporária usando relógio monotônico."""

    def __init__(
        self,
        session_id: str,
        config: SessionBudgetConfig | None = None,
        *,
        started_monotonic: float | None = None,
        started_epoch: float | None = None,
    ) -> None:
        clean_id = "".join(ch for ch in (session_id or "") if ch.isalnum() or ch in "-_.")
        if not clean_id:
            raise ValueError("session_id inválido.")
        self.session_id = clean_id[:80]
        self.config = config or SessionBudgetConfig()
        self.started_monotonic = time.monotonic() if started_monotonic is None else float(started_monotonic)
        self.started_epoch = time.time() if started_epoch is None else float(started_epoch)

    def evaluate(self, *, now_monotonic: float | None = None) -> SessionBudgetSnapshot:
        current = time.monotonic() if now_monotonic is None else float(now_monotonic)
        elapsed = max(0.0, current - self.started_monotonic)
        remaining = max(0.0, self.config.max_session_seconds - elapsed)
        until_ckpt = max(0.0, self.config.preventive_checkpoint_seconds - elapsed)

        expired = elapsed >= self.config.max_session_seconds
        shutdown_imminent = elapsed >= (self.config.max_session_seconds - self.config.graceful_shutdown_margin_seconds)
        checkpoint_due = elapsed >= self.config.preventive_checkpoint_seconds

        if expired:
            state = "expired"
            action = "Sessao atingiu o limite configurado; interrompa novas tarefas e restaure em nova sessao a partir do ultimo backup verificado."
        elif shutdown_imminent:
            state = "shutdown_imminent"
            action = "Encerramento iminente; nao inicie novas tarefas, finalize backup verificavel e libere leases via Gateway."
        elif checkpoint_due:
            state = "checkpoint_due"
            action = "Checkpoint preventivo (7h) atingido; gere e verifique backup completo antes do fim da sessao."
        else:
            state = "active"
            action = "Sessao dentro do orcamento normal; mantenha checkpoints por passo e heartbeats no Gateway."

        return SessionBudgetSnapshot(
            session_id=self.session_id,
            state=state,
            elapsed_seconds=round(elapsed, 2),
            remaining_seconds=round(remaining, 2),
            seconds_until_checkpoint=round(until_ckpt, 2),
            checkpoint_due=checkpoint_due,
            shutdown_imminent=shutdown_imminent,
            expired=expired,
            preventive_checkpoint_seconds=self.config.preventive_checkpoint_seconds,
            max_session_seconds=self.config.max_session_seconds,
            graceful_shutdown_margin_seconds=self.config.graceful_shutdown_margin_seconds,
            recommended_action=action,
        )


def load_session_lifecycle_config(path: str | Path) -> dict[str, Any]:
    """Carrega e valida o arquivo JSON não secreto de ciclo de sessão Kaggle."""
    cfg_path = Path(path)
    raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("schema_version") != 1:
        raise SessionBackupError("session_lifecycle.config.json inválido (schema_version != 1).")
    target = raw.get("target_notebook", {})
    if target.get("enable_internet") is not False or target.get("enable_gpu") is not False:
        raise SessionBackupError("Configuração insegura: enable_internet e enable_gpu devem permanecer false.")
    if target.get("allow_create_new_notebook") is not False:
        raise SessionBackupError("Configuração insegura: allow_create_new_notebook deve permanecer false.")
    lims = raw.get("kaggle_platform_limitations", {})
    if lims.get("direct_database_access_allowed") is not False:
        raise SessionBackupError("Configuração insegura: direct_database_access_allowed deve permanecer false.")
    budget = raw.get("session_budget", {})
    _ = SessionBudgetConfig(
        max_session_seconds=int(budget["max_session_seconds"]),
        preventive_checkpoint_seconds=int(budget["preventive_checkpoint_seconds"]),
        graceful_shutdown_margin_seconds=int(budget["graceful_shutdown_margin_seconds"]),
    )
    return raw


def is_forbidden_backup_path(
    rel_path: str | PurePosixPath,
    *,
    excluded_patterns: tuple[str, ...] = DEFAULT_EXCLUDED_PATTERNS,
) -> bool:
    """Retorna True se qualquer segmento ou nome corresponder a padrão sensível/proibido."""
    posix = PurePosixPath(str(rel_path).replace("\\", "/"))
    parts = [p.lower() for p in posix.parts if p not in ("", ".")]
    if not parts:
        return True
    for part in parts:
        if part == "..":
            return True
        for pattern in excluded_patterns:
            if fnmatch.fnmatch(part, pattern.lower()):
                return True
    name_lower = parts[-1]
    for pattern in excluded_patterns:
        if fnmatch.fnmatch(name_lower, pattern.lower()):
            return True
    return False


def _validate_safe_archive_member_name(name: str) -> PurePosixPath:
    if not name or "\x00" in name or name.startswith("/") or name.startswith("\\"):
        raise BackupIntegrityError(f"Caminho inseguro dentro do backup: {name!r}")
    normalized = name.replace("\\", "/")
    if len(normalized) >= 2 and normalized[1] == ":" and normalized[0].isalpha():
        raise BackupIntegrityError(f"Caminho absoluto Windows proibido no backup: {name!r}")
    pure = PurePosixPath(normalized)
    if pure.is_absolute() or any(part in ("..", "") for part in pure.parts):
        raise BackupIntegrityError(f"Travessia de caminho detectada no backup: {name!r}")
    return pure


def _atomic_write_bytes(destination: Path, data: bytes) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_suffix(destination.suffix + ".tmp")
    with tmp.open("wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, destination)


def _sanitize_export_bytes(file_path: Path, raw_bytes: bytes, redact_extensions: frozenset[str]) -> tuple[bytes, bool]:
    ext = file_path.suffix.lower()
    if ext not in redact_extensions:
        return raw_bytes, False
    text = raw_bytes.decode("utf-8", errors="replace")
    if ext == ".json":
        try:
            obj = json.loads(text)
            # Preserva byte a byte somente wrappers genuinos e integros do CheckpointStore.
            if (
                isinstance(obj, dict)
                and isinstance(obj.get("payload_sha256"), str)
                and isinstance(obj.get("checkpoint"), dict)
            ):
                recomputed = hashlib.sha256(
                    json.dumps(obj["checkpoint"], ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
                ).hexdigest()
                if recomputed == obj["payload_sha256"]:
                    return raw_bytes, False
            cleaned_obj = redact_mapping(obj)
            cleaned_text = json.dumps(cleaned_obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
            return cleaned_text.encode("utf-8"), True
        except json.JSONDecodeError:
            pass
    cleaned = redact_text(text)
    changed = cleaned != text
    return cleaned.encode("utf-8"), changed


def build_session_ledger(checkpoint_store: CheckpointStore) -> dict[str, Any]:
    """Constrói ledger auditável de tarefas a partir dos checkpoints locais verificados."""
    completed_task_keys: set[str] = set()
    completed_task_ids: set[str] = set()
    needs_reconciliation_tasks: set[str] = set()
    blocked_authorization_tasks: set[str] = set()
    executed_action_keys: set[str] = set()
    task_summaries: list[dict[str, Any]] = []
    integrity_errors: list[dict[str, str]] = []

    if checkpoint_store.checkpoint_dir.is_dir():
        for task_dir in sorted(checkpoint_store.checkpoint_dir.iterdir()):
            if not task_dir.is_dir():
                continue
            latest_path = task_dir / "latest.json"
            if not latest_path.is_file():
                continue
            try:
                ckpt = checkpoint_store.load_latest(task_dir.name)
            except (CheckpointError, ValueError, KeyError, json.JSONDecodeError) as exc:
                integrity_errors.append({"task_dir": task_dir.name, "error": redact_text(str(exc))})
                continue

            if ckpt.status == "completed":
                completed_task_keys.add(ckpt.idempotency_key)
                completed_task_ids.add(ckpt.task_id)
            if ckpt.classification == "needs_reconciliation":
                needs_reconciliation_tasks.add(ckpt.task_id)
            if ckpt.classification == "blocked_authorization":
                blocked_authorization_tasks.add(ckpt.task_id)
            for key in ckpt.executed_action_keys:
                executed_action_keys.add(str(key))

            task_summaries.append(
                {
                    "task_id": ckpt.task_id,
                    "workflow_id": ckpt.workflow_id,
                    "idempotency_key": ckpt.idempotency_key,
                    "attempt": ckpt.attempt,
                    "lease_id": ckpt.lease_id,
                    "lease_generation": ckpt.lease_generation,
                    "step_index": ckpt.step_index,
                    "max_steps": ckpt.max_steps,
                    "status": ckpt.status,
                    "classification": ckpt.classification,
                    "executed_action_count": len(ckpt.executed_action_keys),
                    "updated_at_epoch": ckpt.updated_at_epoch,
                }
            )

    return {
        "schema_version": BACKUP_SCHEMA_VERSION,
        "generated_at_epoch": time.time(),
        "completed_task_keys": sorted(completed_task_keys),
        "completed_task_ids": sorted(completed_task_ids),
        "needs_reconciliation_tasks": sorted(needs_reconciliation_tasks),
        "blocked_authorization_tasks": sorted(blocked_authorization_tasks),
        "executed_action_keys": sorted(executed_action_keys),
        "task_count": len(task_summaries),
        "tasks": task_summaries,
        "integrity_errors": integrity_errors,
    }


def evaluate_task_resume_eligibility(
    ledger: dict[str, Any],
    *,
    task_id: str,
    idempotency_key: str,
) -> dict[str, Any]:
    """Decide de forma fail-closed se uma tarefa pode ser iniciada/retomada em nova sessão."""
    completed_keys = set(ledger.get("completed_task_keys", []))
    completed_ids = set(ledger.get("completed_task_ids", []))
    recon_ids = set(ledger.get("needs_reconciliation_tasks", []))
    auth_ids = set(ledger.get("blocked_authorization_tasks", []))

    if idempotency_key in completed_keys or task_id in completed_ids:
        return {
            "decision": "skip_already_completed",
            "allow_execution": False,
            "reason": "Tarefa ja concluida em sessao anterior; reexecucao bloqueada para evitar duplicacao.",
        }
    if task_id in recon_ids:
        return {
            "decision": "block_needs_reconciliation",
            "allow_execution": False,
            "reason": "Tarefa anterior teve efeito externo incerto (needs_reconciliation); exige reconciliacao explicita.",
        }
    if task_id in auth_ids:
        return {
            "decision": "block_authorization_required",
            "allow_execution": False,
            "reason": "Tarefa anterior parou por login/MFA/CAPTCHA/sessao expirada (blocked_authorization); retomada automatica proibida.",
        }
    for task in ledger.get("tasks", []):
        if isinstance(task, dict) and task.get("task_id") == task_id:
            return {
                "decision": "allow_resume_from_checkpoint",
                "allow_execution": True,
                "resume_from_attempt": int(task.get("attempt", 0)),
                "previous_step_index": int(task.get("step_index", 0)),
                "previous_status": task.get("status"),
                "reason": "Checkpoint integro localizado; retomar com nova lease via Gateway HTTPS e sem reutilizar sessao grafica anterior.",
            }
    return {
        "decision": "allow_new_task",
        "allow_execution": True,
        "reason": "Nenhum historico previo para esta tarefa no ledger da sessao.",
    }


@dataclass
class BackupFileEntry:
    archive_path: str
    category: str
    size_bytes: int
    sha256: str
    redacted_on_export: bool = False


def create_verified_session_backup(
    *,
    session_id: str,
    source_root: str | Path,
    backup_dir: str | Path,
    category_subdirs: dict[str, str] | None = None,
    budget_snapshot: SessionBudgetSnapshot | None = None,
    excluded_patterns: tuple[str, ...] = DEFAULT_EXCLUDED_PATTERNS,
    redact_extensions: frozenset[str] = DEFAULT_REDACT_EXTENSIONS,
    max_single_file_bytes: int = DEFAULT_MAX_SINGLE_FILE_BYTES,
    max_total_uncompressed_bytes: int = DEFAULT_MAX_TOTAL_UNCOMPRESSED_BYTES,
    max_files: int = DEFAULT_MAX_FILES,
    notes: str = "",
) -> dict[str, Any]:
    """Cria arquivo `.tar.gz` atômico + manifesto SHA-256 com tudo que precisa ser preservado."""
    clean_session = "".join(ch for ch in (session_id or "") if ch.isalnum() or ch in "-_")
    if not clean_session:
        raise SessionBackupError("session_id inválido para backup.")

    src = Path(source_root).resolve()
    dst_dir = Path(backup_dir).resolve()
    dst_dir.mkdir(parents=True, exist_ok=True)
    categories = dict(category_subdirs or DEFAULT_CATEGORY_SUBDIRS)

    ckpt_dir = src / categories.get("checkpoints", "checkpoints")
    art_dir = src / categories.get("artifacts", "artifacts")
    ckpt_store = CheckpointStore(ckpt_dir, art_dir)
    ledger = build_session_ledger(ckpt_store)

    entries: list[BackupFileEntry] = []
    skipped_forbidden: list[str] = []
    total_bytes = 0

    timestamp_tag = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    archive_name = f"eda_session_backup_{clean_session}_{timestamp_tag}.tar.gz"
    manifest_name = f"eda_session_backup_{clean_session}_{timestamp_tag}.manifest.json"
    archive_path = dst_dir / archive_name
    manifest_path = dst_dir / manifest_name

    tmp_archive = archive_path.with_suffix(archive_path.suffix + ".tmp")
    try:
        with tarfile.open(tmp_archive, mode="w:gz") as tar:
            for category, subdir in sorted(categories.items()):
                cat_dir = src / subdir
                if not cat_dir.is_dir():
                    continue
                for root_dir, dirnames, filenames in os.walk(cat_dir, followlinks=False):
                    # Não entra em diretórios proibidos nem symlinks.
                    kept_dirs: list[str] = []
                    for d in sorted(dirnames):
                        d_path = Path(root_dir) / d
                        rel_d = d_path.relative_to(src).as_posix()
                        if d_path.is_symlink() or is_forbidden_backup_path(rel_d, excluded_patterns=excluded_patterns):
                            skipped_forbidden.append(rel_d)
                        else:
                            kept_dirs.append(d)
                    dirnames[:] = kept_dirs

                    for fname in sorted(filenames):
                        f_path = Path(root_dir) / fname
                        rel_f = f_path.relative_to(src).as_posix()
                        if f_path.is_symlink() or not f_path.is_file():
                            skipped_forbidden.append(rel_f)
                            continue
                        if is_forbidden_backup_path(rel_f, excluded_patterns=excluded_patterns):
                            skipped_forbidden.append(rel_f)
                            continue
                        raw = f_path.read_bytes()
                        if len(raw) > max_single_file_bytes:
                            raise SessionBackupError(
                                f"Arquivo '{rel_f}' excede max_single_file_bytes ({len(raw)} > {max_single_file_bytes})."
                            )
                        data, was_redacted = _sanitize_export_bytes(f_path, raw, redact_extensions)
                        if len(entries) + 1 > max_files:
                            raise SessionBackupError(f"Limite máximo de arquivos no backup atingido ({max_files}).")
                        if total_bytes + len(data) > max_total_uncompressed_bytes:
                            raise SessionBackupError("Limite máximo total descompactado do backup atingido.")
                        file_sha = hashlib.sha256(data).hexdigest()
                        info = tarfile.TarInfo(name=rel_f)
                        info.size = len(data)
                        info.mtime = int(f_path.stat().st_mtime)
                        info.mode = 0o600
                        tar.addfile(info, io.BytesIO(data))
                        entries.append(
                            BackupFileEntry(
                                archive_path=rel_f,
                                category=category,
                                size_bytes=len(data),
                                sha256=file_sha,
                                redacted_on_export=was_redacted,
                            )
                        )
                        total_bytes += len(data)

            # Inclui ledger de deduplicação dentro do próprio backup para retomada autocontida.
            ledger_bytes = (json.dumps(ledger, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
            ledger_rel = "session_state/session_ledger.json"
            ledger_sha = hashlib.sha256(ledger_bytes).hexdigest()
            ledger_info = tarfile.TarInfo(name=ledger_rel)
            ledger_info.size = len(ledger_bytes)
            ledger_info.mtime = int(time.time())
            ledger_info.mode = 0o600
            tar.addfile(ledger_info, io.BytesIO(ledger_bytes))
            entries.append(
                BackupFileEntry(
                    archive_path=ledger_rel,
                    category="session_state",
                    size_bytes=len(ledger_bytes),
                    sha256=ledger_sha,
                    redacted_on_export=False,
                )
            )
            total_bytes += len(ledger_bytes)

        with tmp_archive.open("rb") as fh:
            os.fsync(fh.fileno())
        os.replace(tmp_archive, archive_path)
    finally:
        if tmp_archive.exists():
            tmp_archive.unlink(missing_ok=True)

    archive_sha = sha256_file(archive_path)
    manifest: dict[str, Any] = {
        "schema_version": BACKUP_SCHEMA_VERSION,
        "session_id": clean_session,
        "created_at_epoch": time.time(),
        "created_at_utc": timestamp_tag,
        "archive_filename": archive_name,
        "archive_sha256": archive_sha,
        "archive_size_bytes": int(archive_path.stat().st_size),
        "total_uncompressed_bytes": total_bytes,
        "file_count": len(entries),
        "category_subdirs": categories,
        "session_budget": budget_snapshot.to_dict() if budget_snapshot is not None else None,
        "ledger_summary": {
            "task_count": ledger["task_count"],
            "completed_task_keys": ledger["completed_task_keys"],
            "needs_reconciliation_tasks": ledger["needs_reconciliation_tasks"],
            "blocked_authorization_tasks": ledger["blocked_authorization_tasks"],
            "executed_action_keys_count": len(ledger["executed_action_keys"]),
            "integrity_errors_count": len(ledger["integrity_errors"]),
        },
        "skipped_forbidden_count": len(skipped_forbidden),
        "skipped_forbidden_paths": sorted(skipped_forbidden),
        "notes": redact_text(notes)[:500],
        "files": [asdict(e) for e in entries],
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _atomic_write_bytes(manifest_path, manifest_bytes)
    try:
        os.chmod(archive_path, 0o600)
        os.chmod(manifest_path, 0o600)
    except OSError:
        pass

    return {
        "ok": True,
        "archive_path": str(archive_path),
        "manifest_path": str(manifest_path),
        "archive_sha256": archive_sha,
        "file_count": len(entries),
        "total_uncompressed_bytes": total_bytes,
        "skipped_forbidden_count": len(skipped_forbidden),
        "ledger_summary": manifest["ledger_summary"],
    }


def _resolve_manifest_path(archive_path: Path, manifest_path: str | Path | None) -> Path:
    if manifest_path is not None:
        return Path(manifest_path).resolve()
    name = archive_path.name
    if name.endswith(".tar.gz"):
        return archive_path.with_name(name[: -len(".tar.gz")] + ".manifest.json")
    return archive_path.with_suffix(".manifest.json")


def verify_session_backup(
    archive_path: str | Path,
    manifest_path: str | Path | None = None,
    *,
    excluded_patterns: tuple[str, ...] = DEFAULT_EXCLUDED_PATTERNS,
    max_total_uncompressed_bytes: int = DEFAULT_MAX_TOTAL_UNCOMPRESSED_BYTES,
    max_files: int = DEFAULT_MAX_FILES,
) -> dict[str, Any]:
    """Valida SHA-256 global, segurança dos membros tar e SHA-256 de cada arquivo."""
    arch = Path(archive_path).resolve()
    if not arch.is_file():
        raise BackupIntegrityError(f"Arquivo de backup inexistente: {arch}")
    man = _resolve_manifest_path(arch, manifest_path)
    if not man.is_file():
        raise BackupIntegrityError(f"Manifesto SHA-256 inexistente: {man}")

    try:
        manifest = json.loads(man.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BackupIntegrityError(f"Manifesto de backup JSON inválido: {exc.msg}") from exc

    if not isinstance(manifest, dict) or manifest.get("schema_version") != BACKUP_SCHEMA_VERSION:
        raise BackupIntegrityError("Versão de schema de manifesto incompatível.")

    expected_arch_sha = str(manifest.get("archive_sha256", ""))
    actual_arch_sha = sha256_file(arch)
    if not expected_arch_sha or actual_arch_sha != expected_arch_sha:
        raise BackupIntegrityError(
            f"SHA-256 do arquivo de backup diverge (esperado={expected_arch_sha[:12]}..., obtido={actual_arch_sha[:12]}...)."
        )

    expected_files: dict[str, dict[str, Any]] = {}
    for entry in manifest.get("files", []):
        if not isinstance(entry, dict) or not entry.get("archive_path") or not entry.get("sha256"):
            raise BackupIntegrityError("Entrada inválida no manifesto de backup.")
        safe = _validate_safe_archive_member_name(str(entry["archive_path"])).as_posix()
        expected_files[safe] = entry

    seen_members: set[str] = set()
    total_size = 0
    try:
        with tarfile.open(arch, mode="r:gz") as tar:
            members = tar.getmembers()
            if len(members) > max_files:
                raise BackupIntegrityError(f"Backup excede limite de arquivos ({len(members)} > {max_files}).")
            for member in members:
                if member.issym() or member.islnk() or not member.isfile():
                    raise BackupIntegrityError(f"Tipo de membro proibido no backup: {member.name!r}")
                safe_rel = _validate_safe_archive_member_name(member.name).as_posix()
                if is_forbidden_backup_path(safe_rel, excluded_patterns=excluded_patterns):
                    raise BackupIntegrityError(f"Arquivo proibido/sensível detectado no backup: {safe_rel!r}")
                if safe_rel in seen_members:
                    raise BackupIntegrityError(f"Entrada duplicada no backup: {safe_rel!r}")
                if safe_rel not in expected_files:
                    raise BackupIntegrityError(f"Arquivo não listado no manifesto: {safe_rel!r}")
                total_size += int(member.size)
                if total_size > max_total_uncompressed_bytes:
                    raise BackupIntegrityError("Backup excede limite máximo de bytes descompactados.")
                extracted = tar.extractfile(member)
                if extracted is None:
                    raise BackupIntegrityError(f"Falha ao ler membro do backup: {safe_rel!r}")
                content = extracted.read()
                if len(content) != int(expected_files[safe_rel]["size_bytes"]):
                    raise BackupIntegrityError(f"Tamanho divergente para '{safe_rel}'.")
                file_sha = hashlib.sha256(content).hexdigest()
                if file_sha != str(expected_files[safe_rel]["sha256"]):
                    raise BackupIntegrityError(f"SHA-256 divergente para '{safe_rel}'.")
                seen_members.add(safe_rel)
    except tarfile.TarError as exc:
        raise BackupIntegrityError(f"Arquivo tar.gz corrompido ou inválido: {exc}") from exc

    missing = sorted(set(expected_files.keys()) - seen_members)
    if missing:
        raise BackupIntegrityError(f"Arquivos listados no manifesto ausentes no arquivo: {missing[:5]}")

    return {
        "valid": True,
        "archive_path": str(arch),
        "manifest_path": str(man),
        "archive_sha256": actual_arch_sha,
        "session_id": manifest.get("session_id"),
        "file_count": len(seen_members),
        "total_uncompressed_bytes": total_size,
        "ledger_summary": manifest.get("ledger_summary", {}),
    }


def _merge_checkpoint_file(src_file: Path, target_store: CheckpointStore) -> str:
    """Mescla um checkpoint usando guarda monotônica (nunca regride attempt/generation/step)."""
    wrapper = json.loads(src_file.read_text(encoding="utf-8"))
    payload = wrapper.get("checkpoint")
    expected_hash = str(wrapper.get("payload_sha256", ""))
    if not isinstance(payload, dict) or not expected_hash:
        raise BackupIntegrityError(f"Checkpoint restaurado inválido: {src_file.name}")
    recomputed = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
    ).hexdigest()
    if recomputed != expected_hash:
        raise BackupIntegrityError(f"SHA-256 inválido no checkpoint restaurado: {src_file.name}")

    from .checkpoint import ArtifactRecord

    artifacts = [ArtifactRecord(**a) for a in payload.get("artifacts", [])]
    ckpt = TaskCheckpoint(
        schema_version=str(payload["schema_version"]),
        task_id=str(payload["task_id"]),
        workflow_id=str(payload["workflow_id"]),
        idempotency_key=str(payload["idempotency_key"]),
        attempt=int(payload["attempt"]),
        lease_id=str(payload["lease_id"]),
        lease_generation=int(payload["lease_generation"]),
        step_index=int(payload["step_index"]),
        max_steps=int(payload["max_steps"]),
        status=str(payload["status"]),
        current_url=str(payload.get("current_url", "")),
        last_action=payload.get("last_action"),
        classification=payload.get("classification"),
        reason=payload.get("reason"),
        started_at_epoch=float(payload["started_at_epoch"]),
        updated_at_epoch=float(payload["updated_at_epoch"]),
        elapsed_seconds=float(payload["elapsed_seconds"]),
        screenshots_count=int(payload.get("screenshots_count", 0)),
        total_artifact_bytes=int(payload.get("total_artifact_bytes", 0)),
        executed_action_keys=list(payload.get("executed_action_keys", [])),
        artifacts=artifacts,
        metadata=dict(payload.get("metadata", {})),
    )
    try:
        target_store.save(ckpt)
        return "merged"
    except StaleCheckpointError:
        return "skipped_stale"


def restore_session_backup(
    archive_path: str | Path,
    target_root: str | Path,
    manifest_path: str | Path | None = None,
    *,
    category_subdirs: dict[str, str] | None = None,
    excluded_patterns: tuple[str, ...] = DEFAULT_EXCLUDED_PATTERNS,
) -> dict[str, Any]:
    """Verifica integridade e restaura backup em nova sessão com merge monotônico de checkpoints."""
    verification = verify_session_backup(
        archive_path,
        manifest_path,
        excluded_patterns=excluded_patterns,
    )
    arch = Path(verification["archive_path"])
    dst = Path(target_root).resolve()
    dst.mkdir(parents=True, exist_ok=True)
    categories = dict(category_subdirs or DEFAULT_CATEGORY_SUBDIRS)
    ckpt_subdir = categories.get("checkpoints", "checkpoints")
    art_subdir = categories.get("artifacts", "artifacts")
    target_store = CheckpointStore(dst / ckpt_subdir, dst / art_subdir)

    restored_files: list[str] = []
    checkpoints_merged = 0
    checkpoints_skipped_stale = 0

    with tempfile.TemporaryDirectory(prefix="eda_restore_stage_") as staging:
        stage_root = Path(staging).resolve()
        with tarfile.open(arch, mode="r:gz") as tar:
            for member in tar.getmembers():
                safe_rel = _validate_safe_archive_member_name(member.name)
                if member.issym() or member.islnk() or not member.isfile():
                    raise BackupIntegrityError(f"Membro não regular bloqueado na restauração: {member.name!r}")
                out_path = (stage_root / safe_rel.as_posix()).resolve()
                if not str(out_path).startswith(str(stage_root) + os.sep):
                    raise BackupIntegrityError(f"Escape de staging bloqueado: {member.name!r}")
                out_path.parent.mkdir(parents=True, exist_ok=True)
                extracted = tar.extractfile(member)
                if extracted is None:
                    raise BackupIntegrityError(f"Falha ao extrair {member.name!r}")
                out_path.write_bytes(extracted.read())

        for root_dir, _dirnames, filenames in os.walk(stage_root):
            for fname in sorted(filenames):
                src_file = Path(root_dir) / fname
                rel = src_file.relative_to(stage_root)
                rel_posix = rel.as_posix()
                if rel_posix.startswith(ckpt_subdir + "/") and fname == "latest.json":
                    outcome = _merge_checkpoint_file(src_file, target_store)
                    if outcome == "merged":
                        checkpoints_merged += 1
                    else:
                        checkpoints_skipped_stale += 1
                    continue
                if rel_posix.startswith(ckpt_subdir + "/") and fname.endswith(".json"):
                    # Copia histórico de passos apenas se não existir (preserva tentativas).
                    dest_file = (dst / rel_posix).resolve()
                    if not str(dest_file).startswith(str(dst) + os.sep):
                        raise BackupIntegrityError(f"Escape de destino bloqueado: {rel_posix!r}")
                    if not dest_file.exists():
                        _atomic_write_bytes(dest_file, src_file.read_bytes())
                        restored_files.append(rel_posix)
                    continue

                if rel_posix == f"{categories.get('session_state', 'session_state')}/session_clock.json":
                    # Nao herda o relogio de 7h/9h da sessao encerrada como se fosse o relogio da nova sessao.
                    prev_clock = dst / categories.get("session_state", "session_state") / "previous_session_clock.json"
                    _atomic_write_bytes(prev_clock, src_file.read_bytes())
                    restored_files.append(prev_clock.relative_to(dst).as_posix())
                    continue

                dest_file = (dst / rel_posix).resolve()
                if not str(dest_file).startswith(str(dst) + os.sep):
                    raise BackupIntegrityError(f"Escape de destino bloqueado: {rel_posix!r}")
                _atomic_write_bytes(dest_file, src_file.read_bytes())
                restored_files.append(rel_posix)

    ledger = build_session_ledger(target_store)
    return {
        "ok": True,
        "source_session_id": verification.get("session_id"),
        "archive_sha256": verification["archive_sha256"],
        "target_root": str(dst),
        "restored_files_count": len(restored_files),
        "checkpoints_merged": checkpoints_merged,
        "checkpoints_skipped_stale": checkpoints_skipped_stale,
        "ledger": ledger,
        "reused_live_session": False,
        "note": (
            "Sessao restaurada a partir de backup verificado. "
            "Sessao grafica/Agent S3 e leases antigas NAO sao reutilizadas; solicite nova lease ao Gateway HTTPS."
        ),
    }
