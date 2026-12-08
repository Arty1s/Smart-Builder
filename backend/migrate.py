"""Database migration helper for MVP.

Uses SQLAlchemy create_all (no Alembic revision required). Run:
    python backend/migrate.py
"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from sqlalchemy import create_engine

from backend.app.models import Base

DB_URL = os.environ.get("DATABASE_URL", "sqlite:///./data/app.db")


def main() -> None:
    if DB_URL.startswith("sqlite:///"):
        path = DB_URL.replace("sqlite:///", "", 1)
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
    engine = create_engine(DB_URL, future=True)
    Base.metadata.create_all(engine)
    print("Migration (create_all) complete.")


if __name__ == "__main__":
    main()
