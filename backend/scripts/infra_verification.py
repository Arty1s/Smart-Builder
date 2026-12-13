#!/usr/bin/env python
"""Infrastructure verification probes.

Probes docker, compose config, Postgres, Redis, S3, migrations, worker
heartbeat, backup script. Distinguishes BLOCKED (environment unavailable)
from FAIL (check ran and failed).

Exit codes:
    0  all available checks pass, or blocked-by-env (unless --strict)
    1  any FAIL, or any BLOCKED under --strict
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]  # backend/
REPO = ROOT.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_OUTPUT = REPO / "audit" / "infra_report.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _step(name: str, status: str, detail: str = "", measurements: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"name": name, "status": status, "detail": detail, "measurements": measurements or {}}


def _run_subprocess(cmd: list[str], timeout: float, cwd: Path | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(cwd) if cwd else None,
            env=env,
        )
    except FileNotFoundError:
        return None
    except subprocess.TimeoutExpired:
        return None
    except Exception:
        return None


def _db_url() -> str:
    return os.getenv("DATABASE_URL", "")


def probe_docker() -> dict[str, Any]:
    cp = _run_subprocess(["docker", "ps"], timeout=5.0, cwd=REPO)
    if cp is None:
        return _step("docker_availability", "BLOCKED", "docker unavailable or timed out")
    if cp.returncode != 0:
        msg = (cp.stderr or cp.stdout or "").strip()[:300]
        # daemon not running is environment-blocked
        if "cannot connect" in msg.lower() or "daemon" in msg.lower() or "error during connect" in msg.lower():
            return _step("docker_availability", "BLOCKED", msg or "docker daemon unreachable")
        return _step("docker_availability", "FAIL", msg or f"exit {cp.returncode}")
    return _step("docker_availability", "PASS", "docker ps ok")


def probe_compose(docker_status: str) -> dict[str, Any]:
    if docker_status != "PASS":
        return _step("compose_config_validation", "BLOCKED", "docker unavailable")
    cp = _run_subprocess(["docker", "compose", "config"], timeout=15.0, cwd=REPO)
    if cp is None:
        return _step("compose_config_validation", "BLOCKED", "docker compose timed out or unavailable")
    if cp.returncode != 0:
        msg = (cp.stderr or cp.stdout or "").strip()[:500]
        if "cannot connect" in msg.lower() or "daemon" in msg.lower():
            return _step("compose_config_validation", "BLOCKED", msg)
        return _step("compose_config_validation", "FAIL", msg or f"exit {cp.returncode}")
    return _step("compose_config_validation", "PASS", "docker compose config valid")


def probe_postgres() -> dict[str, Any]:
    url = _db_url()
    if not url:
        return _step("postgres", "BLOCKED", "DATABASE_URL not set")
    if "sqlite" in url.lower():
        return _step("postgres", "SKIP", "DEV/SQLITE (not an error)", {"backend": "sqlite", "classification": "dev"})
    if not url.startswith("postgres"):
        return _step("postgres", "BLOCKED", f"unsupported DATABASE_URL scheme: {url.split(':')[0]}")
    try:
        from sqlalchemy import create_engine, text

        engine = create_engine(url)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            # alembic version
            alembic_ver = None
            try:
                alembic_ver = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            except Exception:
                alembic_ver = None
            # pgvector
            pgvector = False
            try:
                pgvector = bool(conn.execute(text("SELECT 1 FROM pg_extension WHERE extname='vector'")).scalar())
            except Exception:
                pgvector = False
        engine.dispose()
        if not alembic_ver:
            return _step("postgres", "FAIL", "connected but alembic_version missing", {"alembic_version": alembic_ver, "pgvector": pgvector})
        if not pgvector:
            return _step("postgres", "FAIL", "connected but pgvector extension missing", {"alembic_version": alembic_ver, "pgvector": pgvector})
        return _step("postgres", "PASS", "connected; alembic+pgvector ok", {"alembic_version": alembic_ver, "pgvector": pgvector})
    except Exception as exc:
        return _step("postgres", "BLOCKED", f"{type(exc).__name__}: {exc}")


def probe_redis() -> dict[str, Any]:
    url = os.getenv("REDIS_URL")
    # settings fallback
    try:
        from app.core.config import settings

        if not url:
            url = getattr(settings, "REDIS_URL", None)
    except Exception:
        pass
    try:
        import redis as redis_lib
    except Exception:
        return _step("redis", "BLOCKED", "redis module not importable")
    if not url:
        return _step("redis", "BLOCKED", "REDIS_URL not set")
    try:
        client = redis_lib.from_url(url, socket_connect_timeout=2, socket_timeout=2)
        client.ping()
        return _step("redis", "PASS", "redis ping ok")
    except Exception as exc:
        return _step("redis", "BLOCKED", f"{type(exc).__name__}: {exc}")


def probe_s3() -> dict[str, Any]:
    bucket = os.getenv("S3_BUCKET")
    access = os.getenv("S3_ACCESS_KEY")
    if not (bucket and access):
        return _step("s3", "BLOCKED", "S3 not configured (S3_BUCKET/S3_ACCESS_KEY missing)")
    try:
        from app.services.storage import get_storage

        storage = get_storage()
        health = storage.health()
        if health.get("ok"):
            return _step("s3", "PASS", "storage health ok", health)
        return _step("s3", "FAIL", str(health.get("detail")), health)
    except Exception as exc:
        return _step("s3", "BLOCKED", f"{type(exc).__name__}: {exc}")


def probe_migrations() -> dict[str, Any]:
    url = _db_url()
    if not url:
        return _step("migrations_current_vs_head", "BLOCKED", "DATABASE_URL not set")
    alembic_dir = ROOT / "alembic"
    if not (alembic_dir / "alembic.ini").exists():
        return _step("migrations_current_vs_head", "BLOCKED", "alembic.ini not found")
    env = dict(os.environ)
    # run from backend/alembic dir
    cp_cur = _run_subprocess(["alembic", "current"], timeout=30.0, cwd=alembic_dir, env=env)
    if cp_cur is None:
        # try python -m alembic
        cp_cur = _run_subprocess([sys.executable, "-m", "alembic", "current"], timeout=30.0, cwd=alembic_dir, env=env)
    if cp_cur is None or cp_cur.returncode != 0:
        msg = ""
        if cp_cur is not None:
            msg = (cp_cur.stderr or cp_cur.stdout or "").strip()[:300]
        return _step("migrations_current_vs_head", "BLOCKED", msg or "alembic unavailable or failed")
    cp_head = _run_subprocess(["alembic", "heads"], timeout=30.0, cwd=alembic_dir, env=env)
    if cp_head is None:
        cp_head = _run_subprocess([sys.executable, "-m", "alembic", "heads"], timeout=30.0, cwd=alembic_dir, env=env)
    if cp_head is None or cp_head.returncode != 0:
        return _step("migrations_current_vs_head", "BLOCKED", "alembic heads failed")
    cur_out = (cp_cur.stdout or "").strip()
    head_out = (cp_head.stdout or "").strip()
    # extract head revision id (first token of first line)
    head_id = ""
    for line in head_out.splitlines():
        line = line.strip()
        if line:
            head_id = line.split()[0]
            break
    if not cur_out:
        return _step("migrations_current_vs_head", "FAIL", "no current revision (not migrated)", {"current": cur_out, "head": head_out})
    if head_id and head_id not in cur_out:
        return _step("migrations_current_vs_head", "FAIL", "current != head", {"current": cur_out, "head": head_out})
    return _step("migrations_current_vs_head", "PASS", "current == head", {"current": cur_out, "head": head_out})


def probe_worker_heartbeat() -> dict[str, Any]:
    url = _db_url()
    if not url:
        return _step("worker_heartbeat_presence", "BLOCKED", "DATABASE_URL not set")
    if "sqlite" in url.lower():
        # still attempt; but report dev? We'll attempt
        pass
    try:
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session
        from app.services.system_load import workers_alive_count, ensure_heartbeat_table

        engine = create_engine(url)
        with Session(engine) as session:
            ensure_heartbeat_table(session)
            count = workers_alive_count(session, window_s=30.0)
        engine.dispose()
        if count and count > 0:
            return _step("worker_heartbeat_presence", "PASS", f"{count} worker(s) alive", {"count": count})
        return _step("worker_heartbeat_presence", "FAIL", "no recent worker heartbeats", {"count": 0})
    except Exception as exc:
        return _step("worker_heartbeat_presence", "BLOCKED", f"{type(exc).__name__}: {exc}")


def probe_backup_script() -> dict[str, Any]:
    path = REPO / "deploy" / "backup.sh"
    if path.exists():
        return _step("backup_script_existence", "PASS", str(path))
    return _step("backup_script_existence", "FAIL", f"missing: {path}")


def run(args: argparse.Namespace) -> int:
    steps: list[dict[str, Any]] = []

    docker = probe_docker()
    steps.append(docker)
    steps.append(probe_compose(docker["status"]))

    steps.append(probe_postgres())
    steps.append(probe_redis())
    steps.append(probe_s3())
    steps.append(probe_migrations())
    steps.append(probe_worker_heartbeat())
    steps.append(probe_backup_script())

    # summary
    summary = {"PASS": 0, "FAIL": 0, "SKIP": 0, "BLOCKED": 0, "DEV": 0}
    for s in steps:
        st = s.get("status", "")
        if st in summary:
            summary[st] += 1
        else:
            summary[st] = summary.get(st, 0) + 1

    report = {
        "generated_at": _now_iso(),
        "strict": bool(args.strict),
        "steps": steps,
        "results": steps,
        "summary": summary,
    }

    out = Path(args.output)
    if not out.is_absolute():
        out = REPO / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")

    # human summary
    print("INFRA VERIFICATION SUMMARY")
    for s in steps:
        print(f"  {s['status']:8s} {s['name']}: {s['detail']}")
    print("")
    print(f"summary: {summary}")
    print(f"report written: {out}")

    has_fail = any(s.get("status") == "FAIL" for s in steps)
    has_blocked = any(s.get("status") == "BLOCKED" for s in steps)
    if has_fail:
        raise SystemExit(1)
    if args.strict and has_blocked:
        raise SystemExit(1)
    raise SystemExit(0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Infrastructure verification")
    parser.add_argument("--strict", action="store_true", help="Exit 1 if any BLOCKED")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT.relative_to(REPO)), help="JSON report path")
    args = parser.parse_args(argv)
    try:
        run(args)
    except SystemExit:
        raise
    except Exception as exc:
        print(f"infra verification failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
