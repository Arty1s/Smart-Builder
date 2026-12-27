#!/usr/bin/env python3
"""Long-running execution worker: claims QUEUED executions and runs them.

Usage (inside the backend container):  python scripts/run_worker.py
Poll interval and batch size come from ``WorkerConfig`` defaults.
"""
from __future__ import annotations

import logging
import os
import signal
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

from app.db import SessionLocal  # noqa: E402
from app.workers.runner import ExecutionWorker, WorkerConfig  # noqa: E402


def main() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
    worker = ExecutionWorker(
        db_session_factory=SessionLocal,
        config=WorkerConfig(batch_size=int(os.environ.get("WORKER_BATCH_SIZE", "5"))),
    )

    def _stop(*_):
        worker.stop_requested = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    # The API polls OpenCode; the worker only forwards problems its calls hit.
    from app.services.opencode_monitor import start_background_monitor

    start_background_monitor(poll=False)
    logging.getLogger("worker").info("worker started")
    worker.loop_forever()


if __name__ == "__main__":
    main()
