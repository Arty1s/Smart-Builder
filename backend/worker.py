"""Standalone background worker process.

Claims QUEUED executions and drives them through the lifecycle using the
same ExecutionWorker the API uses in-process. Run alongside the API:

    python worker.py            # single-instance dev/prod worker
    python worker.py --once     # process one batch then exit (cron-friendly)

Environment: DATABASE_URL, worker poll settings via WorkerConfig.
"""
from __future__ import annotations

import argparse
import logging
import signal
import sys

from app.db import SessionLocal, init_db
from app.workers.runner import ExecutionWorker, WorkerConfig

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s worker %(message)s",
)
logger = logging.getLogger("skept.worker")

_stop = False


def _handle_signal(signum, _frame):  # noqa: ANN001
    global _stop
    _stop = True
    logger.info("received signal %s, finishing current batch then exiting", signum)


def main() -> int:
    parser = argparse.ArgumentParser(description="Skept execution worker")
    parser.add_argument("--once", action="store_true", help="process one batch and exit")
    parser.add_argument("--batch-size", type=int, default=5)
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=1.0,
        help="seconds between polls when idle",
    )
    args = parser.parse_args()

    init_db()
    worker = ExecutionWorker(
        db_session_factory=SessionLocal,
        config=WorkerConfig(batch_size=max(1, args.batch_size)),
    )

    requeued = worker.recovery_on_startup()
    if requeued:
        logger.info("recovered %d orphaned execution(s): %s", len(requeued), requeued)

    if args.once:
        claimed = worker.run_once()
        logger.info("processed %d execution(s)", claimed)
        return 0

    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_signal)

    import os
    import socket

    _worker_id = f"{socket.gethostname()}:{os.getpid()}"
    logger.info("worker started (batch=%d, poll=%.1fs, id=%s)", args.batch_size, args.poll_interval, _worker_id)
    while not _stop:
        try:
            # Shared-DB heartbeat so routing load snapshots can report real
            # worker availability across processes (system_load.workers_alive).
            from app.services.system_load import record_heartbeat

            _hb = SessionLocal()
            try:
                record_heartbeat(_hb, _worker_id)
            finally:
                _hb.close()
        except Exception:
            pass  # heartbeat must never break the work loop
        try:
            claimed = worker.run_once()
            if claimed:
                logger.info("processed %d execution(s)", claimed)
        except Exception:  # keep the loop alive; log with traceback
            logger.exception("worker batch failed")
        try:
            # Send finished results back to chat integrations (Telegram...).
            from app.services.integrations.service import deliver_pending_replies

            _db = SessionLocal()
            try:
                deliver_pending_replies(_db)
            finally:
                _db.close()
        except Exception:
            logger.exception("integration reply delivery failed")
        if _stop:
            break
        # short interruptible sleep
        import time

        deadline = time.monotonic() + max(0.05, args.poll_interval)
        while not _stop and time.monotonic() < deadline:
            time.sleep(0.05)
    logger.info("worker stopped cleanly")
    return 0


if __name__ == "__main__":
    sys.exit(main())
