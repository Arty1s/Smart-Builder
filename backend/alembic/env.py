"""Alembic env - imports models so metadata is available."""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)  # backend/
ROOT = os.path.dirname(BACKEND)  # project root
for p in (ROOT, BACKEND):
    if p not in sys.path:
        sys.path.insert(0, p)

from alembic import context
from sqlalchemy import create_engine, pool

from backend.app.models import Base

config = context.config
target_metadata = Base.metadata

DB_URL = os.environ.get("DATABASE_URL", config.get_main_option("sqlalchemy.url"))
if DB_URL.startswith("sqlite:///"):
    _p = DB_URL.replace("sqlite:///", "", 1)
    _parent = os.path.dirname(_p)
    if _parent:
        os.makedirs(_parent, exist_ok=True)


def run_migrations_offline() -> None:
    context.configure(url=DB_URL, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(DB_URL, poolclass=pool.NullPool, future=True)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
