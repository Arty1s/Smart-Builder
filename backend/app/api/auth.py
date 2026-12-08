from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.deps import get_db, get_current_user
from app.core.security import create_access_token, hash_password, verify_password
from app.models import Entitlement, Organization, OrganizationMember, Tier, User
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserRead

router = APIRouter(prefix="/auth", tags=["auth"])


def _make_org(db: Session, name: str, owner_id: int | None = None):
    from app.models import Organization

    slug = f"org-{name}".lower().replace(" ", "-")[:64]
    # ensure uniqueness
    base = slug
    i = 1
    while db.query(Organization).filter(Organization.slug == slug).first():
        slug = f"{base}-{i}"
        i += 1
    org = Organization(name=name, slug=slug, owner_id=owner_id, is_active=True)
    db.add(org)
    db.flush()
    return org


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    existing = db.query(User).filter(User.email == payload.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    org = None
    if payload.organization_id is not None:
        org = db.query(Organization).filter(Organization.id == payload.organization_id).first()
    if org is None:
        org = _make_org(db, payload.email.split("@")[0] or "user")

    user = User(
        email=payload.email,
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name,
        organization_id=org.id,
        is_active=True,
        is_admin=False,
    )
    db.add(user)
    db.flush()

    if org.owner_id is None:
        org.owner_id = user.id

    # membership
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="member"))

    # default entitlement BASIC
    db.add(
        Entitlement(
            organization_id=org.id,
            user_id=user.id,
            tier=Tier.BASIC,
            allowed_modes=["SINGLE"],
            limits={},
        )
    )
    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email).first()
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Inactive user")
    token = create_access_token(user.id, extra={"org": user.organization_id, "admin": user.is_admin})
    return TokenResponse(access_token=token)


@router.get("/me", response_model=UserRead)
def me(current_user=Depends(get_current_user)):
    return current_user
