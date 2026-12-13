"""Tests for the independently hand-authored classification challenge set.

These tests pin dataset hygiene (size, valid domains, slice presence, schema
compatibility with eval_classification.py) and that the real deterministic /
hybrid(classifier=None) classifiers run over the full set without exceptions.
Accuracy is asserted only above a sanity floor; the measured value lives in
audit/CLASSIFICATION_CHALLENGE_REPORT.md and must not be inflated here.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = BACKEND_ROOT / "scripts"
DATASET_PATH = SCRIPTS_DIR / "classification_challenge.json"
EVAL_PATH = SCRIPTS_DIR / "eval_challenge.py"

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.task_profile import TaskDomain  # noqa: E402

VALID_DOMAINS = {member.value for member in TaskDomain}
ALLOWED_EXPECTED_KEYS = {
    "primary_domain",
    "min_complexity",
    "requires_validation",
    "multilingual",
    "ambiguity_expected",
}
REQUIRED_SLICES = {"typos", "multilingual", "ambiguous", "misleading", "followup"}


def _load_dataset() -> dict:
    with open(DATASET_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def _load_runner():
    spec = importlib.util.spec_from_file_location("eval_challenge", EVAL_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_dataset_size_in_band() -> None:
    dataset = _load_dataset()
    cases = dataset["cases"]
    assert 150 <= len(cases) <= 200, f"challenge size {len(cases)} outside 150..200"


def test_ids_and_prompts_unique_and_nonempty() -> None:
    cases = _load_dataset()["cases"]
    ids = [case["id"] for case in cases]
    prompts = [case["prompt"] for case in cases]
    assert len(ids) == len(set(ids))
    assert len(prompts) == len(set(prompts))
    assert all(isinstance(p, str) and p.strip() for p in prompts)


def test_all_expected_domains_valid() -> None:
    cases = _load_dataset()["cases"]
    for case in cases:
        domain = case["expected"]["primary_domain"]
        assert domain in VALID_DOMAINS, f"{case['id']}: invalid domain {domain!r}"


def test_expected_schema_matches_eval_contract() -> None:
    cases = _load_dataset()["cases"]
    for case in cases:
        assert {"id", "prompt", "expected"} <= set(case)
        expected = case["expected"]
        assert set(expected) <= ALLOWED_EXPECTED_KEYS, (
            f"{case['id']}: unexpected expected keys {sorted(set(expected) - ALLOWED_EXPECTED_KEYS)}"
        )
        assert "primary_domain" in expected
        if "min_complexity" in expected:
            assert 1 <= int(expected["min_complexity"]) <= 5


def test_required_slices_present_by_tag_and_slice() -> None:
    cases = _load_dataset()["cases"]
    by_slice = Counter(case.get("slice") for case in cases)
    by_tag: Counter[str] = Counter()
    for case in cases:
        for tag in case.get("tags", []):
            by_tag[str(tag)] += 1
    for slice_name in REQUIRED_SLICES:
        assert by_slice.get(slice_name, 0) > 0 or by_tag.get(slice_name, 0) > 0, (
            f"slice/tag {slice_name!r} missing from challenge set"
        )
    # Task asks for roughly fifteen multilingual prompts (ES/DE/FR/PT mix).
    assert 12 <= by_slice.get("multilingual", 0) <= 20


def test_all_sixteen_domains_represented() -> None:
    cases = _load_dataset()["cases"]
    domains = {case["expected"]["primary_domain"] for case in cases}
    assert domains == VALID_DOMAINS, f"missing domains: {sorted(VALID_DOMAINS - domains)}"


def test_original_eval_script_accepts_dataset() -> None:
    # The existing eval_classification.py must tolerate the extra slice/tags
    # keys; run its loader/checker directly rather than the full suite.
    spec = importlib.util.spec_from_file_location(
        "eval_classification", SCRIPTS_DIR / "eval_classification.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    dataset = module.load_dataset(DATASET_PATH)
    assert len(dataset["cases"]) >= 150
    for case in dataset["cases"]:
        assert case["prompt"].strip()
        assert case["expected"]["primary_domain"] in VALID_DOMAINS


def test_classifier_runs_over_full_set_without_exceptions() -> None:
    runner = _load_runner()
    metrics = runner.run_challenge(DATASET_PATH)
    assert metrics["errors"] == []
    assert metrics["n"] >= 150
    assert metrics["confusion"], "confusion matrix must be non-empty"
    assert metrics["per_domain"], "per-domain metrics must be present"
    assert metrics["per_slice"], "per-slice metrics must be present"
    for slice_name in REQUIRED_SLICES:
        assert slice_name in metrics["per_slice"], f"slice {slice_name!r} not measured"
    # Hybrid with classifier=None must run and stay deterministic.
    assert metrics["hybrid_none"]["checked"] == metrics["n"]
    assert metrics["hybrid_none"]["disagree_with_deterministic"] == 0


def test_measured_accuracy_above_sanity_floor_only() -> None:
    runner = _load_runner()
    metrics = runner.run_challenge(DATASET_PATH)
    accuracy = metrics["deterministic"]["accuracy"]
    assert accuracy is not None
    # Sanity floor only: the real number is reported, never asserted high.
    assert accuracy > 0.30, f"deterministic accuracy {accuracy:.3f} below sanity floor"
    assert accuracy <= 1.0
