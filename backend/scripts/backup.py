"""Backup the application database.

Usage:
    python backend/scripts/backup.py --output-dir ./backups [--i-am-sure]

Supports SQLite (file copy) and PostgreSQL (pg_dump). In production this
refuses to run without ``--i-am-sure``.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402


def _is_production() -> bool:
    env = (os.getenv("ENV") or os.getenv("APP_ENV") or getattr(settings, "environment", "dev") or "dev").lower()
    return env in {"production", "prod"}


def _sqlite_path(database_url: Optional[str] = None) -> Path:
    url = database_url or settings.DATABASE_URL
    if not (url.startswith("sqlite:///") or url.startswith("sqlite:////")):
        raise ValueError("Not a sqlite database URL")
    path = url.replace("sqlite:///", "", 1)
    # handle sqlite:////absolute
    if path.startswith("/"):
        pass
    return Path(path)


def _is_sqlite(database_url: Optional[str] = None) -> bool:
    url = database_url or settings.DATABASE_URL
    return str(url).startswith("sqlite")


def backup_database(output_dir: str, *, database_url: Optional[str] = None, i_am_sure: bool = False) -> Path:
    if _is_production() and not i_am_sure:
        raise PermissionError("Refusing to run backup in production without --i-am-sure")
    url = database_url or settings.DATABASE_URL
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if _is_sqlite(url):
        src = _sqlite_path(url)
        if not src.exists():
            raise FileNotFoundError(f"SQLite database not found: {src}")
        dest = out / f"app-{ts}.db"
        shutil.copy2(src, dest)
        return dest
    # PostgreSQL
    dest = out / f"app-{ts}.dump"
    cmd = ["pg_dump", url, "-f", str(dest), "--format=custom"]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise RuntimeError("pg_dump not found on PATH") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"pg_dump failed: {exc.stderr}") from exc
    return dest


def main() -> int:
    parser = argparse.ArgumentParser(description="Backup application database")
    parser.add_argument("--output-dir", required=True, help="Directory to write backup into")
    parser.add_argument("--i-am-sure", action="store_true", help="Required in production")
    parser.add_argument("--database-url", default=None, help="Override DATABASE_URL")
    args = parser.parse_args()

    if _is_production() and not args.output_dir:
        print("error: --output-dir (backup dir) required in production", file=sys.stderr)
        return 2

    try:
        path = backup_database(
            args.output_dir,
            database_url=args.database_url,
            i_am_sure=args.i_am_sure,
        )
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(str(path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())