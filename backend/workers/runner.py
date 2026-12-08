"""Compatibility shim.

ARCHITECTURE.md lists ``workers/runner.py`` both as ``backend/app/workers/``
(module boundary) and ``backend/workers/`` (file-ownership list). The canonical
implementation lives in ``app/workers/runner.py``; this module re-exports it so
both import paths work.

    from app.workers.runner import ExecutionWorker, run_once, loop_forever
    from workers.runner import ExecutionWorker  # equivalent shim
"""

from app.workers.runner import (  # noqa: F401
    IN_FLIGHT_STATUSES,
    LIFECYCLE,
    ExecutionRunner,
    ExecutionWorker,
    Runner,
    InMemoryExecutionStore,
    SqlAlchemyExecutionStore,
    Worker,
    WorkerConfig,
    WorkerError,
    loop_forever,
    poll_db_for_queued,
    recovery_on_startup,
    run_once,
)

__all__ = [
    "ExecutionWorker",
    "Worker",
    "ExecutionRunner",
    "Runner",
    "WorkerConfig",
    "InMemoryExecutionStore",
    "SqlAlchemyExecutionStore",
    "WorkerError",
    "IN_FLIGHT_STATUSES",
    "LIFECYCLE",
    "poll_db_for_queued",
    "recovery_on_startup",
    "run_once",
    "loop_forever",
]
