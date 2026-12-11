"""Substantive verification: real HTTP reachability, citations and gates.

Every network operation in this file targets an in-process HTTP server (or a
closed loopback port) with the SSRF allowlist explicitly widened by the test.
No external host is ever contacted.
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.services import verification_sources as vs
from app.services.validation import (
    QualityValidator,
    VerificationStatus,
    classify_result,
)


class _Handler(BaseHTTPRequestHandler):
    """Tiny local source: /ok/* -> 200, /large -> 200 KiB, else 404."""

    protocol_version = "HTTP/1.1"

    def _status(self) -> int:
        return 200 if self.path.startswith(("/ok", "/large")) else 404

    def _length(self) -> int:
        return vs.MAX_FETCH_BYTES + 4096 if self.path.startswith("/large") else 7

    def do_HEAD(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self.send_response(self._status())
        self.send_header("Content-Length", str(self._length()))
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self.send_response(self._status())
        if self.path.startswith("/large"):
            body = b"x" * (vs.MAX_FETCH_BYTES + 4096)
        else:
            body = b"OKBODY!"
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: object) -> None:
        pass  # keep pytest output quiet


@pytest.fixture
def local_server(monkeypatch):
    """Serve canned responses on loopback with the SSRF guard relaxed."""
    vs.clear_cache()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(vs, "_ip_blocked", lambda _ip: False)
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        vs.clear_cache()


def _row(result, check):
    return next(row for row in result.evidence if row.check == check)


# --------------------------------------------------------------------------- #
# check_url: reachability, failure modes, SSRF, budget
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_check_url_reachable_local_server(local_server):
    result = vs.check_url(f"{local_server}/ok/paper", timeout=2)
    assert result["ok"] is True
    assert result["status"] == 200
    assert result["final_url"].startswith(local_server)
    assert result["checked_at"]
    assert result["cached"] is False


@pytest.mark.mock
def test_check_url_unreachable_path_is_not_ok(local_server):
    result = vs.check_url(f"{local_server}/missing", timeout=2)
    assert result["ok"] is False
    assert result["status"] == 404
    assert set(("url", "ok", "status", "final_url", "checked_at")) <= set(result)


@pytest.mark.mock
def test_check_url_connection_refused_never_raises(monkeypatch):
    vs.clear_cache()
    monkeypatch.setattr(vs, "_ip_blocked", lambda _ip: False)
    result = vs.check_url("http://127.0.0.1:1/closed", timeout=0.5)
    assert result["ok"] is False
    assert result["error"]


@pytest.mark.mock
def test_check_url_blocks_loopback_by_default():
    vs.clear_cache()
    result = vs.check_url("http://127.0.0.1:9/probe", timeout=0.5)
    assert result["ok"] is False
    assert "blocked" in (result["error"] or "").lower()


@pytest.mark.mock
@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://10.0.0.5/paper",
        "http://192.168.1.10/",
        "http://169.254.169.254/latest/meta-data",
        "http://localhost/",
        "http://service.local/",
        "file:///etc/passwd",
    ],
)
def test_validate_url_rejects_private_and_non_http_targets(url):
    with pytest.raises(ValueError):
        vs.validate_url(url)


@pytest.mark.mock
def test_check_url_never_throws_on_guard_failure(monkeypatch):
    vs.clear_cache()

    def boom(_url):
        raise RuntimeError("guard exploded")

    monkeypatch.setattr(vs, "validate_url", boom)
    result = vs.check_url("http://example.org/paper", timeout=1)
    assert result["ok"] is False
    assert "RuntimeError" in result["error"]


@pytest.mark.mock
def test_check_url_bounds_body_read_to_64kb(local_server):
    result = vs.check_url(f"{local_server}/large", timeout=3)
    assert result["ok"] is True
    assert result["bytes_read"] <= vs.MAX_FETCH_BYTES


@pytest.mark.mock
def test_cache_prevents_duplicate_fetch(local_server, monkeypatch):
    calls: list[str] = []
    real_fetch = vs._fetch

    def counting(method, url, *args, **kwargs):
        calls.append(f"{method}:{url}")
        return real_fetch(method, url, *args, **kwargs)

    monkeypatch.setattr(vs, "_fetch", counting)
    url = f"{local_server}/ok/cached"
    first = vs.check_url(url, timeout=2)
    second = vs.check_url(url, timeout=2)
    assert first["ok"] is True and first["cached"] is False
    assert second["ok"] is True and second["cached"] is True
    assert len(calls) == 1


# --------------------------------------------------------------------------- #
# Citation extraction / verification / fabrication heuristics
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_extract_citations_handles_links_urls_and_footnotes():
    text = (
        "Read [study](https://paper.example/a) and https://raw.example/b "
        "plus [7]. Repeat https://raw.example/b for emphasis."
    )
    citations = vs.extract_citations(text)
    urls = [item["url"] for item in citations if item["url"]]
    assert "https://paper.example/a" in urls
    assert urls.count("https://raw.example/b") == 1
    assert any(item["ref"] == "7" and item["url"] is None for item in citations)
    assert all({"raw", "url", "ref"} <= set(item) for item in citations)


@pytest.mark.mock
def test_verify_citations_enforces_url_budget():
    seen: list[str] = []

    def checker(url):
        seen.append(url)
        return {"ok": True, "status": 200, "final_url": url, "checked_at": "x"}

    text = " ".join(f"https://source{i}.example/paper" for i in range(10))
    verdicts = vs.verify_citations(text, max_urls=3, checker=checker)
    assert len(verdicts) == 10
    assert len(seen) == 3
    assert sum(1 for v in verdicts if "budget" in (v.get("error") or "")) == 7


@pytest.mark.mock
def test_verify_citations_never_counts_footnotes_as_reachable():
    verdicts = vs.verify_citations("Claim [1] is disputed [12].", checker=lambda _u: None)
    assert len(verdicts) == 2
    assert all(v["reachable"] is False for v in verdicts)
    assert all("reference-list" in (v["error"] or "") for v in verdicts)


@pytest.mark.mock
def test_detect_fabricated_flags_unresolved_doi():
    citations = [{"raw": "doi:10.1234/fake", "url": "https://doi.org/10.1234/fake", "ref": None}]
    results = [{
        "url": "https://doi.org/10.1234/fake",
        "final_url": "https://doi.org/10.1234/fake",
        "reachable": False,
        "ok": False,
    }]
    problems = vs.detect_fabricated(citations, results, text="Study 10.1234/fake claims X.")
    assert any("10.1234/fake" in item for item in problems)


@pytest.mark.mock
def test_detect_fabricated_skips_doi_lookup_without_doi_org_result():
    # No doi.org URL was checked, so the heuristic must not trigger (or fetch).
    problems = vs.detect_fabricated([], [], text="An uncited 10.1234/fake appears here.")
    assert problems == []


@pytest.mark.mock
def test_detect_fabricated_flags_et_al_without_reference_entry():
    text = "Smith et al. (2020) found a strong effect. Other work agrees."
    problems = vs.detect_fabricated([], [], text=text)
    assert any("Smith" in item and "2020" in item for item in problems)


# --------------------------------------------------------------------------- #
# Research verdicts: offline vs online, unreachable, missing refs
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_research_offline_mode_is_unverified_not_pass():
    result = classify_result(
        "Evidence [1] and [2] supports this.",
        "deliverable: research\nrequire_citations: true",
        metadata={"verification_mode": "offline"},
    )
    assert result.status is VerificationStatus.UNVERIFIED
    assert any("network verification disabled" in reason for reason in result.reasons)
    assert _row(result, "research_network_unverified").passed is True


@pytest.mark.mock
def test_research_legacy_mode_labels_reachability_as_unchecked():
    result = classify_result(
        "A cited claim at https://a.example/paper.",
        "deliverable: research\nrequire_citations: true",
    )
    row = _row(result, "research_sources_verified")
    assert row.source == "self"
    assert row.passed is True
    assert "reachability not checked" in " ".join(row.reasons)


@pytest.mark.mock
def test_research_online_mode_passes_with_reachable_local_sources(local_server):
    text = f"Data at {local_server}/ok/a and {local_server}/ok/b."
    result = classify_result(
        text,
        "deliverable: research\nrequire_citations: true",
        source_checker=vs.check_url,
    )
    assert result.status is VerificationStatus.VERIFIED
    row = _row(result, "research_sources_verified")
    assert row.passed is True and "2/2" in " ".join(row.reasons)
    assert result.objective_signals >= 1


@pytest.mark.mock
def test_research_online_mode_fails_when_url_unreachable(local_server):
    result = classify_result(
        f"Data at {local_server}/missing-page.",
        "deliverable: research\nrequire_citations: true",
        source_checker=vs.check_url,
    )
    assert result.status is VerificationStatus.FAILED
    row = _row(result, "research_sources_verified")
    assert row.passed is False and "0/1" in " ".join(row.reasons)


@pytest.mark.mock
def test_research_online_mode_fails_for_missing_reference_entry(local_server):
    result = classify_result(
        f"Claim [2] is documented at {local_server}/ok/z.",
        "deliverable: research\nrequire_citations: true",
        source_checker=vs.check_url,
    )
    assert result.status is VerificationStatus.FAILED
    row = _row(result, "research_references")
    assert row.passed is False and "[2]" in " ".join(row.reasons)


@pytest.mark.mock
def test_validator_reports_offline_mode_without_passing():
    result = QualityValidator.validate(
        "Evidence [1] and [2].",
        "deliverable: research\nrequire_citations: true",
        metadata={"verification_mode": "offline"},
    )
    assert result["status"] == "UNVERIFIED"
    assert result["passed"] is False
    assert result["details"]["source_verification_mode"] == "offline"


# --------------------------------------------------------------------------- #
# Software / numeric / writing substantive checks
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_software_declared_files_missing_fails(tmp_path):
    result = classify_result(
        "Build complete.",
        "deliverable: software",
        metadata={"files": ["does_not_exist.txt"]},
        workspace_root=tmp_path,
    )
    assert result.status is VerificationStatus.FAILED
    row = _row(result, "software_declared_files")
    assert row.passed is False and "does_not_exist.txt" in " ".join(row.reasons)


@pytest.mark.mock
def test_software_declared_files_existing_and_nonempty_passes(tmp_path):
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    (tmp_path / "empty.js").write_text("", encoding="utf-8")
    result = classify_result(
        "Site built.",
        "deliverable: software",
        metadata={"files": ["index.html", "empty.js"]},
        workspace_root=tmp_path,
    )
    row = _row(result, "software_declared_files")
    assert row.passed is False and "empty.js" in " ".join(row.reasons)


@pytest.mark.mock
def test_software_sandbox_execution_absent_when_disabled(tmp_path):
    checks = classify_result(
        "print('hi')", "deliverable: software", workspace_root=tmp_path
    ).evidence
    assert not any(row.check in ("software_compileall", "software_tests_executed") for row in checks)


@pytest.mark.mock
def test_numeric_percentage_change_mismatch_fails():
    result = classify_result(
        "Revenue went from 100 to 150, a 25% increase.", "deliverable: numeric"
    )
    assert result.status is VerificationStatus.FAILED
    row = _row(result, "numeric_percent_changes")
    assert row.passed is False and "50" in " ".join(row.reasons)


@pytest.mark.mock
def test_numeric_ratio_mismatch_fails():
    result = classify_result("The ratio 1:4 is 0.5.", "deliverable: numeric")
    assert result.status is VerificationStatus.FAILED
    assert _row(result, "numeric_ratios").passed is False


@pytest.mark.mock
def test_numeric_currency_mix_has_dedicated_evidence_row():
    result = classify_result("Cost is $10 and €20.", "deliverable: numeric")
    row = _row(result, "numeric_currency_mix")
    assert row.passed is False and "mixed currencies" in " ".join(row.reasons)


@pytest.mark.mock
def test_writing_must_include_violation_fails():
    result = classify_result(
        "This guide covers installation only.",
        "deliverable: writing\nmust_include: onboarding, security",
    )
    assert result.status is VerificationStatus.FAILED
    row = _row(result, "writing_must_include")
    assert row.passed is False and "onboarding" in " ".join(row.reasons)


@pytest.mark.mock
def test_writing_must_exclude_violation_fails():
    result = classify_result(
        "Use the legacy interface carefully.",
        "deliverable: writing\nmust_exclude: deprecated, legacy",
    )
    assert result.status is VerificationStatus.FAILED
    row = _row(result, "writing_must_exclude")
    assert row.passed is False and "legacy" in " ".join(row.reasons)


@pytest.mark.mock
def test_writing_min_words_and_target_audience_jargon_cap():
    short = classify_result(
        "Too short.",
        "deliverable: writing\nmin_words: 10",
    )
    assert _row(short, "writing_min_words").passed is False

    jargon = classify_result(
        "We leverage synergy and utilize methodology paradigm operationalize telemetry.",
        "deliverable: writing\ntarget_audience: general",
    )
    row = _row(jargon, "writing_jargon_cap")
    assert row.passed is False and "general" in " ".join(row.reasons)


# --------------------------------------------------------------------------- #
# VERIFIED gate
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_verified_requires_substantive_evidence_not_formatting_only():
    formatted = classify_result(
        "<html><head><title>T</title></head><body><p>Hello</p></body></html>",
        "deliverable: software",
        open_ended=False,
    )
    assert formatted.status is not VerificationStatus.VERIFIED
    assert formatted.objective_signals == 0

    prose = classify_result(
        "A thoughtful and complete summary of the work.",
        "deliverable: writing\nplain language",
        open_ended=False,
    )
    assert prose.status is not VerificationStatus.VERIFIED


@pytest.mark.mock
def test_verified_earned_by_independent_recomputation():
    result = classify_result("12 + 30 = 42", "deliverable: numeric", open_ended=False)
    assert result.status is VerificationStatus.VERIFIED
    assert result.objective_signals >= 1
    assert _row(result, "numeric_arithmetic").passed is True


@pytest.mark.mock
def test_substantive_rows_reported_for_decimal_risk():
    from app.services import validation as validation_module

    names = validation_module._SUBSTANTIVE_CHECKS
    assert {"research_sources_verified", "software_tests_executed", "numeric_totals"} <= names
    assert not ({"software_html_structure", "writing_must_include", "numeric_units"} & names)
