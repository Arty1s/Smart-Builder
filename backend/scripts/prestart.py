#!/usr/bin/env python3
"""Container pre-start: wait for the database, then bring the schema to head.

* Fresh database           -> create_all from the models, then ``alembic stamp head``.
* Database without alembic -> (created by an older create_all boot) stamp head.
* Database with alembic    -> ``alembic upgrade head``.

Safe to run on every deploy; it is idempotent.
"""
from __future__ import annotations

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
ROOT = os.path.dirname(BACKEND)
for p in (BACKEND, ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine, inspect, text  # noqa: E402

DB_URL = os.environ.get("DATABASE_URL", "sqlite:///./data/app.db")


def _wait_for_db(engine, attempts: int = 30) -> None:
    for i in range(attempts):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except Exception as exc:  # pragma: no cover - timing dependent
            print(f"[prestart] waiting for database ({i + 1}/{attempts}): {exc.__class__.__name__}")
            time.sleep(2)
    raise SystemExit("[prestart] database never became reachable")


def _alembic_config() -> Config:
    alembic_dir = os.path.join(BACKEND, "alembic")
    cfg = Config(os.path.join(alembic_dir, "alembic.ini"))
    cfg.set_main_option("script_location", alembic_dir)
    cfg.set_main_option("sqlalchemy.url", DB_URL)
    return cfg


def main() -> None:
    if DB_URL.startswith("sqlite:///"):
        parent = os.path.dirname(DB_URL.replace("sqlite:///", "", 1))
        if parent:
            os.makedirs(parent, exist_ok=True)
    engine = create_engine(DB_URL, future=True)
    _wait_for_db(engine)
    tables = set(inspect(engine).get_table_names())
    cfg = _alembic_config()

    if "alembic_version" in tables:
        print("[prestart] alembic upgrade head")
        command.upgrade(cfg, "head")
    else:
        # Importing the app registers every table and column, not only app.models.
        import app.main  # noqa: F401
        from app.models import Base

        print("[prestart] no alembic_version: create_all + stamp head")
        Base.metadata.create_all(engine)
        command.stamp(cfg, "head")
    print("[prestart] schema ready")


if __name__ == "__main__":
    main()
