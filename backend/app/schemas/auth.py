from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6)
    full_name: str | None = None
    organization_id: int | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str | None = None
    is_active: bool = True
    is_admin: bool = False
    # Migration 0007 adds users.is_verified. Verification does not block login.
    # The dev-only raw token is exposed solely when ALLOW_DEV_DEFAULTS is set.
    is_verified: bool = False
    verification_token: str | None = None


# ---------------------------------------------------------------------------
# Email verification / password reset / session management
# ---------------------------------------------------------------------------
class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=1)


class PasswordResetRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=1)
    new_password: str = Field(min_length=6, max_length=256)


class SessionRead(BaseModel):
    id: int
    session_id: str
    user_agent: str | None = None
    ip: str | None = None
    created_at: datetime | None = None
    last_seen_at: datetime | None = None
    revoked_at: datetime | None = None


# ---------------------------------------------------------------------------
# API key management (cookie/Bearer session only, never on /api/v1)
# ---------------------------------------------------------------------------
class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    scopes: list[str] | None = None


class ApiKeyPublic(BaseModel):
    id: int
    name: str
    key_prefix: str
    scopes: list[str]
    is_active: bool = True
    last_used_at: datetime | None = None
    created_at: datetime | None = None
    revoked_at: datetime | None = None


class ApiKeyCreated(ApiKeyPublic):
    """Returned only at creation/rotation - ``secret`` is shown once."""

    secret: str


# ---------------------------------------------------------------------------
# External v1 execution payload
# ---------------------------------------------------------------------------
class V1ExecutionCreate(BaseModel):
    prompt: str = Field(min_length=1, max_length=20000)
    mode: str = Field(default="SINGLE", max_length=50)
    strategy: str | None = Field(default=None, max_length=100)
    budget: float | None = Field(default=None, ge=0)
