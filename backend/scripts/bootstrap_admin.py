#!/usr/bin/env python
"""Secure admin bootstrap.

Usage:
    cd backend && python scripts/bootstrap_admin.py [--force]

Creates or updates an admin user from ADMIN_EMAIL / ADMIN_PASSWORD env vars.
"""

from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.core.config import settings
from app.db import SessionLocal, init_db
from app.models import Entitlement, Organization, OrganizationMember, Tier, User
from app.core.security import hash_password


def _fail(msg: str, code: int = 1) -> None:
    print(msg, file=sys.stderr)
    raise SystemExit(code)


def main() -> None:
    parser = argparse.ArgumentParser(description="Bootstrap an admin user")
    parser.add_argument("--force", action="store_true", help="Allow overwriting an existing admin")
    args = parser.parse_args()

    email = os.getenv("ADMIN_EMAIL", "").strip()
    password = os.getenv("ADMIN_PASSWORD", "")

    if settings.is_production and not password:
        _fail("ADMIN_PASSWORD is required in production", 1)

    if not email or not password:
        _fail("ADMIN_EMAIL and ADMIN_PASSWORD must be set", 1)

    if len(password) < 12:
        _fail("Refused: password must be at least 12 characters", 1)

    init_db()
    db = SessionLocal()
    try:
        existing_admins = db.query(User).filter(User.is_admin.is_(True)).all()
        user = db.query(User).filter(User.email == email).first()

        if user is None:
            if existing_admins and not args.force:
                _fail("Refused: an admin already exists (use --force)", 1)
            # create org
            org = Organization(name=email.split("@")[0] or "admin", slug=None, is_active=True)
            # slug uniqueness
            base = f"org-{(email.split('@')[0] or 'admin')}".lower().replace(" ", "-")[:64]
            slug = base
            i = 1
            while db.query(Organization).filter(Organization.slug == slug).first():
                slug = f"{base}-{i}"
                i += 1
            org.slug = slug
            db.add(org)
            db.flush()
            org.owner_id = None
            user = User(
                email=email,
                hashed_password=hash_password(password),
                full_name="Admin",
                organization_id=org.id,
                is_active=True,
                is_admin=True,
            )
            db.add(user)
            db.flush()
            org.owner_id = user.id
            db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="admin"))
            db.add(
                Entitlement(
                    organization_id=org.id,
                    user_id=user.id,
                    tier=Tier.ULTRA,
                    allowed_modes=["SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI", "AUTO"],
                    limits={},
                )
            )
            db.commit()
            db.refresh(user)
        else:
            # Existing user (possibly already admin)
            if not user.is_admin:
                if existing_admins and not args.force:
                    _fail("Refused: an admin already exists (use --force)", 1)
                user.is_admin = True
            user.hashed_password = hash_password(password)
            user.is_active = True
            db.commit()
            db.refresh(user)

        print(user.id)
    finally:
        db.close()


if __name__ == "__main__":
    main()
