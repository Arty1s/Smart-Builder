"""Storage backend abstraction.

Default :class:`LocalStorage` keeps objects on the local filesystem under
``STORAGE_PATH/objects/<key>``. When ``S3_BUCKET`` and ``S3_ACCESS_KEY`` are
set, :func:`get_storage` returns an :class:`S3Storage` backed by boto3.
"""
from __future__ import annotations

import hashlib
import os
import re
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Protocol

MAX_OBJECT_BYTES = 25 * 1024 * 1024

_SECRET_KEY_PARTS = re.compile(r"[^A-Za-z0-9._/\-]")


def _storage_path() -> str:
    return os.getenv("STORAGE_PATH", "./storage")


def validate_key(key: str) -> str:
    """Validate a storage key; raise ``ValueError`` for unsafe keys."""
    if not isinstance(key, str) or not key.strip():
        raise ValueError("storage key must be a non-empty string")
    key = key.strip()
    if key.startswith("/") or key.startswith("\\"):
        raise ValueError("storage key must not be absolute")
    # normalise separators to posix
    if "\\" in key:
        raise ValueError("storage key must use '/' separators")
    parts = [p for p in key.split("/") if p != ""]
    if len(parts) != len(key.split("/")) - (1 if key.endswith("/") else 0):
        # reject empty segments / trailing slash
        if "//" in key or key.endswith("/"):
            raise ValueError("storage key must not contain empty segments")
    if not parts:
        raise ValueError("storage key must not be empty")
    for part in parts:
        if part in (".", ".."):
            raise ValueError("storage key must not contain traversal segments")
        if part.startswith("."):
            # allow hidden? keep strict-ish but allow dotted names like .sha256? no
            pass
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", part):
            raise ValueError(f"unsafe storage key segment: {part!r}")
    # extra safety: no drive letters / traversal
    if ".." in key:
        raise ValueError("storage key must not contain '..'")
    return key


def tenant_key(org_id: Any, key: str) -> str:
    """Return ``org-{id}/<key>`` and enforce that the given key already lives
    under that tenant prefix (or is bare, in which case it is prefixed).

    Every object written or read on behalf of a tenant must pass through this
    so one org can never address another org's objects.
    """
    if org_id is None:
        raise ValueError("tenant_key requires an organization id")
    prefix = f"org-{int(org_id)}/"
    key = validate_key(key)
    if key.startswith("org-"):
        if not key.startswith(prefix):
            raise ValueError("storage key does not belong to this tenant")
        return key
    return validate_key(prefix + key)


class StorageBackend(Protocol):
    def put(self, key: str, data: Any, content_type: Optional[str] = None) -> Dict[str, Any]: ...

    def get(self, key: str) -> bytes: ...

    def signed_url(self, key: str, ttl: int = 3600) -> str: ...

    def delete(self, key: str) -> None: ...

    def health(self) -> Dict[str, Any]: ...


class LocalStorage:
    def __init__(self, base_path: Optional[str] = None):
        self.base_path = Path(base_path or _storage_path()).resolve()
        self.objects_dir = self.base_path / "objects"

    def _path(self, key: str) -> Path:
        key = validate_key(key)
        target = self.objects_dir.joinpath(*key.split("/"))
        # containment check
        try:
            target.resolve().relative_to(self.objects_dir.resolve())
        except Exception:
            raise ValueError("storage key escaped storage root")
        return target

    def _sidecar(self, path: Path) -> Path:
        return path.with_name(path.name + ".sha256")

    def put(self, key: str, data: Any, content_type: Optional[str] = None) -> Dict[str, Any]:
        key = validate_key(key)
        if isinstance(data, str):
            data = data.encode("utf-8")
        data = bytes(data)
        if len(data) > MAX_OBJECT_BYTES:
            raise ValueError("content exceeds 25MB limit")
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(data).hexdigest()
        tmp = path.with_name(path.name + f".tmp-{uuid.uuid4().hex}")
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except Exception:
                pass
        os.replace(tmp, path)
        try:
            self._sidecar(path).write_text(digest, encoding="utf-8")
        except Exception:
            pass
        return {
            "backend": "local",
            "key": key,
            "size": len(data),
            "size_bytes": len(data),
            "sha256": digest,
            "content_type": content_type,
        }

    def get(self, key: str) -> bytes:
        path = self._path(key)
        if not path.exists():
            raise FileNotFoundError(f"storage object not found: {key}")
        data = path.read_bytes()
        sidecar = self._sidecar(path)
        if sidecar.exists():
            expected = sidecar.read_text(encoding="utf-8").strip()
            actual = hashlib.sha256(data).hexdigest()
            if expected and expected != actual:
                raise ValueError("storage integrity mismatch")
        return data

    def signed_url(self, key: str, ttl: int = 3600) -> str:
        validate_key(key)
        token = uuid.uuid4().hex
        return f"/storage/{key}?token={token}&expires={ttl}"

    def delete(self, key: str) -> None:
        path = self._path(key)
        try:
            path.unlink(missing_ok=True)
        except Exception:
            pass
        try:
            self._sidecar(path).unlink(missing_ok=True)
        except Exception:
            pass

    def health(self) -> Dict[str, Any]:
        try:
            self.objects_dir.mkdir(parents=True, exist_ok=True)
            probe = self.objects_dir / f".health-{uuid.uuid4().hex}"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return {"backend": "local", "ok": True, "detail": str(self.base_path)}
        except Exception as exc:
            return {"backend": "local", "ok": False, "detail": str(exc)}


class S3Storage:
    def __init__(
        self,
        bucket: Optional[str] = None,
        access_key: Optional[str] = None,
        secret_key: Optional[str] = None,
        endpoint_url: Optional[str] = None,
        region: Optional[str] = None,
    ):
        self.bucket = bucket or os.getenv("S3_BUCKET")
        self.access_key = access_key or os.getenv("S3_ACCESS_KEY")
        self.secret_key = secret_key or os.getenv("S3_SECRET_KEY") or os.getenv("S3_SECRET_ACCESS_KEY")
        self.endpoint_url = endpoint_url if endpoint_url is not None else os.getenv("S3_ENDPOINT_URL")
        self.region = region or os.getenv("S3_REGION") or os.getenv("AWS_REGION")
        import boto3

        self._boto3 = boto3
        self.client = boto3.client(
            "s3",
            endpoint_url=self.endpoint_url,
            aws_access_key_id=self.access_key,
            aws_secret_access_key=self.secret_key,
            region_name=self.region,
        )

    def put(self, key: str, data: Any, content_type: Optional[str] = None) -> Dict[str, Any]:
        key = validate_key(key)
        if isinstance(data, str):
            data = data.encode("utf-8")
        data = bytes(data)
        if len(data) > MAX_OBJECT_BYTES:
            raise ValueError("content exceeds 25MB limit")
        digest = hashlib.sha256(data).hexdigest()
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type or "application/octet-stream",
        )
        return {
            "backend": "s3",
            "key": key,
            "size": len(data),
            "size_bytes": len(data),
            "sha256": digest,
            "content_type": content_type,
        }

    def get(self, key: str) -> bytes:
        key = validate_key(key)
        resp = self.client.get_object(Bucket=self.bucket, Key=key)
        return resp["Body"].read()

    def signed_url(self, key: str, ttl: int = 3600) -> str:
        key = validate_key(key)
        return self.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=int(ttl),
        )

    def delete(self, key: str) -> None:
        key = validate_key(key)
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def health(self) -> Dict[str, Any]:
        try:
            self.client.head_bucket(Bucket=self.bucket)
            return {"backend": "s3", "ok": True, "detail": self.bucket}
        except Exception as exc:
            return {"backend": "s3", "ok": False, "detail": str(exc)}


def get_storage() -> StorageBackend:
    if os.getenv("S3_BUCKET") and os.getenv("S3_ACCESS_KEY"):
        return S3Storage()
    return LocalStorage()


__all__ = [
    "StorageBackend",
    "LocalStorage",
    "S3Storage",
    "get_storage",
    "validate_key",
    "MAX_OBJECT_BYTES",
]