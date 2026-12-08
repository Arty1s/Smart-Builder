"""Best-effort sandboxed subprocess execution (PHASE2_CONTRACT.md §5).

What is enforced here
---------------------
* an executable allowlist resolved through ``realpath`` (no arbitrary binaries),
* workdir scoped under ``ExecutionPolicy.storage_root``; every input path and
  path-like argv entry is resolved and containment-checked (``..`` traversal,
  absolute escapes and symlink escapes raise :class:`SandboxViolation`),
* a scrubbed environment (secrets stripped, proxies blackholed by default),
* wall-clock timeout, a 1 MiB combined output cap and a best-effort memory cap,
* a fresh temp workdir per job that is **always** removed in a ``finally``.

Windows
-------
A Job Object is created best-effort via ``ctypes`` with a per-job user-time
limit and process/job memory limits, and the child is assigned to it. On
timeout the whole job is terminated so grandchildren die too. Job creation,
assignment and termination are individually guarded: if the platform, the
privileges, or a nested-job restriction prevent them, we fall back to
``Popen.kill()`` + ``communicate(timeout=...)``. The result reports whether a
Job Object was actually active (``sandbox.job_object``) so callers can tell.
This is deliberately written so Windows CI (often already inside a job) never
breaks.

Linux / production parity
-------------------------
This module does *not* pretend to be a full OS jail on POSIX. The production
worker profile must run the same command in a container, e.g.::

    docker run --rm --network none --read-only \
      --tmpfs /work:rw,noexec,nosuid,size=64m \
      --memory 256m --pids-limit 64 --cpus 1 \
      --user 65534:65534 --security-opt seccomp=./seccomp.json \
      -w /work <worker-image> python -I -c '...'

POSIX ``resource`` limits below are only a development backstop. Even with the
container profile, hostile code should be treated as untrusted: no in-process
sandbox is a security boundary against a determined attacker.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path, PurePath
from typing import Any, Iterator, Mapping, Sequence

from .policy import ExecutionPolicy, SandboxViolation

_READ_SIZE = 65536


# ---------------------------------------------------------------------------
# Windows Job Object (best-effort, fully guarded)
# ---------------------------------------------------------------------------

if os.name == "nt":  # pragma: no cover - exercised only on Windows
    import ctypes
    import ctypes.wintypes as wintypes

    JOB_OBJECT_LIMIT_JOB_TIME = 0x00000004
    JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
    JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
    JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0x00000800
    JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_ulonglong),
            ("WriteOperationCount", ctypes.c_ulonglong),
            ("OtherOperationCount", ctypes.c_ulonglong),
            ("ReadTransferCount", ctypes.c_ulonglong),
            ("WriteTransferCount", ctypes.c_ulonglong),
            ("OtherTransferCount", ctypes.c_ulonglong),
        ]

    class _BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong),
            ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_void_p),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

else:  # pragma: no cover - keeps imports clean on POSIX
    ctypes = None  # type: ignore[assignment]
    wintypes = None  # type: ignore[assignment]


def _kernel32() -> Any | None:
    if os.name != "nt" or ctypes is None:  # type: ignore[comparison-overlap]
        return None
    try:
        return ctypes.WinDLL("kernel32", use_last_error=True)
    except Exception:
        return None


@contextmanager
def _win_job(policy: ExecutionPolicy) -> Iterator[Any | None]:
    """Yield a configured Job Object handle or ``None`` (fallback)."""
    if os.name != "nt":
        yield None
        return
    k32 = _kernel32()
    job: Any | None = None
    # Setup failures degrade to "no job" but must never escape: a Job Object is
    # an optimization, not a precondition for running the command.
    try:
        if k32 is not None:
            k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.SetInformationJobObject.argtypes = [
                wintypes.HANDLE,
                ctypes.c_int,
                ctypes.c_void_p,
                wintypes.UINT,
            ]
            k32.SetInformationJobObject.restype = wintypes.BOOL
            k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            k32.AssignProcessToJobObject.restype = wintypes.BOOL
            k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
            k32.TerminateJobObject.restype = wintypes.BOOL
            k32.CloseHandle.argtypes = [wintypes.HANDLE]

            job = k32.CreateJobObjectW(None, None)
            if job:
                flags = (
                    JOB_OBJECT_LIMIT_JOB_TIME
                    | JOB_OBJECT_LIMIT_PROCESS_MEMORY
                    | JOB_OBJECT_LIMIT_JOB_MEMORY
                    | JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
                )
                info = _EXTENDED_LIMIT_INFORMATION()
                info.BasicLimitInformation.LimitFlags = flags
                # 100-nanosecond units; enforced in addition to the Popen timeout.
                info.BasicLimitInformation.PerJobUserTimeLimit = int(policy.timeout_s * 10_000_000)
                memory_bytes = policy.max_memory_mb * 1024 * 1024
                info.ProcessMemoryLimit = memory_bytes
                info.JobMemoryLimit = memory_bytes
                ok = k32.SetInformationJobObject(
                    job,
                    JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                    ctypes.byref(info),
                    ctypes.sizeof(info),
                )
                if not ok:
                    k32.CloseHandle(job)
                    job = None
    except Exception:
        if job and k32 is not None:
            try:
                k32.CloseHandle(job)
            except Exception:
                pass
        job = None

    try:
        yield job
    finally:
        if job and k32 is not None:
            try:
                k32.CloseHandle(job)
            except Exception:
                pass


def _assign_job(job: Any | None, proc: subprocess.Popen) -> bool:
    if not job or os.name != "nt":
        return False
    try:
        handle = getattr(proc, "_handle", None)
        if handle is None:
            return False
        k32 = _kernel32()
        if k32 is None:
            return False
        return bool(k32.AssignProcessToJobObject(job, int(handle)))
    except Exception:
        return False


def _terminate_job(job: Any | None) -> bool:
    if not job or os.name != "nt":
        return False
    try:
        k32 = _kernel32()
        return bool(k32 is not None and k32.TerminateJobObject(job, 1))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# POSIX memory/time backstop (development only; containers in production)
# ---------------------------------------------------------------------------


def _set_posix_limits(policy: ExecutionPolicy) -> None:
    try:
        import resource

        memory = policy.max_memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        cpu = max(1, int(policy.timeout_s) + 1)
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
        resource.setrlimit(resource.RLIMIT_FSIZE, (10 * 1024 * 1024,) * 2)
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (ImportError, OSError, ValueError):
        pass


# ---------------------------------------------------------------------------
# Argument validation helpers
# ---------------------------------------------------------------------------


def _looks_like_path(arg: str) -> bool:
    """Cheap filter so flag values / code strings are not treated as paths."""
    if not arg or arg.startswith("-"):
        return False
    if arg == "." or arg == "..":
        return True
    parsed = PurePath(arg)
    if parsed.is_absolute() or parsed.drive or parsed.root:
        return True
    if ".." in parsed.parts:
        return True
    return "/" in arg or "\\" in arg


def _normalize_cmd(cmd: str | Sequence[Any]) -> list[str]:
    if isinstance(cmd, str):
        try:
            argv = shlex.split(cmd)
        except ValueError as exc:
            raise SandboxViolation(f"Invalid command string: {exc}") from exc
    else:
        argv = [str(part) for part in cmd]
    if not argv or not argv[0]:
        raise SandboxViolation("Empty command")
    return argv


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def run_sandboxed(
    cmd: str | Sequence[Any],
    policy: ExecutionPolicy,
    *,
    env_overrides: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Run ``cmd`` under ``policy`` and return a bounded, JSON-safe result dict.

    Raises :class:`SandboxViolation` *before* spawning when the executable,
    workdir or any checked path escapes the policy. Launch failures are also
    reported as ``SandboxViolation``. Timeouts and non-zero exits are ordinary
    results (``timed_out`` / ``exit_code`` / ``ok``), not exceptions.

    The per-job workdir is created with ``tempfile.mkdtemp`` under the storage
    root and removed in a ``finally`` block on every exit path, including
    timeouts, violations and child failures.
    """
    argv = _normalize_cmd(cmd)
    executable = policy.resolve_binary(argv[0])
    argv[0] = str(executable)

    # Validate explicit input paths and any argv entry that looks like a path.
    policy.check_input_paths()
    for arg in argv[1:]:
        if _looks_like_path(arg):
            policy.check_path(arg)  # validates only; argv is left untouched

    auto_workdir: Path | None = None
    try:
        if policy.workdir is not None:
            workdir = policy.resolve_workdir()
        else:
            auto_workdir = Path(tempfile.mkdtemp(prefix="job_", dir=str(policy.root)))
            workdir = auto_workdir

        overrides: dict[str, str] = {
            "TEMP": str(workdir),
            "TMP": str(workdir),
            "TMPDIR": str(workdir),
        }
        if env_overrides:
            overrides.update({str(k): str(v) for k, v in env_overrides.items()})
        env = policy.scrub_env(overrides=overrides)

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if os.name == "nt":
            creationflags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

        preexec_fn = None
        if os.name != "nt":
            def preexec_fn() -> None:  # noqa: F811 - deliberately conditional
                _set_posix_limits(policy)

        stdout_buf = bytearray()
        stderr_buf = bytearray()
        used = [0]
        truncated = [False]
        lock = threading.Lock()

        def reader(stream: Any, key: str) -> None:
            buf = stdout_buf if key == "stdout" else stderr_buf
            try:
                while True:
                    read = getattr(stream, "read1", stream.read)
                    chunk = read(_READ_SIZE)
                    if not chunk:
                        break
                    if isinstance(chunk, str):
                        chunk = chunk.encode("utf-8", errors="replace")
                    with lock:
                        room = policy.max_output_bytes - used[0]
                        take = max(0, min(len(chunk), room, policy.max_output_bytes - len(buf)))
                        if take:
                            buf.extend(chunk[:take])
                            used[0] += take
                        if take < len(chunk):
                            truncated[0] = True
            except (OSError, ValueError):
                pass
            finally:
                try:
                    stream.close()
                except OSError:
                    pass

        job: Any | None = None
        proc: subprocess.Popen | None = None
        threads: list[threading.Thread] = []
        timed_out = False
        rc: int | None = None
        assigned = False

        try:
            with _win_job(policy) as job:
                try:
                    proc = subprocess.Popen(
                        argv,
                        cwd=str(workdir),
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        stdin=subprocess.DEVNULL,
                        text=False,
                        creationflags=creationflags,
                        preexec_fn=preexec_fn,
                        close_fds=True,
                    )
                except OSError as exc:
                    raise SandboxViolation(f"Failed to launch subprocess: {exc}") from exc

                assigned = _assign_job(job, proc)
                for stream, key in ((proc.stdout, "stdout"), (proc.stderr, "stderr")):
                    if stream is not None:
                        thread = threading.Thread(
                            target=reader, args=(stream, key), daemon=True
                        )
                        thread.start()
                        threads.append(thread)

                try:
                    rc = proc.wait(timeout=policy.timeout_s)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    if not _terminate_job(job):
                        try:
                            proc.kill()
                        except OSError:
                            pass
                    if proc.poll() is None:
                        try:
                            proc.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            pass
                    rc = proc.returncode

                for thread in threads:
                    thread.join(timeout=2.0)
        finally:
            # Last-resort cleanup if the normal timeout path was interrupted.
            if proc is not None and proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            for stream in (proc.stdout, proc.stderr) if proc is not None else ():
                try:
                    if stream is not None:
                        stream.close()
                except OSError:
                    pass

        stdout = bytes(stdout_buf).decode("utf-8", errors="replace")
        stderr = bytes(stderr_buf).decode("utf-8", errors="replace")
        result: dict[str, Any] = {
            "ok": (not timed_out) and rc == 0,
            "exit_code": rc,
            "timed_out": timed_out,
            "stdout": stdout,
            "stderr": stderr,
            "truncated": truncated[0],
            "stdout_bytes": len(stdout_buf),
            "stderr_bytes": len(stderr_buf),
            "cmd": argv,
            "workdir": str(workdir),
            "sandbox": {
                "timeout_s": policy.timeout_s,
                "max_output_bytes": policy.max_output_bytes,
                "memory_mb_best_effort": policy.max_memory_mb,
                "network": (
                    "proxies blackholed (not a security boundary)"
                    if not policy.allow_network
                    else "proxies removed (no firewall; use container profile)"
                ),
                "platform": os.name,
                "job_object": bool(job and assigned),
                "job_object_created": bool(job),
                "cleaned": auto_workdir is None,
            },
        }
    finally:
        # ALWAYS remove runner-owned temp workdirs, even on violations/errors.
        if auto_workdir is not None:
            shutil.rmtree(auto_workdir, ignore_errors=True)

    # Compute the cleanup report *after* the finally block has run.
    if auto_workdir is not None:
        result["sandbox"]["cleaned"] = not auto_workdir.exists()
    return result


__all__ = ["run_sandboxed", "SandboxViolation", "ExecutionPolicy"]
