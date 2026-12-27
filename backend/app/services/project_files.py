"""Project file management service.

Defines the ``project_files`` table on the shared ``Base.metadata`` (so dev/test
``create_all`` picks it up, mirroring ``feedback.py``) plus helpers for
sanitization, storage-key construction, and project-memory ingestion.
"""

from __future__ import annotations

import hashlib
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Optional

from sqlalchemy import Boolean, Column, DateTime, Integer, MetaData, String, Table, Text, select, func

try:  # package import (normal application path)
    from .. import models as _models
except ImportError:  # pragma: no cover - direct-file import in unit tests
    import models as _models  # type: ignore

try:
    from ..models import Base as _Base

    _metadata = _Base.metadata
except ImportError:  # pragma: no cover
    _metadata = MetaData()

__all__ = [
    "project_files",
    "project_file_versions",
    "ensure_table",
    "ConflictError",
    "TEXT_READABLE_EXTENSIONS",
    "is_text_like",
    "sanitize_folder",
    "validate_name",
    "sanitize_name",
    "build_storage_key",
    "ingest_into_memory",
    "delete_memory_document",
    "row_to_dict",
    "record_version",
    "list_versions",
    "current_version",
    "put_file_versioned",
]


TEXT_READABLE_EXTENSIONS = {
    "txt", "md", "json", "csv", "html", "css", "js", "ts", "py", "yaml", "yml",
}

ALLOWED_EXTENSIONS = {
    "txt", "md", "json", "csv", "pdf", "doc", "docx", "png", "jpg", "jpeg",
    "webp", "html", "css", "js", "ts", "py", "yaml", "yml",
}

_SAFE_SEGMENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def _ensure_metadata():
    global _metadata
    try:
        from ..models import Base as _B

        _metadata = _B.metadata
    except Exception:
        pass


_ensure_metadata()

class ConflictError(Exception):
    """Raised when an optimistic-concurrency version check fails."""

    def __init__(self, current_version: int = 0, message: str = "version conflict"):
        super().__init__(message)
        self.current_version = int(current_version or 0)


project_files = Table(
    "project_files",
    _metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("project_id", Integer, nullable=False, index=True),
    Column("organization_id", Integer, nullable=True, index=True),
    Column("uploaded_by", Integer, nullable=True),
    Column("folder", String(512), nullable=True),
    Column("name", String(255), nullable=False),
    Column("storage_key", String(1024), nullable=False),
    Column("content_type", String(128), nullable=True),
    Column("size", Integer, nullable=False, default=0),
    Column("memory_ingested", Boolean, nullable=False, default=False),
    Column("memory_document_id", Integer, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)),
    extend_existing=True,
)


project_file_versions = Table(
    "project_file_versions",
    _metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("file_id", Integer, nullable=False, index=True),
    Column("project_id", Integer, nullable=False, index=True),
    Column("version", Integer, nullable=False),
    Column("storage_key", String(1024), nullable=False),
    Column("size", Integer, nullable=False, default=0),
    Column("sha256", String(64), nullable=False),
    Column("execution_id", Integer, nullable=True),
    Column("note", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)),
    extend_existing=True,
)


def ensure_table(db: Any) -> None:
    bind = db.get_bind() if hasattr(db, "get_bind") else getattr(db, "bind", None)
    if bind is not None:
        project_files.create(bind=bind, checkfirst=True)
        project_file_versions.create(bind=bind, checkfirst=True)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _clean_path_value(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def sanitize_folder(folder: Any) -> str:
    """Normalize a folder path; raise ValueError on traversal/absolute paths."""
    raw = _clean_path_value(folder)
    if raw == "":
        return ""
    # Reject backslashes and absolute paths outright.
    if "\\" in raw:
        raise ValueError("invalid folder")
    if raw.startswith("/") or raw.startswith("~"):
        raise ValueError("invalid folder")
    # Normalize posix separators; reject empty segments / traversal.
    parts = []
    for seg in raw.split("/"):
        seg = seg.strip()
        if seg == "":
            continue
        if seg in (".", ".."):
            raise ValueError("invalid folder")
        if ".." in seg:
            raise ValueError("invalid folder")
        if not _SAFE_SEGMENT_RE.fullmatch(seg):
            # allow a slightly broader but still safe set by sanitizing? Spec says sanitize.
            # We'll reject unknown chars to keep storage keys valid.
            raise ValueError("invalid folder")
        parts.append(seg)
    if not parts:
        return ""
    return "/".join(parts)


_SAFE_CONTENT_TYPES = {
    "text/plain", "text/markdown", "text/csv", "text/css",
    "application/json", "application/pdf",
    "image/png", "image/jpeg", "image/webp",
    "application/javascript", "text/javascript",
    "application/yaml", "application/x-yaml", "text/yaml",
    "application/xml", "text/xml",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/octet-stream",
}
# Types that must never be served inline from user uploads (stored XSS).
_UNSAFE_SERVE_TYPES = {"text/html", "image/svg+xml"}


def sanitize_content_type(content_type: Any) -> str:
    """Allowlist a client-supplied MIME type (V4-003/V4-004); else octet-stream."""
    ct = (str(content_type or "").lower().split(";")[0].strip())
    if ct in _SAFE_CONTENT_TYPES:
        return ct
    if ct.startswith("text/") and ct not in _UNSAFE_SERVE_TYPES:
        return ct
    return "application/octet-stream"


def safe_serve_content_type(content_type: Any) -> str:
    """Content type safe to serve on download; HTML/SVG forced to binary."""
    ct = sanitize_content_type(content_type)
    if ct in _UNSAFE_SERVE_TYPES:
        return "application/octet-stream"
    return ct


def validate_name(name: Any) -> str:
    """Validate a file name for traversal/absolute paths; return stripped original."""
    raw = _clean_path_value(name)
    if raw == "":
        raise ValueError("name required")
    if "/" in raw or "\\" in raw:
        raise ValueError("invalid name")
    # V4-011: quotes/CR/LF/control chars would corrupt Content-Disposition.
    if any(ch in raw for ch in ('"', "'", "\r", "\n")) or any(ord(ch) < 32 for ch in raw):
        raise ValueError("invalid name")
    if ".." in raw:
        raise ValueError("invalid name")
    if raw.startswith("/") or raw.startswith("~") or raw.startswith("."):
        # leading dot files are allowed? storage keys can have dots mid; but reject hidden-ish? keep simple: allow if not traversal
        pass
    if "\x00" in raw:
        raise ValueError("invalid name")
    return raw


def sanitize_name(name: Any) -> str:
    """Return a storage-safe basename; raise ValueError on traversal/absolute paths."""
    raw = validate_name(name)
    base = raw
    # Remove characters not allowed in storage keys.
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    if not cleaned or not re.match(r"[A-Za-z0-9]", cleaned):
        cleaned = "file_" + cleaned
    cleaned = cleaned.lstrip(".")
    if not cleaned:
        cleaned = "file"
    if len(cleaned) > 200:
        cleaned = cleaned[:200]
    return cleaned


def is_text_like(content_type: Any, ext: str | None = None) -> bool:
    ct = (content_type or "").lower().split(";")[0].strip()
    if ct.startswith("text/"):
        return True
    if ct in (
        "application/json",
        "application/csv",
        "application/xml",
        "application/yaml",
        "application/x-yaml",
        "application/javascript",
        "application/x-javascript",
    ):
        return True
    # V4-014: exact MIME matching only — substring matching ("...json...")
    # widened the upload surface to arbitrary client-declared types.
    ext = (ext or "").lower().lstrip(".")
    return ext in TEXT_READABLE_EXTENSIONS


def build_storage_key(org_id: Any, project_id: Any, folder: str, filename: str) -> str:
    safe_folder = sanitize_folder(folder)
    safe_name = sanitize_name(filename)
    uid = uuid.uuid4().hex
    prefix = f"projects/{int(org_id)}/{int(project_id)}"
    if safe_folder:
        return f"{prefix}/{safe_folder}/{uid}-{safe_name}"
    return f"{prefix}/{uid}-{safe_name}"


def _read_text(data: bytes) -> str | None:
    if not data:
        return ""
    for enc in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    try:
        return data.decode("utf-8", errors="replace")
    except Exception:
        return None


def ingest_into_memory(
    db: Any,
    project: Any,
    user: Any,
    name: str,
    data: bytes,
    content_type: str | None,
) -> tuple[bool, Optional[int]]:
    """Ingest a text-readable file into project memory. Returns (ingested, doc_id)."""
    org_id = getattr(project, "organization_id", None)
    if org_id is None:
        return False, None
    ext = Path(name).suffix.lower().lstrip(".")
    if not is_text_like(content_type, ext):
        return False, None
    # Only ingest the explicitly text-readable set + text-like unknowns.
    if ext and ext not in TEXT_READABLE_EXTENSIONS and not (content_type or "").lower().startswith("text/"):
        # unknown extension but text-like content type still allowed
        ct = (content_type or "").lower()
        if not any(tok in ct for tok in ("text", "json", "csv", "yaml", "xml", "javascript")):
            return False, None
    content = _read_text(data)
    if content is None:
        return False, None
    try:
        from .retrieval import index_document

        doc = index_document(
            db,
            org_id=int(org_id),
            project_id=getattr(project, "id", None),
            user_id=getattr(user, "id", None),
            name=name,
            content=content,
            content_type=content_type or "text/plain",
            source="project_file",
        )
        return True, getattr(doc, "id", None)
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        return False, None


def delete_memory_document(db: Any, project: Any, doc_id: Optional[int]) -> bool:
    if not doc_id:
        return False
    org_id = getattr(project, "organization_id", None)
    if org_id is None:
        return False
    try:
        from .retrieval import delete_document

        return bool(delete_document(db, int(doc_id), int(org_id), project_id=getattr(project, "id", None)))
    except Exception:
        return False


def row_to_dict(row: Any) -> dict[str, Any]:
    mapping = dict(row._mapping) if hasattr(row, "_mapping") else dict(row)
    created = mapping.get("created_at")
    if isinstance(created, datetime):
        created = created.isoformat()
    return {
        "id": mapping.get("id"),
        "project_id": mapping.get("project_id"),
        "organization_id": mapping.get("organization_id"),
        "uploaded_by": mapping.get("uploaded_by"),
        "folder": mapping.get("folder"),
        "name": mapping.get("name"),
        "storage_key": mapping.get("storage_key"),
        "content_type": mapping.get("content_type"),
        "size": mapping.get("size"),
        "memory_ingested": bool(mapping.get("memory_ingested")),
        "memory_document_id": mapping.get("memory_document_id"),
        "created_at": created,
    }


def current_version(db: Any, file_id: Any) -> int:
    ensure_table(db)
    try:
        val = db.execute(
            select(func.max(project_file_versions.c.version)).where(
                project_file_versions.c.file_id == file_id
            )
        ).scalar()
    except Exception:
        return 0
    if val is None:
        return 0
    try:
        return int(val)
    except (TypeError, ValueError):
        return 0


def record_version(
    db: Any,
    file_id: Any,
    project_id: Any,
    storage_key: str,
    data: Any,
    execution_id: Any = None,
    note: Any = None,
) -> int:
    ensure_table(db)
    if isinstance(data, str):
        data = data.encode("utf-8")
    data = bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    new_version = current_version(db, file_id) + 1
    now = datetime.now(timezone.utc)
    db.execute(
        project_file_versions.insert().values(
            file_id=file_id,
            project_id=project_id,
            version=new_version,
            storage_key=storage_key,
            size=len(data),
            sha256=digest,
            execution_id=execution_id,
            note=note,
            created_at=now,
        )
    )
    try:
        db.commit()
    except Exception:
        try:
            db.flush()
        except Exception:
            pass
    return new_version


def list_versions(db: Any, file_id: Any) -> list[Any]:
    ensure_table(db)
    rows = db.execute(
        select(project_file_versions)
        .where(project_file_versions.c.file_id == file_id)
        .order_by(project_file_versions.c.version.asc())
    ).all()
    return list(rows)


def put_file_versioned(
    db: Any,
    *,
    project: Any,
    user: Any,
    folder: Any = "",
    name: Any,
    data: Any,
    content_type: Any = None,
    execution_id: Any = None,
    expected_version: Any = None,
    note: Any = None,
) -> dict[str, Any]:
    ensure_table(db)
    if isinstance(data, str):
        data = data.encode("utf-8")
    data = bytes(data)

    safe_folder = sanitize_folder(folder) if folder is not None else ""
    validate_name(name)
    folder_value = safe_folder if safe_folder else None

    project_id = getattr(project, "id", None)
    org_id = getattr(project, "organization_id", None)
    if org_id is None and user is not None:
        org_id = getattr(user, "organization_id", None)

    ct = sanitize_content_type(content_type or "application/octet-stream")

    # find existing
    existing = db.execute(
        select(project_files).where(
            project_files.c.project_id == project_id,
            project_files.c.folder == folder_value,
            project_files.c.name == name,
        )
    ).first()

    file_id = None
    if existing is not None:
        file_id = existing._mapping.get("id") if hasattr(existing, "_mapping") else existing[0]
        current = current_version(db, file_id)
        if expected_version is not None:
            try:
                ev = int(expected_version)
            except (TypeError, ValueError):
                ev = expected_version
            if ev != current:
                raise ConflictError(current)

    # storage put new key
    storage_key = build_storage_key(org_id, project_id, safe_folder, name)
    try:
        from app.services.storage import get_storage

        get_storage().put(storage_key, data, ct)
    except Exception:
        # fall back: try relative import style
        try:
            from .storage import get_storage as _gs

            _gs().put(storage_key, data, ct)
        except Exception:
            raise

    now = datetime.now(timezone.utc)
    if existing is not None:
        fid = file_id
        db.execute(
            project_files.update()
            .where(project_files.c.id == fid)
            .values(
                storage_key=storage_key,
                content_type=ct,
                size=len(data),
                uploaded_by=getattr(user, "id", None) if user is not None else None,
            )
        )
    else:
        result = db.execute(
            project_files.insert().values(
                project_id=project_id,
                organization_id=org_id,
                uploaded_by=getattr(user, "id", None) if user is not None else None,
                folder=folder_value,
                name=name,
                storage_key=storage_key,
                content_type=ct,
                size=len(data),
                memory_ingested=False,
                memory_document_id=None,
                created_at=now,
            )
        )
        fid = result.inserted_primary_key[0]

    db.flush()

    version = record_version(
        db,
        fid,
        project_id,
        storage_key,
        data,
        execution_id=execution_id,
        note=note,
    )

    db.commit()

    # Keep the searchable copy in step with the new contents.
    old_doc = existing._mapping.get("memory_document_id") if existing is not None else None
    if old_doc:
        ingested, doc_id = ingest_into_memory(db, project, user, name, data, ct)
        if ingested:
            db.execute(
                project_files.update()
                .where(project_files.c.id == fid)
                .values(memory_ingested=True, memory_document_id=doc_id)
            )
            db.commit()
            delete_memory_document(db, project, old_doc)

    row = db.execute(select(project_files).where(project_files.c.id == fid)).first()
    body = row_to_dict(row)
    body["version"] = version
    return body
