"""Execution policy for the best-effort subprocess sandbox (PHASE2_CONTRACT §5).

This module owns the *declarative* side of the sandbox:

* a storage root that confines every path the runner touches,
* an allowlist of binaries that may be executed,
* an environment scrubber that removes secret-shaped variables and blackholes
  proxy variables when networking is not allowed,
* size / time / memory limits.

Everything here is **best-effort**. See :mod:`app.services.sandbox.runner` for
the OS-level mechanisms and their documented limitations.

Linux parity is intentionally *not* implemented in-process: the production
worker profile runs the same policy inside a container with ``--network none``,
``--read-only``, a tmpfs workdir, ``--memory``/``--pids-limit``, a non-root uid
and a seccomp profile. The Python-side checks below are defence in depth for the
Windows path and for local development only.
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path, PurePath
from typing import Any, Mapping, Sequence

# Names that must never reach a child process. Kept deliberately broad:
# *KEY*/*TOKEN*/*SECRET* are explicitly required by PHASE2_CONTRACT.md §5.
DEFAULT_ENV_DENYLIST: tuple[str, ...] = (
    "*KEY*",
    "*TOKEN*",
    "*SECRET*",
    "*PASSWORD*",
    "*PASSWD*",
    "*CREDENTIAL*",
    "*PRIVATE*",
)

# Only these inherited variables are passed through. Everything else (including
# anything matching the denylist) is dropped. TEMP/TMP/TMPDIR are overridden by
# the runner to point at the per-job workdir.
SAFE_PASSTHROUGH_ENV: tuple[str, ...] = (
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "COMMONPROGRAMFILES",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "OS",
    "TEMP",
    "TMP",
    "TMPDIR",
    "HOME",
    "USERPROFILE",
    "USER",
    "USERNAME",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
)

PROXY_ENV_NAMES: tuple[str, ...] = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "FTP_PROXY",
    "NO_PROXY",
)

# A dead local port: requests fail fast instead of silently reaching the net.
BLACKHOLE_PROXY = "http://127.0.0.1:9"


class SandboxViolation(Exception):
    """Raised when a command, path or environment escapes the policy."""


def _is_proxy_var(name: str) -> bool:
    upper = name.upper()
    return upper in PROXY_ENV_NAMES or upper.endswith("_PROXY")


def _is_denied(name: str, patterns: Sequence[str]) -> bool:
    upper = name.upper()
    return any(fnmatch(upper, str(pattern).upper()) for pattern in patterns)


def _default_allowed_binaries() -> tuple[str, ...]:
    """Conservative default: the running interpreter and pytest entry points."""
    exe = str(sys.executable)
    names = {exe, Path(exe).name, "python", "python3", "pytest"}
    return tuple(sorted(name for name in names if name))


@dataclass
class ExecutionPolicy:
    """Confinement settings for one sandboxed command.

    Args:
        storage_root: Root every path (including the per-job workdir) must stay
            under. Created if missing.
        workdir: Optional explicit cwd. When ``None`` the runner creates a fresh
            temp directory under ``storage_root`` and always removes it. When
            provided it must still resolve under ``storage_root``; because it is
            caller-owned it is not deleted.
        timeout_s: Wall-clock limit for the child process tree.
        max_output_bytes: Combined stdout+stderr capture budget (1 MiB default).
        max_memory_mb: Best-effort memory cap (Job Object on Windows, rlimit on
            POSIX, container limit in production).
        allow_network: Defaults to ``False``. When true, proxy variables are
            simply removed instead of being blackholed; there is still no
            firewall, so production must use the container profile.
        allowed_binaries: Executable allowlist (resolved through realpath).
        env_denylist: fnmatch patterns for variables stripped from the child.
        env_passthrough: Inherited variable names permitted before scrubbing.
        extra_env: Explicit additions (also scrubbed, never trusted verbatim).
        input_paths: Paths the caller explicitly hands to the child. Each is
            resolved and confinement-checked before launch.
    """

    storage_root: str | Path
    workdir: str | Path | None = None
    timeout_s: float = 15.0
    max_output_bytes: int = 1_048_576
    max_memory_mb: int = 256
    allow_network: bool = False
    allowed_binaries: tuple[str, ...] = field(default_factory=_default_allowed_binaries)
    env_denylist: tuple[str, ...] = DEFAULT_ENV_DENYLIST
    env_passthrough: tuple[str, ...] = SAFE_PASSTHROUGH_ENV
    extra_env: dict[str, str] = field(default_factory=dict)
    input_paths: tuple[str | Path, ...] = ()

    def __post_init__(self) -> None:
        self.storage_root = Path(self.storage_root)
        self.workdir = Path(self.workdir) if self.workdir is not None else None
        self.timeout_s = max(0.05, float(self.timeout_s))
        self.max_output_bytes = max(1, int(self.max_output_bytes))
        self.max_memory_mb = max(16, int(self.max_memory_mb))
        self.allowed_binaries = tuple(str(item) for item in self.allowed_binaries)
        self.env_denylist = tuple(str(item) for item in self.env_denylist)
        self.env_passthrough = tuple(str(item) for item in self.env_passthrough)
        self.extra_env = {str(k): str(v) for k, v in dict(self.extra_env).items()}
        self.input_paths = tuple(self.input_paths)

    # ------------------------------------------------------------------
    # Roots and paths
    # ------------------------------------------------------------------
    @property
    def root(self) -> Path:
        """Canonical storage root (created on demand)."""
        self.storage_root.mkdir(parents=True, exist_ok=True)
        return Path(self.storage_root).resolve()

    def check_path(
        self,
        value: str | Path,
        *,
        root: str | Path | None = None,
        must_exist: bool = False,
    ) -> Path:
        """Resolve (following symlinks) and enforce containment under ``root``.

        Rejects NUL bytes, ``..`` traversal, absolute paths outside the root and
        symlinks that point outside it. Absolute paths *inside* the root are
        accepted (needed for e.g. passing a pytest target to a child running
        from a different cwd).
        """
        base = Path(root).resolve() if root is not None else self.root
        raw = str(value)
        if not raw or "\x00" in raw:
            raise SandboxViolation("Invalid path (empty or NUL byte)")
        parsed = PurePath(raw)
        if ".." in parsed.parts:
            raise SandboxViolation(f"Path traversal ('..') is blocked: {raw!r}")
        is_absolute = bool(parsed.is_absolute() or parsed.drive or parsed.root)
        candidate = Path(raw) if is_absolute else base / raw
        try:
            resolved = candidate.resolve(strict=False)
        except (OSError, RuntimeError) as exc:
            raise SandboxViolation(f"Could not resolve path {raw!r}: {exc}") from exc
        if not resolved.is_relative_to(base):
            kind = "absolute-path escape" if is_absolute else "symlink/path escape"
            raise SandboxViolation(f"{kind}: {raw!r} resolves outside {base}")
        if must_exist and not resolved.exists():
            raise SandboxViolation(f"Path does not exist: {raw!r}")
        return resolved

    def resolve_workdir(self) -> Path:
        """Return the validated explicit workdir, or ``None`` if auto-created."""
        if self.workdir is None:
            return None  # type: ignore[return-value]
        return self.check_path(self.workdir, must_exist=True)

    def check_input_paths(self) -> tuple[Path, ...]:
        return tuple(self.check_path(path) for path in self.input_paths)

    # ------------------------------------------------------------------
    # Executable allowlist
    # ------------------------------------------------------------------
    def _allowed_realpaths(self) -> list[Path]:
        paths: list[Path] = []
        for name in self.allowed_binaries:
            raw = str(name)
            if not raw:
                continue
            located = raw if os.path.isabs(raw) or PurePath(raw).drive else shutil.which(raw)
            if located:
                try:
                    paths.append(Path(located).resolve(strict=False))
                except (OSError, RuntimeError):
                    paths.append(Path(located))
            else:
                paths.append(Path(raw))
        return paths

    def resolve_binary(self, binary: str | Path) -> Path:
        """Resolve ``argv[0]`` and require it to be on the allowlist."""
        raw = str(binary)
        if not raw:
            raise SandboxViolation("Empty executable")
        if os.path.isabs(raw) or PurePath(raw).drive:
            located: str | None = raw
        else:
            located = shutil.which(raw)
        if not located:
            raise SandboxViolation(f"Executable not found: {raw!r}")
        try:
            real = Path(located).resolve(strict=False)
        except (OSError, RuntimeError) as exc:
            raise SandboxViolation(f"Could not resolve executable {raw!r}: {exc}") from exc
        if not real.is_file():
            raise SandboxViolation(f"Executable is not a file: {raw!r}")
        for allowed in self._allowed_realpaths():
            if real == allowed:
                return real
            # Match by basename too (e.g. "python" vs "python.exe").
            if os.name == "nt":
                if real.name.lower() == allowed.name.lower():
                    return real
            elif real.name == allowed.name:
                return real
        raise SandboxViolation(f"Executable is not allowlisted: {raw!r} -> {real}")

    # ------------------------------------------------------------------
    # Environment scrubbing
    # ------------------------------------------------------------------
    def scrub_env(
        self,
        base: Mapping[str, str] | None = None,
        *,
        overrides: Mapping[str, str] | None = None,
    ) -> dict[str, str]:
        """Build a child environment with secrets and proxies removed.

        The denylist is applied *after* the narrow passthrough allowlist, so a
        variable can only survive if it is both explicitly safe and not
        secret-shaped. Proxy variables are never passed through; they are either
        blackholed (``allow_network=False``) or omitted.
        """
        source = dict(os.environ if base is None else base)
        safe = set(self.env_passthrough)
        env: dict[str, str] = {}
        for key, value in source.items():
            name = str(key)
            upper = name.upper()
            if upper in safe and not _is_denied(name, self.env_denylist) and not _is_proxy_var(name):
                env[name] = str(value)

        for key, value in self.extra_env.items():
            if _is_denied(key, self.env_denylist) or _is_proxy_var(key):
                continue
            env[key] = str(value)

        # Python-specific hardening: no bytecode writes, UTF-8 text streams.
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONDONTWRITEBYTECODE"] = "1"

        for name in PROXY_ENV_NAMES:
            env.pop(name, None)
            env.pop(name.lower(), None)
        if not self.allow_network:
            for name in PROXY_ENV_NAMES:
                if name == "NO_PROXY":
                    env[name] = ""
                    env[name.lower()] = ""
                else:
                    env[name] = BLACKHOLE_PROXY
                    env[name.lower()] = BLACKHOLE_PROXY

        if overrides:
            for key, value in overrides.items():
                name = str(key)
                if _is_denied(name, self.env_denylist) or _is_proxy_var(name):
                    continue
                env[name] = str(value)
        return env


__all__ = [
    "ExecutionPolicy",
    "SandboxViolation",
    "DEFAULT_ENV_DENYLIST",
    "SAFE_PASSTHROUGH_ENV",
    "PROXY_ENV_NAMES",
    "BLACKHOLE_PROXY",
]
