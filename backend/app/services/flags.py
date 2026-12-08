"""Feature flags service.

Storage model
-------------
Flags are resolved from three layers, in increasing precedence:

1. Environment defaults (``FEATURE_FLAGS`` / ``FEATURE_FLAGS_DEFAULTS`` JSON
   blobs, or individual ``FEATURE_FLAG_<NAME>`` variables).
2. File-backed overrides stored as JSON under the configured storage path
   (``FEATURE_FLAGS_FILE``, default ``data/feature_flags.json``).
3. In-memory overrides used as a fallback when the storage file cannot be
   read or written (so a read-only / unwritable filesystem never breaks boot
   or admin operations).

Writes are atomic (temp file + ``os.replace``). All filesystem errors are
logged and swallowed; the in-memory layer keeps the current process consistent.

NOTE: There is no ``feature_flags`` table in the ORM yet (see models.py). This
file-backed approach is a deliberate, migration-free interim. A future
revision should add a ``feature_flags`` table and migrate these overrides into
it; until then this module is the single source of truth.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_lock = threading.RLock()
_memory_overrides: dict[str, bool] = {}


def _storage_path() -> Path:
    raw = os.getenv("FEATURE_FLAGS_FILE")
    if raw:
        return Path(raw)
    return Path("data") / "feature_flags.json"


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on", "enabled"}:
            return True
        if lowered in {"0", "false", "no", "off", "disabled", ""}:
            return False
    return bool(value)


def _env_defaults() -> dict[str, bool]:
    out: dict[str, bool] = {}
    for env_name in ("FEATURE_FLAGS", "FEATURE_FLAGS_DEFAULTS"):
        raw = os.getenv(env_name)
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
        except Exception:
            continue
        if isinstance(parsed, dict):
            for key, val in parsed.items():
                out[str(key)] = _coerce_bool(val)
    for key, val in os.environ.items():
        if key.startswith("FEATURE_FLAG_"):
            name = key[len("FEATURE_FLAG_"):].strip().lower()
            if name:
                out[name] = _coerce_bool(val)
    return out


def _read_file() -> dict[str, bool]:
    path = _storage_path()
    try:
        if not path.exists():
            return {}
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception as exc:
        logger.warning("feature flags: cannot read %s: %s", path, exc)
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, bool] = {}
    for key, val in data.items():
        try:
            out[str(key)] = _coerce_bool(val)
        except Exception:
            continue
    return out


def _atomic_write(path: Path, data: dict[str, bool]) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        logger.warning("feature flags: cannot create dir %s: %s", path.parent, exc)
        return False
    tmp_path: str | None = None
    try:
        fd, tmp_path = tempfile.mkstemp(dir=str(path.parent), prefix=".flags_")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, sort_keys=True, indent=2)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except Exception:
                pass
        os.replace(tmp_path, path)
        return True
    except Exception as exc:
        logger.warning("feature flags: cannot write %s: %s", path, exc)
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        return False


def _merged_overrides() -> dict[str, bool]:
    """File overrides + in-memory overrides (memory wins)."""
    merged = _read_file()
    merged.update(_memory_overrides)
    return merged


def get_flags_map() -> dict[str, bool]:
    """Return the fully resolved flag map (env defaults + overrides)."""
    with _lock:
        result = dict(_env_defaults())
        result.update(_merged_overrides())
        return result


def list_flags() -> list[dict[str, Any]]:
    with _lock:
        env = _env_defaults()
        file_overrides = _read_file()
        memory = dict(_memory_overrides)
        names = set(env) | set(file_overrides) | set(memory)
        out: list[dict[str, Any]] = []
        for name in sorted(names):
            if name in memory:
                source = "memory"
            elif name in file_overrides:
                source = "file"
            else:
                source = "env"
            out.append({"name": name, "enabled": bool(get_flags_map().get(name, False)), "source": source})
        return out


def is_enabled(name: str, default: bool = False) -> bool:
    with _lock:
        resolved = get_flags_map()
        if name in resolved:
            return bool(resolved[name])
        return bool(default)


def set_flag(name: str, enabled: bool) -> dict[str, Any]:
    name = str(name).strip()
    if not name:
        raise ValueError("flag name is required")
    with _lock:
        _memory_overrides[name] = bool(enabled)
        # persist full override set (file overrides + memory)
        merged = _read_file()
        merged.update(_memory_overrides)
        _atomic_write(_storage_path(), merged)
        return {"name": name, "enabled": bool(enabled), "source": "file"}


def set_flags(mapping: dict[str, Any]) -> list[dict[str, Any]]:
    with _lock:
        for key, val in (mapping or {}).items():
            _memory_overrides[str(key)] = _coerce_bool(val)
        merged = _read_file()
        merged.update(_memory_overrides)
        _atomic_write(_storage_path(), merged)
        return list_flags()


def delete_flag(name: str) -> bool:
    name = str(name).strip()
    with _lock:
        _memory_overrides.pop(name, None)
        file_overrides = _read_file()
        if name in file_overrides:
            del file_overrides[name]
            _atomic_write(_storage_path(), file_overrides)
        return True


def reset_for_tests() -> None:
    """Clear in-memory overrides (tests only)."""
    with _lock:
        _memory_overrides.clear()
