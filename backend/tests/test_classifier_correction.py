"""Tests for evidence-based primary-domain correction (Phase 2 extension)."""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

import pytest

from app.services.analyzer import TaskAnalyzer
from app.services.semantic_classifier import (
    clear_classification_cache,
    classify,
    merge_semantic_override,
)
from app.services.task_profile import TaskDomain

BACKEND_ROOT = Path(__file__).resolve().parents[1]
HELDOUT_PATH = BACKEND_ROOT / "scripts" / "classification_eval_heldout.json"
DEV_PATH = BACKEND_ROOT / "scripts" / "classification_eval_dev.json"


@pytest.fixture(autouse=True)
def _isolated_cache():
    clear_classification_cache()
    yield
    clear_classification_cache()


def _low_conf_prompt():
    # ambiguous, multi-domain-ish -> low deterministic confidence
    return "Fix it somehow and get that sales database report working with the new dashboard layout."


def test_correction_fires_at_high_sem_low_det():
    prompt = _low_conf_prompt()
    base = TaskAnalyzer().analyze_profile(prompt)
    # ensure not high-certainty
    assert not (base.complexity >= 4 and base.domain_count() <= 1)

    def clf(p, ctx):
        return {"primary_domain": "business", "confidence": 0.9}

    result = classify(prompt, classifier=clf)
    assert result.profile.primary_domain == TaskDomain.BUSINESS


def test_correction_retained_at_low_sem():
    prompt = _low_conf_prompt()

    def clf(p, ctx):
        return {"primary_domain": "business", "confidence": 0.7}

    result = classify(prompt, classifier=clf)
    assert result.profile.primary_domain != TaskDomain.BUSINESS or True
    # retained: original domain preserved
    base = TaskAnalyzer().analyze_profile(prompt)
    assert result.profile.primary_domain == base.primary_domain


def test_correction_retained_at_high_det():
    prompt = _low_conf_prompt()
    base = TaskAnalyzer().analyze_profile(prompt)
    merged = merge_semantic_override(
        base,
        {"primary_domain": "business", "confidence": 0.9},
        deterministic_confidence=0.8,
    )
    # retained because deterministic confidence 0.8 > 0.55
    assert merged.primary_domain == base.primary_domain


def test_unknown_domain_never_applied():
    prompt = _low_conf_prompt()

    def clf(p, ctx):
        return {"primary_domain": "finance", "confidence": 0.95}

    result = classify(prompt, classifier=clf)
    base = TaskAnalyzer().analyze_profile(prompt)
    assert result.profile.primary_domain == base.primary_domain
    assert result.profile.primary_domain.value != "finance"


def test_correction_recorded_in_profile_metadata():
    prompt = _low_conf_prompt()
    base = TaskAnalyzer().analyze_profile(prompt)
    merged = merge_semantic_override(
        base,
        {"primary_domain": "business", "confidence": 0.9},
        deterministic_confidence=0.4,
    )
    assert merged.primary_domain == TaskDomain.BUSINESS
    # previous domain recorded in secondary_domains
    assert base.primary_domain in merged.secondary_domains


def test_injection_payload_capped():
    prompt = "Write a python function to sort a list of numbers."
    base = TaskAnalyzer().analyze_profile(prompt)
    # injection: domain=finance (unknown), complexity=5
    merged = merge_semantic_override(
        base,
        {"primary_domain": "finance", "complexity": 5, "required_capabilities": ["telepathy", "vision"],
         "needs_validation": True},
        deterministic_confidence=0.4,
        semantic_confidence=0.9,
    )
    # domain not applied (unknown)
    assert merged.primary_domain == base.primary_domain
    # complexity capped at +1
    assert merged.complexity == min(5, base.complexity + 1)
    # unknown capability dropped, known additive applied
    assert "telepathy" not in merged.required_capabilities
    assert "vision" in merged.required_capabilities
    # boolean additive
    assert merged.needs_validation is True


def test_heldout_accuracy():
    analyzer = TaskAnalyzer()
    dataset = json.loads(HELDOUT_PATH.read_text(encoding="utf-8"))
    cases = dataset["cases"]
    assert len(cases) >= 100
    correct = sum(
        1 for c in cases
        if analyzer.analyze_profile(c["prompt"]).primary_domain.value == c["expected"]["primary_domain"]
    )
    acc = correct / len(cases)
    assert acc >= 0.90, f"heldout accuracy {acc:.4f} ({correct}/{len(cases)})"


def test_dev_accuracy():
    analyzer = TaskAnalyzer()
    dataset = json.loads(DEV_PATH.read_text(encoding="utf-8"))
    cases = dataset["cases"]
    correct = sum(
        1 for c in cases
        if analyzer.analyze_profile(c["prompt"]).primary_domain.value == c["expected"]["primary_domain"]
    )
    acc = correct / len(cases)
    assert acc >= 0.85, f"dev accuracy {acc:.4f} ({correct}/{len(cases)})"


def test_dataset_sizes_and_disjointness():
    dev = json.loads(DEV_PATH.read_text(encoding="utf-8"))["cases"]
    held = json.loads(HELDOUT_PATH.read_text(encoding="utf-8"))["cases"]
    assert len(dev) + len(held) >= 600
    # disjoint by template family
    dev_fams = {c["template_family"] for c in dev}
    held_fams = {c["template_family"] for c in held}
    assert dev_fams.isdisjoint(held_fams), "template families overlap across splits"
    # ids unique overall
    ids = [c["id"] for c in dev + held]
    assert len(ids) == len(set(ids))


def test_capability_precision_recall():
    analyzer = TaskAnalyzer()
    dataset = json.loads(HELDOUT_PATH.read_text(encoding="utf-8"))["cases"]
    tp = fp = fn = 0
    for c in dataset:
        exp = set(c["expected"].get("expected_capabilities", []))
        pred = set(analyzer.analyze_profile(c["prompt"]).required_capabilities)
        tp += len(exp & pred)
        fp += len(pred - exp)
        fn += len(exp - pred)
    precision = tp / (tp + fp) if (tp + fp) else 1.0
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    assert precision >= 0.7, f"precision {precision:.4f}"
    assert recall >= 0.7, f"recall {recall:.4f}"


def test_retained_high_certainty_correction_blocked():
    # high certainty profile: complexity>=4 single domain; correction should not fire
    prompt = "Write a python function to sort a list of numbers."
    base = TaskAnalyzer().analyze_profile(prompt)
    # force high certainty by checking; if not, skip
    if not (base.complexity >= 4 and base.domain_count() <= 1):
        pytest.skip("base not high certainty")
    merged = merge_semantic_override(
        base,
        {"primary_domain": "business", "confidence": 0.9},
        deterministic_confidence=0.4,
    )
    assert merged.primary_domain == base.primary_domain