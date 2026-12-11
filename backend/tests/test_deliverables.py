"""Service-level tests for real deliverable generation (no stub outputs)."""

from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import zipfile

import pytest

from app.services import deliverables as d


XSS = '<script>alert("xss")</script> & Co'


def _spec() -> dict:
    return {
        "business_name": XSS,
        "tagline": "Widgets <better> & faster",
        "primary_color": "#0a7f3f",
        "contact_email": "owner@example.test",
        "sections": [
            {"id": "services", "title": "Services & Support", "body": "Line one\nLine two"},
            {"id": "about us", "title": "About, really", "body": "Safe text"},
        ],
    }


# ---------------------------------------------------------------------------
# Static site generation
# ---------------------------------------------------------------------------


def test_site_writes_real_files_with_escaped_html(tmp_path):
    spec = _spec()
    written = d.produce_static_site(spec, tmp_path)
    names = {p.relative_to(tmp_path).as_posix() for p in written}
    assert {
        "index.html",
        "styles.css",
        "app.js",
        "README.md",
        "assets/.gitkeep",
        "tests/test_site.py",
    } <= names
    assert all(p.is_file() and p.stat().st_size > 0 for p in written)

    index = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in index
    assert html.escape(XSS, quote=True) in index
    assert XSS not in index
    assert "<script>alert" not in index
    assert "&lt;better&gt;" in index
    assert "data:text/html" not in index
    for section in spec["sections"]:
        assert html.escape(section["title"], quote=True) in index
    assert html.escape("owner@example.test", quote=True) in index


def test_site_css_js_responsive_nav_toggle_and_form_validation(tmp_path):
    d.produce_static_site(_spec(), tmp_path)
    css = (tmp_path / "styles.css").read_text(encoding="utf-8")
    js = (tmp_path / "app.js").read_text(encoding="utf-8")
    assert "@media (max-width: 700px)" in css
    assert "--primary: #0a7f3f;" in css
    assert ".nav-list.is-open" in css
    assert "aria-expanded" in js
    assert "addEventListener" in js
    assert "input[name=\"email\"]" in js or "input[name='email']" in js
    assert "form-error" in js


def test_site_rejects_css_injection_via_primary_color(tmp_path):
    spec = _spec()
    spec["primary_color"] = "red; body{display:none}"
    d.produce_static_site(spec, tmp_path)
    css = (tmp_path / "styles.css").read_text(encoding="utf-8")
    assert "body{display:none}" not in css
    assert "--primary: #2563eb;" in css


def test_generated_test_source_compiles_and_asserts_key_elements(tmp_path):
    d.produce_static_site(_spec(), tmp_path)
    source = (tmp_path / "tests" / "test_site.py").read_text(encoding="utf-8")
    compile(source, "test_site.py", "exec")
    assert "viewport" in source
    assert "semantic" in source or "<header" in source
    assert "nav-toggle" in source
    assert "is_file()" in source


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------


def test_produce_documents_writes_report_dataset_and_table():
    files = d.produce_documents("business", _spec())
    assert set(files) == {"business_report.md", "business_dataset.csv", "business_table.md"}
    report = files["business_report.md"]
    assert "# " + XSS + " — Business" in report
    assert "## Findings" in report and "## References" in report
    assert "Citation placeholder [1]" in report
    assert "[1]: Citation placeholder" in report
    assert "Services & Support" in report
    rows = list(csv.reader(io.StringIO(files["business_dataset.csv"])))
    assert rows[0] == ["section_id", "title", "body"]
    assert rows[1][1] == XSS
    assert any(row[0] == "services" for row in rows)
    table = files["business_table.md"]
    assert "| section_id | title | body |" in table
    assert "About\\, really" not in table  # commas do not need escaping in tables
    assert "About, really" in table


def test_csv_dataset_quotes_commas_quotes_and_newlines():
    files = d.produce_documents(
        "research",
        {
            "business_name": 'A "quoted" name',
            "sections": [{"title": "A, B", "body": "first\nsecond"}],
        },
    )
    rows = list(csv.reader(io.StringIO(files["research_dataset.csv"])))
    assert rows[1] == ["meta", 'A "quoted" name', ""]
    assert rows[2] == ["a-b", "A, B", "first\nsecond"]
    assert "A, B" in files["research_table.md"]


# ---------------------------------------------------------------------------
# Zip package
# ---------------------------------------------------------------------------


def test_code_package_roundtrip_and_manifest_hashes():
    files = {"index.html": "<h1>Hi</h1>", "assets/app.js": "console.log(1);"}
    package = d.produce_code_package(files)
    assert package[:2] == b"PK"
    with zipfile.ZipFile(io.BytesIO(package)) as archive:
        names = archive.namelist()
        assert names == ["assets/app.js", "index.html", "manifest.json"]
        assert archive.read("index.html").decode() == files["index.html"]
        assert archive.read("assets/app.js").decode() == files["assets/app.js"]
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["file_count"] == 2
    assert manifest["total_bytes"] == sum(len(v.encode()) for v in files.values())
    for name, content in files.items():
        assert manifest["files"][name]["sha256"] == hashlib.sha256(content.encode()).hexdigest()
        assert manifest["files"][name]["bytes"] == len(content.encode())


def test_code_package_is_deterministic(tmp_path):
    files = {"b.txt": "b", "a.txt": "a"}
    first = d.produce_code_package(files)
    second = d.produce_code_package(dict(reversed(list(files.items()))))
    with zipfile.ZipFile(io.BytesIO(first)) as archive:
        manifest1 = json.loads(archive.read("manifest.json"))
        manifest1.pop("generated_at")
    with zipfile.ZipFile(io.BytesIO(second)) as archive:
        manifest2 = json.loads(archive.read("manifest.json"))
        manifest2.pop("generated_at")
    assert manifest1 == manifest2
    with zipfile.ZipFile(io.BytesIO(first)) as archive:
        first_names = archive.namelist()
        first_body = {name: archive.read(name) for name in first_names if name != "manifest.json"}
    with zipfile.ZipFile(io.BytesIO(second)) as archive:
        assert archive.namelist() == first_names
        assert all(archive.read(name) == data for name, data in first_body.items())


@pytest.mark.parametrize("bad", ["../evil.py", "a/../../evil.py", "/etc/passwd", "C:\\secret"])
def test_code_package_rejects_traversal_and_absolute_paths(bad):
    with pytest.raises(d.DeliverableError):
        d.produce_code_package({bad: "x"})


def test_code_package_rejects_oversized_total():
    huge = "x" * (d.MAX_PACKAGE_BYTES + 1)
    with pytest.raises(d.DeliverableError, match="exceeds"):
        d.produce_code_package({"huge.bin": huge})


def test_code_package_rejects_too_many_files():
    files = {f"f{i}.txt": "x" for i in range(d.MAX_PACKAGE_FILES + 1)}
    with pytest.raises(d.DeliverableError, match="Too many files"):
        d.produce_code_package(files)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def _check(report: dict, name: str) -> dict:
    return next(c for c in report["checks"] if c["name"] == name)


def test_validate_static_site_static_checks_pass(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "code_exec_flag_enabled", lambda: False)
    d.produce_static_site(_spec(), tmp_path)
    report = d.validate_static_site(tmp_path)
    for name in (
        "index_html_exists",
        "title_present",
        "viewport_meta_present",
        "sections_present",
        "semantic_tags_present",
        "companion_files_present",
    ):
        assert _check(report, name)["passed"] is True, name
    assert report["code_execution_enabled"] is False


def test_validate_static_site_detects_missing_title(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "code_exec_flag_enabled", lambda: False)
    d.produce_static_site(_spec(), tmp_path)
    index = tmp_path / "index.html"
    index.write_text(index.read_text(encoding="utf-8").replace("<title>", "<titles>"), encoding="utf-8")
    report = d.validate_static_site(tmp_path)
    check = _check(report, "title_present")
    assert check["passed"] is False
    assert "title" in check["evidence"]
    assert report["passed"] is False


def test_validate_static_site_detects_missing_companion_files(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "code_exec_flag_enabled", lambda: False)
    d.produce_static_site(_spec(), tmp_path)
    (tmp_path / "app.js").unlink()
    report = d.validate_static_site(tmp_path)
    check = _check(report, "companion_files_present")
    assert check["passed"] is False
    assert "app.js" in check["evidence"]


def test_validate_static_site_honest_when_execution_disabled(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "code_exec_flag_enabled", lambda: False)
    d.produce_static_site(_spec(), tmp_path)
    report = d.validate_static_site(tmp_path)
    check = _check(report, "sandbox_pytest")
    assert check["passed"] is None
    assert check["reason"] == "code execution disabled"
    assert report["passed"] is None
    assert report["reason"] == "code execution disabled"


def test_validate_static_site_captures_sandbox_output_when_enabled(tmp_path, monkeypatch):
    calls = []

    def fake_run(cmd, policy, **_):
        calls.append((list(cmd), policy))
        return {
            "ok": True,
            "exit_code": 0,
            "timed_out": False,
            "stdout": "header\n6 passed in 0.1s\n",
            "stderr": "warning tail\n",
        }

    monkeypatch.setattr(d, "code_exec_flag_enabled", lambda: True)
    monkeypatch.setattr(d, "run_sandboxed", fake_run)
    d.produce_static_site(_spec(), tmp_path)
    report = d.validate_static_site(tmp_path)
    check = _check(report, "sandbox_pytest")
    assert check["passed"] is True
    assert check["stdout_tail"].endswith("6 passed in 0.1s\n")
    assert check["stderr_tail"] == "warning tail\n"
    assert "6 passed" in check["evidence"]
    assert len(calls) == 1
    assert "pytest" in calls[0][0]
    assert calls[0][1].timeout_s == 60
    assert calls[0][1].allow_network is False
    assert report["passed"] is True
