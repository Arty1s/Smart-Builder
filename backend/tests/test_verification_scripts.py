"""Tests for live_provider_verification and infra_verification scripts."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _run_script(module_name: str, argv: list[str], monkeypatch, env=None):
    mod = __import__(f"scripts.{module_name}", fromlist=["*"])
    if env:
        for k, v in env.items():
            if v is None:
                monkeypatch.delenv(k, raising=False)
            else:
                monkeypatch.setenv(k, v)
    monkeypatch.setattr(sys, "argv", [f"{module_name}.py"] + argv)
    return mod


# ---------------------------------------------------------------------------
# live_provider_verification
# ---------------------------------------------------------------------------


def test_live_dry_run_exits_0_without_key(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    monkeypatch.delenv("OPENCODE_KEY", raising=False)
    mod = _run_script("live_provider_verification", ["--dry-run", "--output", str(tmp_path / "report.json")], monkeypatch)
    with pytest.raises(SystemExit) as ei:
        mod.main()
    assert ei.value.code == 0
    out = capsys.readouterr().out
    assert "PLAN" in out
    assert "CONFIG PRESENCE" in out
    assert "OPENCODE_API_KEY" in out
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["mode"] == "dry-run"
    assert isinstance(report["steps"], list)
    assert len(report["steps"]) == 18


def test_live_missing_key_exits_2(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    monkeypatch.delenv("OPENCODE_KEY", raising=False)
    mod = _run_script("live_provider_verification", ["--output", str(tmp_path / "r.json")], monkeypatch)
    import io
    from contextlib import redirect_stderr

    buf = io.StringIO()
    with redirect_stderr(buf):
        with pytest.raises(SystemExit) as ei:
            mod.main()
    assert ei.value.code == 2
    assert "opencode auth login" in buf.getvalue()


def test_live_over_budget_refusal(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    monkeypatch.delenv("OPENCODE_KEY", raising=False)
    mod = _run_script("live_provider_verification", ["--max-budget-usd", "11", "--output", str(tmp_path / "r.json")], monkeypatch)
    import io
    from contextlib import redirect_stderr

    buf = io.StringIO()
    with redirect_stderr(buf):
        with pytest.raises(SystemExit) as ei:
            mod.main()
    assert ei.value.code == 2
    assert "exceeds 10.00" in buf.getvalue()


def test_live_key_never_in_dry_run_output_or_report(monkeypatch, tmp_path, capsys):
    secret = "super-secret-key-12345"
    monkeypatch.setenv("OPENCODE_API_KEY", secret)
    mod = _run_script("live_provider_verification", ["--dry-run", "--output", str(tmp_path / "report.json")], monkeypatch)
    with pytest.raises(SystemExit) as ei:
        mod.main()
    assert ei.value.code == 0
    captured = capsys.readouterr()
    assert secret not in captured.out
    assert secret not in captured.err
    report_text = (tmp_path / "report.json").read_text()
    assert secret not in report_text
    # config presence says present, not the value
    assert "present" in captured.out


def test_live_report_shape(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    monkeypatch.delenv("OPENCODE_KEY", raising=False)
    mod = _run_script("live_provider_verification", ["--dry-run", "--output", str(tmp_path / "report.json")], monkeypatch)
    with pytest.raises(SystemExit):
        mod.main()
    report = json.loads((tmp_path / "report.json").read_text())
    assert "steps" in report
    assert "results" in report
    assert "summary" in report
    for s in report["steps"]:
        assert set(["step", "name", "status"]).issubset(s.keys())
        assert s["status"] in {"PASS", "FAIL", "SKIP", "BLOCKED"}


# ---------------------------------------------------------------------------
# infra_verification
# ---------------------------------------------------------------------------


def _patch_subprocess(monkeypatch):
    def fake_run(cmd, *a, **kw):
        # docker unavailable by default
        return None

    monkeypatch.setattr("subprocess.run", fake_run)


def test_infra_no_envs_reports_blocked_not_crash(monkeypatch, tmp_path):
    _patch_subprocess(monkeypatch)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("S3_BUCKET", raising=False)
    monkeypatch.delenv("S3_ACCESS_KEY", raising=False)
    mod = _run_script("infra_verification", ["--output", str(tmp_path / "infra.json")], monkeypatch)
    with pytest.raises(SystemExit) as ei:
        mod.main()
    # no FAIL expected, blocked allowed -> exit 0
    assert ei.value.code == 0
    report = json.loads((tmp_path / "infra.json").read_text())
    statuses = [s["status"] for s in report["steps"]]
    assert "BLOCKED" in statuses
    assert "FAIL" not in statuses


def test_infra_sqlite_reported_dev_not_fail(monkeypatch, tmp_path):
    _patch_subprocess(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./test.db")
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("S3_BUCKET", raising=False)
    monkeypatch.delenv("S3_ACCESS_KEY", raising=False)
    mod = _run_script("infra_verification", ["--output", str(tmp_path / "infra.json")], monkeypatch)
    with pytest.raises(SystemExit) as ei:
        mod.main()
    report = json.loads((tmp_path / "infra.json").read_text())
    pg = [s for s in report["steps"] if s["name"] == "postgres"][0]
    assert pg["status"] != "FAIL"
    assert "sqlite" in pg["detail"].lower() or "SQLITE" in pg["detail"].upper() or pg["status"] in {"SKIP", "DEV"}


def test_infra_strict_exits_1_on_blocked(monkeypatch, tmp_path):
    _patch_subprocess(monkeypatch)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("S3_BUCKET", raising=False)
    monkeypatch.delenv("S3_ACCESS_KEY", raising=False)
    mod = _run_script("infra_verification", ["--strict", "--output", str(tmp_path / "infra.json")], monkeypatch)
    with pytest.raises(SystemExit) as ei:
        mod.main()
    assert ei.value.code == 1


def test_infra_report_shape(monkeypatch, tmp_path):
    _patch_subprocess(monkeypatch)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("S3_BUCKET", raising=False)
    monkeypatch.delenv("S3_ACCESS_KEY", raising=False)
    mod = _run_script("infra_verification", ["--output", str(tmp_path / "infra.json")], monkeypatch)
    with pytest.raises(SystemExit):
        mod.main()
    report = json.loads((tmp_path / "infra.json").read_text())
    assert "steps" in report
    assert "summary" in report
    names = [s["name"] for s in report["steps"]]
    assert "postgres" in names
    assert "redis" in names
    assert "s3" in names
    assert "backup_script_existence" in names


def test_infra_backup_script_exists_passes(monkeypatch, tmp_path):
    _patch_subprocess(monkeypatch)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("S3_BUCKET", raising=False)
    monkeypatch.delenv("S3_ACCESS_KEY", raising=False)
    mod = _run_script("infra_verification", ["--output", str(tmp_path / "infra.json")], monkeypatch)
    with pytest.raises(SystemExit):
        mod.main()
    report = json.loads((tmp_path / "infra.json").read_text())
    bs = [s for s in report["steps"] if s["name"] == "backup_script_existence"][0]
    assert bs["status"] == "PASS"
