"""Escape tests for the best-effort subprocess sandbox (PHASE2_CONTRACT §5).

These tests exercise the real subprocess runner; nothing is mocked. On Windows
a Job Object is used when available, with a documented Popen.kill() fallback.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from app.services.sandbox import (
    BLACKHOLE_PROXY,
    ExecutionPolicy,
    SandboxViolation,
    run_sandboxed,
)
from app.services.tools_registry import ToolDisabledError, ToolError, ToolRegistry


@pytest.fixture
def store(tmp_path: Path) -> Path:
    root = tmp_path / "store"
    root.mkdir()
    return root


def _policy(store: Path, **kwargs) -> ExecutionPolicy:
    return ExecutionPolicy(storage_root=store, **kwargs)


@pytest.mark.mock
def test_traversal_blocked(store: Path, tmp_path: Path):
    """'..' is rejected both by the policy and before any process spawns."""
    (tmp_path / "outside.txt").write_text("secret")
    with pytest.raises(SandboxViolation, match="traversal"):
        _policy(store).check_path("../outside.txt")

    policy = _policy(store, input_paths=("../outside.txt",))
    with pytest.raises(SandboxViolation, match="traversal"):
        run_sandboxed([sys.executable, "-I", "-c", "print('must not run')"], policy)
    assert list(store.iterdir()) == []  # nothing created before the violation


@pytest.mark.mock
def test_absolute_path_escape_blocked(store: Path, tmp_path: Path):
    """Absolute paths outside the storage root are rejected."""
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    with pytest.raises(SandboxViolation, match="absolute-path escape"):
        _policy(store).check_path(outside)

    with pytest.raises(SandboxViolation, match="absolute-path escape"):
        run_sandboxed(
            [sys.executable, "-I", "-c", "print('must not run')", str(outside)],
            _policy(store),
        )


@pytest.mark.mock
def test_symlink_escape_blocked(store: Path, tmp_path: Path):
    """Symlinks pointing outside the root cannot be used to escape."""
    outside = tmp_path / "outside"
    outside.mkdir(exist_ok=True)
    (outside / "secret.txt").write_text("secret")
    link = store / "link"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        # Windows junctions need no elevation and are resolved by Path.resolve().
        junction = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(outside)],
            capture_output=True,
            text=True,
        )
        if junction.returncode != 0:  # pragma: no cover - locked-down host
            pytest.skip(f"symlink/junction unavailable on this host: {junction.stderr}")

    escaped = link / "secret.txt"
    with pytest.raises(SandboxViolation, match="escape"):
        _policy(store).check_path(escaped)
    with pytest.raises(SandboxViolation, match="escape"):
        run_sandboxed(
            [sys.executable, "-I", "-c", "print('must not run')"],
            _policy(store, input_paths=(escaped,)),
        )


@pytest.mark.mock
def test_env_secret_not_visible_to_child(store: Path, monkeypatch):
    """Secret-shaped variables are stripped before the child starts."""
    monkeypatch.setenv("SANDBOX_TEST_SECRET_KEY", "SHOULD-NOT-LEAK")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "ALSO-HIDDEN")
    code = (
        "import os,sys; sys.stdout.write("
        "os.environ.get('SANDBOX_TEST_SECRET_KEY','<missing>') + '|' + "
        "os.environ.get('AWS_SECRET_ACCESS_KEY','<missing>'))"
    )
    result = run_sandboxed([sys.executable, "-I", "-c", code], _policy(store))
    assert result["ok"], result
    assert result["stdout"] == "<missing>|<missing>"
    assert "SHOULD-NOT-LEAK" not in result["stdout"]
    assert "ALSO-HIDDEN" not in result["stdout"]


@pytest.mark.mock
def test_output_cap_enforced(store: Path):
    """Combined stdout+stderr is capped at max_output_bytes (1 MiB default)."""
    code = "import sys; sys.stdout.write('X'*200000); sys.stderr.write('Y'*200000)"
    result = run_sandboxed(
        [sys.executable, "-I", "-c", code],
        _policy(store, max_output_bytes=1024),
    )
    assert result["ok"], result
    assert result["truncated"] is True
    assert len(result["stdout"].encode("utf-8")) <= 1024
    assert len(result["stderr"].encode("utf-8")) <= 1024
    assert (result["stdout_bytes"] + result["stderr_bytes"]) <= 1024


@pytest.mark.mock
def test_timeout_enforced(store: Path):
    """A sleeping child is killed and reported as timed_out."""
    started = time.monotonic()
    result = run_sandboxed(
        [sys.executable, "-I", "-c", "import time; time.sleep(10)"],
        _policy(store, timeout_s=0.5),
    )
    elapsed = time.monotonic() - started
    assert result["timed_out"] is True
    assert result["ok"] is False
    assert elapsed < 8.0, f"timeout took too long: {elapsed:.2f}s"
    assert result["sandbox"]["cleaned"] is True
    assert list(store.iterdir()) == []


@pytest.mark.mock
def test_cleanup_verified(store: Path):
    """The runner-owned temp workdir is removed even when the child writes to it."""
    code = (
        "import os; p=os.path.join(os.getcwd(),'marker.txt'); "
        "open(p,'w').write('x'); print(p)"
    )
    result = run_sandboxed([sys.executable, "-I", "-c", code], _policy(store))
    assert result["ok"], result
    marker = Path(result["stdout"].strip())
    assert marker.name == "marker.txt"
    assert marker.parent.is_relative_to(store.resolve())
    assert not marker.exists()
    assert not marker.parent.exists()
    assert list(store.iterdir()) == []


@pytest.mark.mock
def test_disabled_flag_advertised(monkeypatch, tmp_path: Path):
    """Default: code_exec/test_exec are not advertised and raise when called."""
    monkeypatch.delenv("CODE_EXEC_ENABLED", raising=False)
    registry = ToolRegistry(workspace_root=tmp_path)
    advertised = {tool["name"] for tool in registry.list_tools()}
    for name in ("code_exec", "test_exec"):
        spec = registry.get_tool(name)
        assert spec.enabled is False
        assert "CODE_EXEC_ENABLED" in (spec.disabled_reason or "")
        assert name not in advertised
    with pytest.raises(ToolDisabledError):
        registry.call_tool_sync("code_exec", code="print(1)")
    with pytest.raises(ToolDisabledError):
        registry.call_tool_sync("test_exec")


@pytest.mark.mock
def test_enabled_flag_routes_through_sandbox(monkeypatch, tmp_path: Path):
    """Explicit opt-in advertises the tools and routes them through the sandbox."""
    monkeypatch.setenv("CODE_EXEC_ENABLED", "true")
    registry = ToolRegistry(workspace_root=tmp_path)
    advertised = {tool["name"] for tool in registry.list_tools()}
    assert {"code_exec", "test_exec"}.issubset(advertised)

    result = registry.call_tool_sync("code_exec", code="print('sandboxed-ok')", timeout_s=5)
    assert result["tool"] == "code_exec"
    assert result["ok"] is True
    assert "sandboxed-ok" in result["stdout"]
    assert result["sandbox"]["network"].startswith("proxies blackholed")
    assert result["sandbox"]["cleaned"] is True
    assert list(tmp_path.iterdir()) == []


@pytest.mark.mock
def test_arbitrary_binary_rejected(store: Path):
    """Only allowlisted executables may be launched, even inside the root."""
    rogue = store / "rogue.exe"
    rogue.write_bytes(b"not a real executable")
    with pytest.raises(SandboxViolation, match="allowlist|not found|not a file"):
        run_sandboxed([str(rogue)], _policy(store))
    assert rogue.exists()  # caller-owned files are never removed


@pytest.mark.mock
def test_env_denylist_and_proxy_blackhole(store: Path):
    """Unit-level check of the scrubber required by the contract."""
    policy = _policy(store)
    env = policy.scrub_env(
        {
            "PATH": os.environ.get("PATH", ""),
            "HOME": "/tmp/home",
            "MY_SECRET_TOKEN": "leak",
            "AWS_SECRET_ACCESS_KEY": "leak",
            "SUPER_SECRET": "leak",
            "HTTP_PROXY": "http://attacker.example:8080",
            "HTTPS_PROXY": "http://attacker.example:8080",
            "ALL_PROXY": "http://attacker.example:8080",
        },
        overrides={"TEMP": str(store)},
    )
    for name in (
        "MY_SECRET_TOKEN",
        "AWS_SECRET_ACCESS_KEY",
        "SUPER_SECRET",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
    ):
        assert name not in env or env[name] == BLACKHOLE_PROXY
    assert env["HTTP_PROXY"] == BLACKHOLE_PROXY
    assert env["HTTPS_PROXY"] == BLACKHOLE_PROXY
    assert env["TEMP"] == str(store)
    assert env["PYTHONDONTWRITEBYTECODE"] == "1"


@pytest.mark.mock
def test_test_exec_traversal_blocked(monkeypatch, tmp_path: Path):
    """test_exec keeps the existing workspace-relative traversal guard."""
    monkeypatch.setenv("CODE_EXEC_ENABLED", "true")
    registry = ToolRegistry(workspace_root=tmp_path)
    with pytest.raises(ToolError, match="traversal"):
        registry.call_tool_sync("test_exec", path="../outside")
