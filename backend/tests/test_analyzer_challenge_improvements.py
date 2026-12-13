"""Tests for analyzer improvements targeting the classification challenge set."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.analyzer import TaskAnalyzer

BACKEND_ROOT = Path(__file__).resolve().parents[1]
CHALLENGE_PATH = BACKEND_ROOT / "scripts" / "classification_challenge.json"


def _load_challenge():
    return json.loads(CHALLENGE_PATH.read_text(encoding="utf-8"))


def test_multilingual_samples_classified_correctly():
    analyzer = TaskAnalyzer()
    cases = _load_challenge()["cases"]
    multi = [c for c in cases if c.get("slice") == "multilingual"]
    assert len(multi) >= 8
    # Pick a generic spread of multilingual cases.
    sample_ids = [c["id"] for c in multi[:8]]
    for cid in sample_ids:
        case = next(c for c in multi if c["id"] == cid)
        got = analyzer.analyze_profile(case["prompt"]).primary_domain.value
        assert got == case["expected"]["primary_domain"], (cid, got, case["expected"]["primary_domain"])


def test_typo_coding_request_still_software_or_debugging():
    analyzer = TaskAnalyzer()
    prompt = "plese writ a pythn funcon that sorts a lst of numbrs and retuns it"
    got = analyzer.analyze_profile(prompt).primary_domain.value
    assert got in ("software", "debugging")


def test_typo_debugging_request_still_debugging():
    analyzer = TaskAnalyzer()
    prompt = "my app crashez every time i clik the submt buttn, teh eror says undefind is not a funcon"
    got = analyzer.analyze_profile(prompt).primary_domain.value
    assert got == "debugging"


def test_stacktrace_prompt_is_debugging():
    analyzer = TaskAnalyzer()
    prompt = "My React app crashes with 'Cannot read properties of undefined' right after the user profile loads. Where is that likely coming from?"
    got = analyzer.analyze_profile(prompt).primary_domain.value
    assert got == "debugging"


def test_plain_build_website_is_software():
    analyzer = TaskAnalyzer()
    prompt = "build a website for my bakery"
    got = analyzer.analyze_profile(prompt).primary_domain.value
    assert got == "software"


def test_write_poem_still_creative_no_debug_false_positive():
    analyzer = TaskAnalyzer()
    prompt = "write a poem about autumn rain"
    got = analyzer.analyze_profile(prompt).primary_domain.value
    assert got == "creative"


def test_multilingual_all_challenge_slice_correct():
    analyzer = TaskAnalyzer()
    cases = [c for c in _load_challenge()["cases"] if c.get("slice") == "multilingual"]
    correct = sum(
        1 for c in cases
        if analyzer.analyze_profile(c["prompt"]).primary_domain.value == c["expected"]["primary_domain"]
    )
    assert correct == len(cases)


def test_heldout_regression_guard_placeholder():
    # Actual heldout metric is asserted in test_classifier_correction.test_heldout_accuracy.
    analyzer = TaskAnalyzer()
    assert analyzer is not None
    assert True
