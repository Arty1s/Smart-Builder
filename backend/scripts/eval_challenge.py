"""Challenge-set classification evaluation (independent hand-authored set).

Runs the REAL deterministic classifier (``TaskAnalyzer.analyze_profile``) and
the hybrid entry point ``semantic_classifier.classify(classifier=None)`` over
``classification_challenge.json`` and prints measured numbers:

- overall primary-domain accuracy (deterministic and hybrid-with-None),
- per-domain precision / recall / F1 and confusion counts,
- per-slice accuracy (slice field: core / typos / incomplete / misleading /
  multilingual / followup / ambiguous / simple),
- per-field agreement for the labels the schema carries
  (min_complexity, requires_validation, multilingual, ambiguity_expected),
- top failures with prompt, expected domain and predicted domain.

No classifier tuning is done here; this script only measures.  Exit code is 0
on a successful run.  ``run_challenge()`` returns the metrics dict for tests.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.analyzer import TaskAnalyzer
from app.services.semantic_classifier import (
    classify,
    clear_classification_cache,
    confidence_for,
)

DATASET_PATH = Path(__file__).resolve().parent / "classification_challenge.json"


def load_dataset(path: str | Path = DATASET_PATH) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _domain_of(profile: Any) -> str:
    value = getattr(profile, "primary_domain", "general")
    return value.value if hasattr(value, "value") else str(value)


def _slice_of(case: dict[str, Any]) -> str:
    slice_value = case.get("slice")
    if isinstance(slice_value, str) and slice_value.strip():
        return slice_value.strip()
    tags = case.get("tags") or []
    for tag in tags:
        if tag in ("typos", "incomplete", "misleading", "multilingual", "followup", "ambiguous", "simple"):
            return str(tag)
    return "core"


def run_challenge(
    dataset_path: str | Path = DATASET_PATH,
    max_failures: int = 25,
) -> dict[str, Any]:
    """Measure deterministic + hybrid(classifier=None) classification."""
    dataset = load_dataset(dataset_path)
    cases = dataset.get("cases", [])
    version = dataset.get("version", "unknown")

    clear_classification_cache()
    analyzer = TaskAnalyzer()

    confusion: dict[str, dict[str, int]] = {}
    per_domain_tp: Counter[str] = Counter()
    per_domain_fp: Counter[str] = Counter()
    per_domain_fn: Counter[str] = Counter()
    expected_counts: Counter[str] = Counter()
    predicted_counts: Counter[str] = Counter()

    slice_total: Counter[str] = Counter()
    slice_correct: Counter[str] = Counter()

    field_total: Counter[str] = Counter()
    field_hits: Counter[str] = Counter()

    det_correct = 0
    hybrid_correct = 0
    hybrid_disagree = 0
    failures: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    per_case: list[dict[str, Any]] = []

    for case in cases:
        case_id = case.get("id")
        prompt = case.get("prompt", "")
        expected = case.get("expected", {}) or {}
        expected_domain = str(expected.get("primary_domain", "?"))
        slice_name = _slice_of(case)
        try:
            profile = analyzer.analyze_profile(prompt, case.get("context"))
            got = _domain_of(profile)
            hybrid_result = classify(prompt, case.get("context"), classifier=None)
            hybrid_got = _domain_of(hybrid_result.profile)
        except Exception as exc:  # never let one bad case abort the run
            errors.append({"id": case_id, "prompt": prompt, "error": repr(exc)})
            slice_total[slice_name] += 1
            expected_counts[expected_domain] += 1
            per_domain_fn[expected_domain] += 1
            confusion.setdefault(expected_domain, {})
            continue

        ok = got == expected_domain
        if ok:
            det_correct += 1
            per_domain_tp[expected_domain] += 1
        else:
            per_domain_fn[expected_domain] += 1
            per_domain_fp[got] += 1
            if len(failures) < max_failures:
                failures.append(
                    {
                        "id": case_id,
                        "slice": slice_name,
                        "prompt": prompt,
                        "expected": expected_domain,
                        "got": got,
                        "complexity": getattr(profile, "complexity", None),
                        "min_complexity_expected": expected.get("min_complexity"),
                    }
                )
        if hybrid_got == expected_domain:
            hybrid_correct += 1
        if hybrid_got != got:
            hybrid_disagree += 1

        expected_counts[expected_domain] += 1
        predicted_counts[got] += 1
        confusion.setdefault(expected_domain, Counter())[got] += 1
        slice_total[slice_name] += 1
        if ok:
            slice_correct[slice_name] += 1

        # Field agreement for labels present in the schema (mirrors
        # eval_classification.py semantics).
        info = confidence_for(prompt, profile)
        checks: dict[str, bool] = {}
        if "min_complexity" in expected:
            checks["min_complexity"] = int(profile.complexity) >= int(expected["min_complexity"])
        if "requires_validation" in expected:
            checks["requires_validation"] = bool(profile.needs_validation) == bool(
                expected["requires_validation"]
            )
        if "multilingual" in expected:
            checks["multilingual"] = bool(info["multilingual"]) == bool(expected["multilingual"])
        if "ambiguity_expected" in expected:
            checks["ambiguity"] = bool(info["ambiguous"]) == bool(expected["ambiguity_expected"])
        for name, passed in checks.items():
            field_total[name] += 1
            field_hits[name] += 1 if passed else 0

        per_case.append(
            {
                "id": case_id,
                "slice": slice_name,
                "prompt": prompt,
                "expected_domain": expected_domain,
                "deterministic_domain": got,
                "hybrid_none_domain": hybrid_got,
                "ok": ok,
                "complexity": int(profile.complexity),
                "checks": checks,
            }
        )

    n = len(cases)
    domains = sorted(set(expected_counts) | set(predicted_counts))
    per_domain: dict[str, Any] = {}
    for domain in domains:
        tp = per_domain_tp.get(domain, 0)
        fp = per_domain_fp.get(domain, 0)
        fn = per_domain_fn.get(domain, 0)
        precision = (tp / (tp + fp)) if (tp + fp) else None
        recall = (tp / (tp + fn)) if (tp + fn) else None
        f1 = (
            (2 * precision * recall / (precision + recall))
            if precision is not None and recall is not None and (precision + recall)
            else None
        )
        per_domain[domain] = {
            "support": expected_counts.get(domain, 0),
            "predicted": predicted_counts.get(domain, 0),
            "correct": tp,
            "precision": precision,
            "recall": recall,
            "f1": f1,
        }

    per_slice: dict[str, Any] = {}
    for slice_name in sorted(slice_total):
        total = slice_total[slice_name]
        per_slice[slice_name] = {
            "n": total,
            "correct": slice_correct.get(slice_name, 0),
            "accuracy": (slice_correct.get(slice_name, 0) / total) if total else None,
        }

    field_agreement = {
        name: (field_hits[name] / field_total[name]) if field_total[name] else None
        for name in sorted(field_total)
    }

    return {
        "version": version,
        "n": n,
        "errors": errors,
        "deterministic": {
            "accuracy": (det_correct / n) if n else None,
            "correct": det_correct,
            "checked": n,
        },
        "hybrid_none": {
            "accuracy": (hybrid_correct / n) if n else None,
            "correct": hybrid_correct,
            "checked": n,
            "disagree_with_deterministic": hybrid_disagree,
        },
        "field_agreement": field_agreement,
        "field_totals": dict(field_total),
        "per_domain": per_domain,
        "per_slice": per_slice,
        "confusion": {k: dict(v) for k, v in confusion.items()},
        "failures": failures,
        "cases": per_case,
    }


def _fmt(value: float | None) -> str:
    return f"{value:.3f}" if isinstance(value, float) else "n/a"


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate classification on the challenge set.")
    parser.add_argument("--dataset", default=str(DATASET_PATH))
    parser.add_argument("--failures", type=int, default=15)
    args = parser.parse_args()

    metrics = run_challenge(args.dataset, max_failures=args.failures)
    det = metrics["deterministic"]
    hyb = metrics["hybrid_none"]
    print(f"dataset version={metrics['version']} n={metrics['n']} errors={len(metrics['errors'])}")
    print(
        f"deterministic accuracy: {det['correct']}/{det['checked']} = {_fmt(det['accuracy'])}"
    )
    print(
        f"hybrid(classifier=None) accuracy: {hyb['correct']}/{hyb['checked']} = "
        f"{_fmt(hyb['accuracy'])} (disagrees={hyb['disagree_with_deterministic']})"
    )
    print("field agreement:")
    for name, value in sorted(metrics["field_agreement"].items()):
        print(f"  {name}: {_fmt(value)} (n={metrics['field_totals'].get(name, 0)})")
    print("per-slice accuracy:")
    for slice_name in sorted(metrics["per_slice"]):
        row = metrics["per_slice"][slice_name]
        print(f"  {slice_name}: {row['correct']}/{row['n']} = {_fmt(row['accuracy'])}")
    print("per-domain precision/recall:")
    for domain in sorted(metrics["per_domain"]):
        row = metrics["per_domain"][domain]
        print(
            f"  {domain}: support={row['support']} predicted={row['predicted']} "
            f"correct={row['correct']} P={_fmt(row['precision'])} "
            f"R={_fmt(row['recall'])} F1={_fmt(row['f1'])}"
        )
    print("confusion (expected -> predicted:count):")
    for expected in sorted(metrics["confusion"]):
        row = metrics["confusion"][expected]
        detail = ", ".join(f"{pred}:{count}" for pred, count in sorted(row.items()))
        print(f"  {expected} -> {detail}")
    print("top failures:")
    for failure in metrics["failures"][: args.failures]:
        print(
            f"  [{failure['slice']}] {failure['id']}: expected={failure['expected']} "
            f"got={failure['got']} :: {failure['prompt']!r}"
        )
    for error in metrics["errors"]:
        print(f"  ERROR {error['id']}: {error['error']} :: {error['prompt']!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
