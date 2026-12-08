"""Restore the application database from a backup.

Usage:
    python backend/scripts/restore.py --input <backup> --i-am-sure

In production this refuses to run without ``--i-am-sure``.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402


def _is_production() -> bool:
    env = (os.getenv("ENV") or os.getenv("APP_ENV") or getattr(settings, "environment", "dev") or "dev").lower()
    return env in {"production", "prod"}


def _is_sqlite(database_url: Optional[str] = None) -> bool:
    url = database_url or settings.DATABASE_URL
    return str(url).startswith("sqlite")


def _sqlite_path(database_url: Optional[str] = None) -> Path:
    url = database_url or settings.DATABASE_URL
    path = url.replace("sqlite:///", "", 1)
    return Path(path)


def restore_database(input_path: str, *, database_url: Optional[str] = None, i_am_sure: bool = False) -> None:
    if _is_production() and not i_am_sure:
        raise PermissionError("Refusing to run restore in production without --i-am-sure")
    url = database_url or settings.DATABASE_URL
    src = Path(input_path)
    if not src.exists():
        raise FileNotFoundError(f"Backup not found: {src}")
    if _is_sqlite(url):
        dest = _sqlite_path(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        return
    # PostgreSQL
    cmd = ["pg_restore", "--clean", "--if-exists", "-d", url, str(src)]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise RuntimeError("pg_restore not found on PATH") from exc
    except subprocess.CalledProcessError as exc:
        # Fall back to psql for plain dumps.
        try:
            with open(src, "rb") as fh:
                subprocess.run(["psql", url], stdin=fh, check=True, capture_output=True)
            return
        except Exception:
            raise RuntimeError(f"pg_restore failed: {exc.stderr}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description="Restore application database")
    parser.add_argument("--input", required=True, help="Backup file to restore")
    parser.add_argument("--i-am-sure", action="store_true", help="Required in production")
    parser.add_argument("--database-url", default=None, help="Override DATABASE_URL")
    args = parser.parse_args()

    try:
        restore_database(args.input, database_url=args.database_url, i_am_sure=args.i_am_sure)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print("restored")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())