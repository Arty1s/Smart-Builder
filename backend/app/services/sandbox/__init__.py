"""Best-effort subprocess sandbox (PHASE2_CONTRACT.md §5).

Public API::

    from app.services.sandbox import ExecutionPolicy, SandboxViolation, run_sandboxed

See :mod:`app.services.sandbox.runner` for enforced mechanisms and limitations,
and :mod:`app.services.sandbox.policy` for the declarative policy.
"""

from .policy import (
    BLACKHOLE_PROXY,
    DEFAULT_ENV_DENYLIST,
    PROXY_ENV_NAMES,
    SAFE_PASSTHROUGH_ENV,
    ExecutionPolicy,
    SandboxViolation,
)
from .runner import run_sandboxed

__all__ = [
    "ExecutionPolicy",
    "SandboxViolation",
    "run_sandboxed",
    "DEFAULT_ENV_DENYLIST",
    "SAFE_PASSTHROUGH_ENV",
    "PROXY_ENV_NAMES",
    "BLACKHOLE_PROXY",
]
