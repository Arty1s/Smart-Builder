"""Reproducible routing demonstration.

Fixtures only: five synthetic candidate models with *declared* profiles are
fed through the real analyzer → eligibility → ranking → strategy pipeline to
show that different tasks produce different domains, strategies and models
with explicit reasons. Numbers are fixture values, not claims about any real
vendor's performance.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.analyzer import TaskAnalyzer
from app.services.router import ModelRouter

CANDIDATES = [
    {
        "model_id": 1, "name": "cheap-fast", "is_enabled": True, "is_verified": True,
        "provider_enabled": True, "provider_healthy": True,
        "capabilities": ["chat", "code", "translation"], "context_window": 32_000,
        "supports_tools": False, "input_cost_per_1m": 0.10, "output_cost_per_1m": 0.30,
        "bench": {"coding": 0.62, "general": 0.60, "translation": 0.70},
        "success_rate": 0.82, "latency_ms": 420,
    },
    {
        "model_id": 2, "name": "strong-code", "is_enabled": True, "is_verified": True,
        "provider_enabled": True, "provider_healthy": True,
        "capabilities": ["chat", "code", "tools", "structured_output", "debugging", "reasoning"],
        "context_window": 200_000, "supports_tools": True,
        "input_cost_per_1m": 3.00, "output_cost_per_1m": 12.00,
        "bench": {"coding": 0.93, "debugging": 0.91, "general": 0.86},
        "success_rate": 0.94, "latency_ms": 1900,
    },
    {
        "model_id": 3, "name": "research-long", "is_enabled": True, "is_verified": True,
        "provider_enabled": True, "provider_healthy": True,
        "capabilities": ["chat", "tools", "vision", "research", "reasoning"], "context_window": 1_000_000,
        "supports_tools": True, "input_cost_per_1m": 1.20, "output_cost_per_1m": 4.80,
        "bench": {"research": 0.88, "general": 0.80, "business": 0.82},
        "success_rate": 0.90, "latency_ms": 2400,
    },
    {
        "model_id": 4, "name": "math-reasoner", "is_enabled": True, "is_verified": True,
        "provider_enabled": True, "provider_healthy": True,
        "capabilities": ["chat", "structured_output", "math", "reasoning"], "context_window": 128_000,
        "supports_tools": False, "input_cost_per_1m": 1.50, "output_cost_per_1m": 6.00,
        "bench": {"math": 0.95, "general": 0.78}, "success_rate": 0.92, "latency_ms": 1500,
    },
    {
        "model_id": 5, "name": "writer", "is_enabled": True, "is_verified": True,
        "provider_enabled": True, "provider_healthy": True,
        "capabilities": ["chat", "writing"], "context_window": 64_000, "supports_tools": False,
        "input_cost_per_1m": 0.40, "output_cost_per_1m": 1.60,
        "bench": {"writing": 0.90, "general": 0.72}, "success_rate": 0.85, "latency_ms": 900,
    },
]

TASKS = [
    ("Translate 'good morning' to German", "BALANCED"),
    ("Fix this Python traceback: KeyError 'user_id' in the billing handler", "MAX_QUALITY"),
    ("Produce a business report on the EU plant-based bakery market with current sources", "BALANCED"),
    ("Integrate (x^2 + 3x) / x with respect to x", "BALANCED"),
    ("Write a friendly launch announcement for our bakery, 120 words max", "MAX_EFFICIENCY"),
    ("Build a responsive website with a contact form and deploy instructions", "BALANCED"),
]


def main() -> int:
    analyzer = TaskAnalyzer()
    router = ModelRouter()
    out = []
    for prompt, policy in TASKS:
        analysis = analyzer.analyze(prompt, {"budget_usd": 0.50})
        profile = analysis.model_dump() if hasattr(analysis, "model_dump") else dict(analysis)
        decision = router.route(profile, [], policy, 0.50, CANDIDATES)
        d = decision.model_dump() if hasattr(decision, "model_dump") else dict(decision)
        receipt = d.get("receipt") or {}
        chosen = d.get("selected_model_id") or d.get("model_id")
        out.append(
            {
                "prompt": prompt,
                "policy": policy,
                "domain": getattr(analysis, "primary_domain", None),
                "complexity": getattr(analysis, "complexity", None),
                "strategy": receipt.get("strategy") or d.get("strategy"),
                "selected": chosen,
                "why": (receipt.get("explanation") or d.get("explanation_human_readable", ""))[:220],
                "estimated_cost": d.get("estimated_cost"),
                "rejected": [
                    r.get("model_id") if isinstance(r, dict) else getattr(r, "model_id", None)
                    for r in (d.get("rejected") or [])
                ],
            }
        )
    print(json.dumps(out, indent=2))
    distinct = {row["selected"] for row in out}
    print(f"\ndistinct models selected across {len(out)} tasks: {sorted(distinct)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

