"""cost intelligence tables

Revision ID: 0002_cost_intelligence
Revises: 0001_initial
Create Date: 2026-12-08
"""
from __future__ import annotations

import os
import sys

from alembic import op

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
BACKEND = os.path.join(ROOT, "backend")
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

from backend.app.models import Base

revision = "0002_cost_intelligence"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    for table in (
        "monthly_reports",
        "efficiency_reports",
        "competitor_price_history",
        "competitor_subscriptions",
        "competitor_prices",
    ):
        op.drop_table(table)
