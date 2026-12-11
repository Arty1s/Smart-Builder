"""Retrieval quality eval: 10 labeled query -> expected-document pairs.

Measures precision@k / recall@k / MRR with the active embedding provider,
including terminology-variance pairs (e.g. "money back" -> refund policy,
"hiring" -> recruitment). Prints the provider label and a PASS/FAIL line
against the recall@5 >= 0.7 bar. This is measurement, not a proof of
perfection: the verdict line reports what was observed.

Usage:
    python backend/scripts/eval_retrieval.py [--provider local] [--k 5]
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("JWT_SECRET", "eval-secret")
os.environ.setdefault("CREDENTIALS_KEY", "t7XE1fKUhd70eoUdZcDNA-fK9FPbgowRRydwqR_FIPU=")
os.environ.setdefault("ALLOW_DEV_DEFAULTS", "true")

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.models import Base  # noqa: E402
from app.services import retrieval as R  # noqa: E402
from app.services.embeddings_providers import get_embedding_provider  # noqa: E402

DOCS: dict[str, str] = {
    "refund-policy": (
        "Our refund policy lets customers request a reimbursement within thirty "
        "days of purchase. Repayments go back to the original payment method."
    ),
    "recruitment": (
        "The recruitment pipeline covers sourcing, interviews, and offers for "
        "engineering roles. Recruiters coordinate every stage of the process."
    ),
    "time-off": (
        "Employees receive twenty days of paid time off per year. Submit PTO "
        "requests at least two weeks in advance."
    ),
    "compensation": (
        "Compensation bands are reviewed annually against market data and "
        "performance. Pay equity audits run every quarter."
    ),
    "remote-work": (
        "Our remote work policy allows telecommuting up to three days per week. "
        "A home office stipend is provided for equipment."
    ),
    "devices": (
        "New computers are provisioned by IT during the first week. Device "
        "replacements follow the hardware refresh cycle."
    ),
    "meetings": (
        "The weekly team sync covers blockers and priorities. Standup notes are "
        "posted in the project channel afterwards."
    ),
    "deploys": (
        "The deployment pipeline runs automated tests before each release. "
        "Rollouts to production happen every Thursday morning."
    ),
    "bugs": (
        "Report defects through the issue tracker with reproduction steps. "
        "Bug triage happens every Monday morning."
    ),
    "onboarding": (
        "The onboarding checklist guides new joiners through their first month. "
        "Orientation sessions run every Monday afternoon."
    ),
}

# (query, expected document name) -- several use different words than the doc.
EVAL_PAIRS: list[tuple[str, str]] = [
    ("can I get my money back?", "refund-policy"),
    ("how does hiring work for engineers?", "recruitment"),
    ("how many vacation days do I get?", "time-off"),
    ("what is the salary range for my level?", "compensation"),
    ("can I work from home?", "remote-work"),
    ("how do I get a laptop for work?", "devices"),
    ("when is the team meeting?", "meetings"),
    ("how do I ship code to production?", "deploys"),
    ("where do I report an error I found?", "bugs"),
    ("is there an induction guide for new hires?", "onboarding"),
]

RECALL_AT_5_BAR = 0.7


def evaluate(provider_name: str | None = None, k: int = 5) -> dict:
    provider = get_embedding_provider(provider_name) if provider_name else get_embedding_provider()
    label = getattr(provider, "label", provider.version)
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        for name, text in DOCS.items():
            R.index_document(session, 1, None, None, name, text, provider=provider)
        per_query: list[dict] = []
        for query, expected in EVAL_PAIRS:
            hits = R.search(session, query, 1, k=10, min_score=0.0, provider=provider)
            ranked = [h["name"] for h in hits]
            rank = ranked.index(expected) + 1 if expected in ranked else None
            per_query.append({"query": query, "expected": expected, "rank": rank, "top": ranked[:3]})
        mrr = sum(1.0 / q["rank"] for q in per_query if q["rank"]) / len(per_query)
        recall_at_k = sum(1 for q in per_query if q["rank"] and q["rank"] <= k) / len(per_query)
        precision_at_k = recall_at_k / k
        return {
            "provider": label,
            "k": k,
            "n": len(per_query),
            "per_query": per_query,
            "mrr": mrr,
            "recall_at_k": recall_at_k,
            "precision_at_k": precision_at_k,
            "pass": recall_at_k >= RECALL_AT_5_BAR,
        }
    finally:
        session.close()
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate retrieval quality.")
    parser.add_argument("--provider", type=str, default=None)
    parser.add_argument("--k", type=int, default=5)
    args = parser.parse_args(argv)
    try:
        report = evaluate(args.provider, k=args.k)
    except ValueError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    print("provider=%s n=%d k=%d" % (report["provider"], report["n"], report["k"]))
    for q in report["per_query"]:
        print("rank=%s expected=%s query=%r top=%s" % (q["rank"], q["expected"], q["query"], q["top"]))
    print(
        "precision@%d=%.3f recall@%d=%.3f MRR=%.3f"
        % (report["k"], report["precision_at_k"], report["k"], report["recall_at_k"], report["mrr"])
    )
    verdict = "PASS" if report["pass"] else "FAIL"
    print("%s recall@%d=%.3f (bar %.2f)" % (verdict, report["k"], report["recall_at_k"], RECALL_AT_5_BAR))
    return 0  # measurement only; the verdict line carries the outcome


if __name__ == "__main__":
    raise SystemExit(main())
