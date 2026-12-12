"""Hybrid classification evaluation (Phase 2, T1).

Runs the deterministic analyzer and (when available) the hybrid semantic
classifier over the versioned dataset ``classification_eval.json`` and
prints measured numbers:

- deterministic accuracy (primary_domain match rate) plus per-field
  agreement (min_complexity floor, requires_validation, multilingual,
  ambiguity_expected),
- per-class confusion (expected domain -> predicted domain counts),
- hybrid accuracy when an analysis-model classifier is available, else the
  honest status ``blocked: no analysis model`` (no fabricated numbers).

Exit code is always 0 on a successful run, including the blocked-hybrid
path.  ``run_eval()`` returns the metrics dict for programmatic use (tests).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.analysis_model import get_analysis_classifier
from app.services.analyzer import TaskAnalyzer
from app.services.semantic_classifier import (
    classify,
    clear_classification_cache,
    confidence_for,
)

DATASET_PATH = Path(__file__).resolve().parent / "classification_eval.json"
BLOCKED_STATUS = "blocked: no analysis model"


def load_dataset(path: str | Path = DATASET_PATH) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _check_case(case: dict[str, Any], domain: str, complexity: int,
                needs_validation: bool, info: dict[str, Any]) -> dict[str, Any]:
    expected = case.get("expected", {})
    checks: dict[str, Any] = {}
    if "primary_domain" in expected:
        checks["domain"] = (domain == expected["primary_domain"])
    if "min_complexity" in expected:
        checks["min_complexity"] = (complexity >= int(expected["min_complexity"]))
    if "requires_validation" in expected:
        checks["requires_validation"] = (needs_validation == bool(expected["requires_validation"]))
    if "multilingual" in expected:
        checks["multilingual"] = (info["multilingual"] == bool(expected["multilingual"]))
    if "ambiguity_expected" in expected:
        checks["ambiguity"] = (info["ambiguous"] == bool(expected["ambiguity_expected"]))
    return checks


def run_eval(
    dataset_path: str | Path = DATASET_PATH,
    db: Any = None,
    classifier: Any = "auto",
) -> dict[str, Any]:
    """Evaluate deterministic (+ hybrid, when available) classification.

    ``classifier="auto"`` resolves via ``get_analysis_classifier(db)``;
    pass an explicit callable to force hybrid, or ``None`` to force the
    blocked-hybrid path.
    """
    dataset = load_dataset(dataset_path)
    cases = dataset.get("cases", [])
    version = dataset.get("version", "unknown")

    if classifier == "auto":
        resolved, reason = get_analysis_classifier(db)
    else:
        resolved, reason = classifier, ("injected" if classifier is not None else BLOCKED_STATUS)

    clear_classification_cache()
    analyzer = TaskAnalyzer()

    per_case: list[dict[str, Any]] = []
    confusion: dict[str, dict[str, int]] = {}
    det_correct = 0
    det_checked = 0
    field_hits: dict[str, int] = {}
    field_totals: dict[str, int] = {}
    hybrid_correct = 0
    hybrid_checked = 0
    hybrid_cost = 0.0
    hybrid_escalated = 0

    for case in cases:
        prompt = case["prompt"]
        context = case.get("context")
        profile = analyzer.analyze_profile(prompt, context)
        domain = profile.primary_domain.value if hasattr(profile.primary_domain, "value") else str(profile.primary_domain)
        info = confidence_for(prompt, profile)
        checks = _check_case(case, domain, profile.complexity, profile.needs_validation, info)
        for name, ok in checks.items():
            field_totals[name] = field_totals.get(name, 0) + 1
            field_hits[name] = field_hits.get(name, 0) + (1 if ok else 0)
        if "domain" in checks:
            det_checked += 1
            det_correct += 1 if checks["domain"] else 0
        expected_domain = case.get("expected", {}).get("primary_domain", "?")
        confusion.setdefault(expected_domain, {}).setdefault(domain, 0)
        confusion[expected_domain][domain] += 1

        hybrid_domain: str | None = None
        hybrid_ok: bool | None = None
        escalated = False
        cost = 0.0
        if resolved is not None:
            try:
                result = classify(prompt, context, classifier=resolved)
            except Exception:
                result = None
            if result is not None:
                hprof = result.profile
                hybrid_domain = hprof.primary_domain.value if hasattr(hprof.primary_domain, "value") else str(hprof.primary_domain)
                escalated = result.escalated
                cost = result.cost_usd
                hybrid_escalated += 1 if escalated else 0
                hybrid_cost += cost
                if "primary_domain" in case.get("expected", {}):
                    hybrid_ok = (hybrid_domain == expected_domain)
                    hybrid_checked += 1
                    hybrid_correct += 1 if hybrid_ok else 0
        per_case.append({
            "id": case.get("id"),
            "expected_domain": expected_domain,
            "deterministic_domain": domain,
            "deterministic_checks": checks,
            "hybrid_domain": hybrid_domain,
            "hybrid_ok": hybrid_ok,
            "escalated": escalated,
            "cost_usd": cost,
        })

    deterministic_accuracy = (det_correct / det_checked) if det_checked else None
    field_agreement = {
        name: (field_hits[name] / total) for name, total in field_totals.items()
    }
    if resolved is None:
        hybrid: dict[str, Any] = {
            "status": BLOCKED_STATUS,
            "reason": reason,
            "accuracy": None,
            "correct": 0,
            "checked": 0,
            "escalated": 0,
            "total_cost_usd": 0.0,
        }
    else:
        hybrid = {
            "status": "ok",
            "reason": reason,
            "accuracy": (hybrid_correct / hybrid_checked) if hybrid_checked else None,
            "correct": hybrid_correct,
            "checked": hybrid_checked,
            "escalated": hybrid_escalated,
            "total_cost_usd": round(hybrid_cost, 6),
        }

    return {
        "version": version,
        "n": len(cases),
        "deterministic": {
            "accuracy": deterministic_accuracy,
            "correct": det_correct,
            "checked": det_checked,
            "field_agreement": field_agreement,
        },
        "hybrid": hybrid,
        "confusion": confusion,
        "cases": per_case,
    }


def _fmt(value: float | None) -> str:
    return f"{value:.3f}" if isinstance(value, float) else "n/a"


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Evaluate hybrid task classification.")
    parser.add_argument("--dataset", default=str(DATASET_PATH))
    args = parser.parse_args()

    metrics = run_eval(args.dataset)
    det = metrics["deterministic"]
    hyb = metrics["hybrid"]
    print(f"dataset version={metrics['version']} n={metrics['n']}")
    print(f"deterministic accuracy: {det['correct']}/{det['checked']} = {_fmt(det['accuracy'])}")
    for name, value in sorted(det["field_agreement"].items()):
        print(f"  field {name}: {_fmt(value)}")
    if hyb["status"] == BLOCKED_STATUS:
        print(f"hybrid: {BLOCKED_STATUS} ({hyb['reason']})")
    else:
        print(f"hybrid accuracy: {hyb['correct']}/{hyb['checked']} = {_fmt(hyb['accuracy'])} "
              f"(escalated={hyb['escalated']}, cost=${hyb['total_cost_usd']:.6f})")
    print("confusion (expected -> predicted:count):")
    for expected in sorted(metrics["confusion"]):
        row = metrics["confusion"][expected]
        detail = ", ".join(f"{pred}:{count}" for pred, count in sorted(row.items()))
        print(f"  {expected} -> {detail}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
