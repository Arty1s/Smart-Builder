"""Deliverable-aware validation depth: software / research / numeric / writing.

All checks are deterministic and bounded; no network or real inference is used.
"""

from __future__ import annotations

import pytest

from app.services.validation import (
    CheckEvidence,
    QualityValidator,
    VerificationStatus,
    classify_result,
    deliverable_checks,
    deliverable_kind,
)


def _result(output, criteria, **kwargs):
    return classify_result(output, criteria, **kwargs)


def _row(result, check):
    return next(row for row in result.evidence if row.check == check)


# --------------------------------------------------------------------------- #
# 0. Contract / detection
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_deliverable_checks_return_evidence_rows():
    rows = deliverable_checks("x = 1", "deliverable: software")
    assert rows
    assert all(isinstance(row, CheckEvidence) for row in rows)
    assert {row.source for row in rows} <= {"deterministic", "self"}
    assert len(rows) <= 12  # bounded, no unbounded scan


@pytest.mark.mock
@pytest.mark.parametrize(
    "criteria,expected",
    [
        ("deliverable: software", "software"),
        ("deliverable: research\nrequire_citations: true", "research"),
        ("deliverable: numeric", "numeric"),
        ("deliverable: writing", "writing"),
        ("deliverable: alien", "unknown"),
        ("no kind declared", None),
    ],
)
def test_deliverable_kind_detection(criteria, expected):
    assert deliverable_kind(criteria) == expected
    assert deliverable_kind("anything", metadata={"deliverable": "software"}) == "software"


# --------------------------------------------------------------------------- #
# 1. Software
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_software_python_compile_failure_and_success():
    good = "```python\nx = 1\nprint(x)\n```"
    bad = "```python\ndef broken(:\n    pass\n```"
    passed = _result(good, "deliverable: software")
    failed = _result(bad, "deliverable: software")
    assert passed.status is VerificationStatus.VERIFIED
    assert _row(passed, "software_python_compile").passed is True
    assert failed.status is VerificationStatus.FAILED
    assert _row(failed, "software_python_compile").passed is False
    assert _row(failed, "software_python_compile").reasons


@pytest.mark.mock
def test_software_json_parse_check():
    valid = _result('{"ok": true}', "deliverable: software\nstructured_output: valid JSON")
    invalid = _result("{not json", "deliverable: software\nstructured_output: valid JSON")
    assert valid.status is VerificationStatus.VERIFIED
    assert _row(valid, "software_json_parse").passed is True
    assert invalid.status is VerificationStatus.FAILED
    assert _row(invalid, "software_json_parse").passed is False


@pytest.mark.mock
def test_software_html_structure_check():
    incomplete = _result("<html><body><p>Hello</p>", "deliverable: software")
    complete = _result(
        "<html><head><title>T</title></head><body><p>Hello</p></body></html>",
        "deliverable: software",
    )
    assert _row(incomplete, "software_html_structure").passed is False
    assert "unclosed <html>" in " ".join(_row(incomplete, "software_html_structure").reasons)
    assert _row(complete, "software_html_structure").passed is True


@pytest.mark.mock
def test_software_file_existence_check(tmp_path):
    (tmp_path / "report.py").write_text("x = 1", encoding="utf-8")
    criteria = "deliverable: software\nfile_exists: report.py"
    output = "x = 1  # a complete small module"
    found = QualityValidator.validate(output, criteria, workspace_root=tmp_path)
    missing = QualityValidator.validate(
        output, "deliverable: software\nfile_exists: missing.py", workspace_root=tmp_path
    )
    assert found["status"] == "VERIFIED"
    assert missing["status"] == "FAILED"
    assert any("missing.py" in reason for reason in missing["failures"])


@pytest.mark.mock
def test_software_tests_pass_check_is_bounded_when_tests_are_declared():
    failed = _result("no runnable code here", "deliverable: software\ntests: pytest required")
    row = _row(failed, "software_tests_pass")
    assert row.passed is False
    assert row.reasons


# --------------------------------------------------------------------------- #
# 2. Research
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_research_missing_citations_fails():
    result = _result(
        "A summary of several findings without references.",
        "deliverable: research\nrequire_citations: true",
    )
    assert result.status is VerificationStatus.FAILED
    row = _row(result, "research_citations")
    assert row.passed is False and row.source == "deterministic"
    assert "2 required" in " ".join(row.reasons)


@pytest.mark.mock
def test_research_present_citations_can_verify():
    result = _result(
        "Findings are documented at https://example.org/a and https://example.org/b.",
        "deliverable: research\nrequire_citations: true",
    )
    assert result.status in (VerificationStatus.VERIFIED, VerificationStatus.PARTIALLY_VERIFIED)
    assert _row(result, "research_citations").passed is True


@pytest.mark.mock
def test_research_reference_numbers_count_as_citations():
    result = _result(
        "The mechanism is described [1] and confirmed [4].",
        "deliverable: research\nrequire_citations: true",
    )
    assert _row(result, "research_citations").passed is True


@pytest.mark.mock
def test_research_rejects_as_an_ai_language():
    result = _result(
        "As an AI, I cannot verify this. https://a.example and https://b.example.",
        "deliverable: research\nrequire_citations: true",
    )
    assert result.status is VerificationStatus.FAILED
    assert _row(result, "research_no_self_reference").passed is False


@pytest.mark.mock
def test_research_flags_unsupported_claim_without_source():
    result = _result(
        "Studies show the effect is significant. Other details are listed.",
        "deliverable: research",
    )
    assert result.status is VerificationStatus.FAILED
    row = _row(result, "research_unsupported_claims")
    assert row.passed is False and row.source == "self"
    assert "without a source" in " ".join(row.reasons)


@pytest.mark.mock
def test_research_flags_contradictory_numbers():
    result = _result(
        "Revenue is 20%. Later, revenue is 30%.",
        "deliverable: research",
    )
    assert result.status is VerificationStatus.FAILED
    assert _row(result, "research_contradictions").passed is False


# --------------------------------------------------------------------------- #
# 3. Numeric / business
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_numeric_arithmetic_is_verified_safely():
    good = _result("12 + 30 = 42", "deliverable: numeric")
    bad = _result("12 + 30 = 45", "deliverable: numeric")
    assert _row(good, "numeric_arithmetic").passed is True
    assert bad.status is VerificationStatus.FAILED
    assert "incorrect" in " ".join(_row(bad, "numeric_arithmetic").reasons)


@pytest.mark.mock
def test_numeric_percentage_expression_is_verified():
    good = _result("20% of 150 = 30", "deliverable: numeric")
    bad = _result("20% of 150 = 45", "deliverable: numeric")
    assert _row(good, "numeric_arithmetic").passed is True
    assert _row(bad, "numeric_arithmetic").passed is False


@pytest.mark.mock
def test_numeric_total_mismatch_is_detected_within_1_percent_tolerance():
    criteria = "deliverable: numeric"
    bad = _result("Parts: 10, 20, 30. Total: 100", criteria)
    good = _result("Parts: 10, 20, 30. Total: 60", criteria)
    within = _result("Parts: 10, 20, 30. Total: 60.5", criteria)
    assert bad.status is VerificationStatus.FAILED
    assert _row(bad, "numeric_totals").passed is False
    assert _row(good, "numeric_totals").passed is True
    assert _row(within, "numeric_totals").passed is True


@pytest.mark.mock
def test_numeric_currency_and_unit_consistency():
    mixed = _result("The cost is $10 and €20.", "deliverable: numeric")
    single = _result("The cost is $10 and $20.", "deliverable: numeric")
    assert _row(mixed, "numeric_units").passed is False
    assert "mixed currencies" in " ".join(_row(mixed, "numeric_units").reasons)
    assert _row(single, "numeric_units").passed is True
    units = _result("Distance: 10 km and 5 mi.", "deliverable: numeric")
    assert _row(units, "numeric_units").passed is False


# --------------------------------------------------------------------------- #
# 4. Writing
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_writing_max_words_violation():
    criteria = "deliverable: writing\nmax_words: 10"
    short = _result("Short and complete.", criteria)
    long = _result(" ".join(["word"] * 30), criteria)
    assert _row(short, "writing_max_words").passed is True
    assert long.status is VerificationStatus.FAILED
    row = _row(long, "writing_max_words")
    assert row.passed is False and "30 words" in " ".join(row.reasons)


@pytest.mark.mock
def test_writing_required_sections_and_completeness():
    criteria = "deliverable: writing\nrequired_sections: Intro, Conclusion\nmin_length: 30"
    complete = _result("Intro discusses the topic at length. Conclusion summarises it.", criteria)
    missing = _result("Intro discusses the topic at length.", criteria)
    assert _row(complete, "writing_sections").passed is True
    assert missing.status is VerificationStatus.FAILED
    assert _row(missing, "writing_sections").passed is False


@pytest.mark.mock
def test_writing_jargon_ratio_for_plain_language():
    criteria = "deliverable: writing\nplain language"
    jargon = _result(
        "We must leverage operationalize methodology paradigm synergy heterogenous telemetry.",
        criteria,
    )
    plain = _result("We must explain the steps clearly for every reader here.", criteria)
    assert jargon.status is VerificationStatus.FAILED
    assert _row(jargon, "writing_tone").passed is False
    assert _row(jargon, "writing_tone").source == "self"
    assert _row(plain, "writing_tone").passed is True


# --------------------------------------------------------------------------- #
# 5. Classification ladder / integration
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_unknown_deliverable_is_capped_at_partially_verified():
    result = _result(
        "A long and complete description of something unusual.",
        "deliverable: exotic\nrequire_citations: true",
        open_ended=False,
    )
    assert result.status is VerificationStatus.PARTIALLY_VERIFIED
    assert result.status is not VerificationStatus.VERIFIED
    assert any(row.check == "deliverable_kind" for row in result.evidence)


@pytest.mark.mock
def test_classification_ladder_with_deliverable_evidence():
    objective = _result('{"ok": true}', "deliverable: software\nstructured_output: valid JSON")
    subjective = _result(
        "A thoughtful summary of the work.",
        "deliverable: writing\nplain language",
    )
    unverified = _result(
        "some text",
        "Give a short summary",
        open_ended=False,
        check_results={"deliverable_completeness": []},
    )
    assert objective.status is VerificationStatus.VERIFIED
    assert subjective.status is VerificationStatus.PARTIALLY_VERIFIED
    assert unverified.status is VerificationStatus.UNVERIFIED


@pytest.mark.mock
def test_quality_validator_integrates_deliverable_depth():
    failed = QualityValidator.validate(
        "No sources at all.", "deliverable: research\nrequire_citations: true"
    )
    passed = QualityValidator.validate(
        "https://a.example and https://b.example document this.",
        "deliverable: research\nrequire_citations: true",
    )
    assert failed.passed is False
    assert failed["status"] == "FAILED"
    assert "research_citations" in failed["details"]["check_results"]
    assert failed["details"]["deliverable_kind"] == "research"
    assert passed.passed is True
    assert passed["status"] == "VERIFIED"
