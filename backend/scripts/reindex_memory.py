"""Reindex project-memory embeddings with the active embedding provider.

Usage:
    python backend/scripts/reindex_memory.py --org-id 12 [--provider local]
    python backend/scripts/reindex_memory.py --all [--provider openai]

Refuses to run without exactly one of ``--org-id`` / ``--all`` (explicit
flag required). Only chunks whose stored ``embedding_version`` differs from
the provider version (or whose embedding is missing) are rewritten, so
reruns are no-ops (idempotent). Prints per-org counts.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import SessionLocal  # noqa: E402
from app.services import retrieval as R  # noqa: E402
from app.services.embeddings_providers import get_embedding_provider  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reindex memory embeddings.")
    parser.add_argument("--org-id", type=int, default=None)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--provider", type=str, default=None)
    parser.add_argument("--batch", type=int, default=64)
    args = parser.parse_args(argv)

    if bool(args.org_id) == bool(args.all):
        print("error: pass exactly one of --org-id <id> or --all", file=sys.stderr)
        return 2
    try:
        provider = get_embedding_provider(args.provider) if args.provider else get_embedding_provider()
    except ValueError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2

    label = getattr(provider, "label", provider.version)
    db = SessionLocal()
    try:
        if args.all:
            org_ids = sorted(
                r[0]
                for r in db.query(R.MemoryChunk.organization_id)
                .filter(R.MemoryChunk.organization_id.is_not(None))
                .distinct()
                .all()
            )
        else:
            org_ids = [int(args.org_id)]
        if not org_ids:
            print("provider=%s nothing to reindex (no orgs)" % label)
            return 0
        total = 0
        for org_id in org_ids:
            report = R.reindex_org(db, org_id, provider=provider, batch=args.batch)
            total += report["reindexed"]
            print(
                "org=%s provider=%s total=%d reindexed=%d"
                % (org_id, label, report["total"], report["reindexed"])
            )
        print("done provider=%s orgs=%d reindexed=%d" % (label, len(org_ids), total))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
