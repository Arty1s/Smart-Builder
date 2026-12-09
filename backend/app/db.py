from __future__ import annotations

import os
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

DATABASE_URL = settings.DATABASE_URL


def _make_engine(url: str):
    connect_args = {}
    kwargs = {"future": True}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
        if ":memory:" in url:
            from sqlalchemy.pool import StaticPool

            kwargs["poolclass"] = StaticPool
    engine = create_engine(url, connect_args=connect_args, **kwargs)
    if url.startswith("sqlite"):
        from sqlalchemy import event

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        # Keep DROP TABLE working under the circular FKs in the test schema
        # (conftest drop_all) without weakening FK integrity for DML.
        @event.listens_for(engine, "before_cursor_execute")
        def _disable_fk_for_drop(conn, cursor, statement, parameters, context, executemany):
            if isinstance(statement, str) and statement.lstrip().upper().startswith("DROP TABLE"):
                cursor.execute("PRAGMA foreign_keys=OFF")

        @event.listens_for(engine, "after_cursor_execute")
        def _restore_fk_after_drop(conn, cursor, statement, parameters, context, executemany):
            if isinstance(statement, str) and statement.lstrip().upper().startswith("DROP TABLE"):
                cursor.execute("PRAGMA foreign_keys=ON")
    # Postgres (and other backends) enforce FKs server-side; no pragma needed.
    return engine


engine = _make_engine(DATABASE_URL)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True, class_=Session)


def get_base():
    from app.models import Base

    return Base


def init_db() -> None:
    if DATABASE_URL.startswith("sqlite:///"):
        path = DATABASE_URL.replace("sqlite:///", "", 1)
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
    try:
        from app.models import Base

        Base.metadata.create_all(bind=engine)
    except Exception:
        # Models may not be available yet; ignore.
        pass


def get_db_session() -> Session:
    return SessionLocal()
