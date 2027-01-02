"""Environment configuration with production fail-fast validation.

Security contract (PHASE2_CONTRACT.md decisions 3 & 4):

* ``ENV=production`` (or the legacy ``APP_ENV=production``) requires an explicit,
  high-entropy ``JWT_SECRET`` (>= 32 chars, no placeholder values), a valid
  Fernet ``CREDENTIALS_KEY``, and an explicit ``CORS_ORIGINS`` allowlist.
  Invalid production configuration raises ``ValueError`` at import/startup time
  instead of silently falling back to development defaults.
* Development keeps the sqlite / permissive-CORS defaults so local tests and
  the MVP workflow keep working without additional setup.
* Cookie transport names, rate limits and CSRF switches live here so routers
  and dependencies share a single source of truth.
"""
from __future__ import annotations

import os
from urllib.parse import urlparse

from cryptography.fernet import Fernet
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Substrings that must never be accepted as production secrets.
PLACEHOLDER_MARKERS = (
    "change-me",
    "changeme",
    "change_me",
    "replace-me",
    "replace_me",
    "placeholder",
    "dev-secret",
    "test-secret",
    "example",
    "your-",
    "generate-a-fernet-key",
    "insecure",
)


def is_placeholder_secret(value: str | None) -> bool:
    """True for known template/placeholder secret values (case-insensitive)."""
    if not value:
        return True
    lowered = value.strip().lower()
    return any(marker in lowered for marker in PLACEHOLDER_MARKERS)


def is_valid_fernet_key(value: str | None) -> bool:
    """True only for keys the cryptography Fernet implementation accepts."""
    if not value:
        return False
    try:
        Fernet(value.encode("utf-8"))
        return True
    except Exception:
        return False


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    APP_NAME: str = "AI Orchestration Platform"
    # ENV is the canonical switch; APP_ENV is kept as a backwards-compatible alias.
    ENV: str | None = None
    APP_ENV: str = "dev"
    DEBUG: bool = False

    # Explicit opt-in that permits placeholder/dev secrets. Defaults to False so
    # that placeholder secrets fail fast in every environment unless explicitly
    # allowed.
    ALLOW_DEV_DEFAULTS: bool = False
    # Local owner convenience: sign in automatically as this user when no
    # credentials are present. Ignored in production and requires
    # ALLOW_DEV_DEFAULTS=true. Never set this in a shared deployment.
    DEV_AUTOLOGIN_EMAIL: str | None = None
    DEV_AUTOLOGIN_ENABLED: bool = False
    # Allow provider base URLs to target private/loopback hosts (SSRF). Default
    # deny.
    ALLOW_PRIVATE_PROVIDERS: bool = False

    DATABASE_URL: str = "sqlite:///./data/app.db"
    REDIS_URL: str = "redis://localhost:6379/0"

    JWT_SECRET: str = "dev-secret-change-me-in-production"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    CREDENTIALS_KEY: str = "t7XE1fKUhd70eoUdZcDNA-fK9FPbgowRRydwqR_FIPU="

    OPENCODE_BASE_URL: str = "https://api.opencode.example"

    # Outgoing email (read by app.services.email; os.environ still wins).
    RESEND_API_KEY: str = ""
    RESEND_FROM: str = ""
    RESEND_REPLY_TO: str = ""
    RESEND_API_URL: str = ""
    EMAIL_FROM: str = ""
    EMAIL_REPLY_TO: str = ""
    EMAIL_SMTP_HOST: str = ""
    EMAIL_SMTP_PORT: str = ""
    EMAIL_SMTP_USER: str = ""
    EMAIL_SMTP_PASS: str = ""
    EMAIL_SMTP_FROM: str = ""
    EMAIL_SMTP_STARTTLS: str = ""
    SMTP_HOST: str = ""
    SMTP_PORT: str = ""
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""
    SMTP_STARTTLS: str = ""
    EMAIL_DEV_TOKENS_ENABLED: str = ""
    EMAIL_DEV_TOKENS_IN_RESPONSE: str = ""
    FRONTEND_URL: str = ""

    CORS_ORIGINS: str = "*"
    # General API limiter. RATE_LIMIT_PER_MIN is the preferred new name;
    # RATE_LIMIT_PER_MINUTE remains for backwards compatibility.
    RATE_LIMIT_PER_MIN: int | None = None
    RATE_LIMIT_PER_MINUTE: int = 120
    # Failed-login attempts per (client IP, email) per minute. 0 disables it.
    LOGIN_RATE_LIMIT_PER_MIN: int = 10

    # Refresh token / cookie transport settings.
    REFRESH_TOKEN_TTL_DAYS: int = 30
    ACCESS_TOKEN_COOKIE: str = "access_token"
    REFRESH_TOKEN_COOKIE: str = "refresh_token"
    CSRF_COOKIE: str = "csrf_token"
    CSRF_HEADER: str = "X-CSRF-Token"
    CSRF_ENABLED: bool = True
    COOKIE_SAMESITE: str = "lax"
    # None => secure cookies in production only (test clients use plain http).
    COOKIE_SECURE: bool | None = None
    # None => cookie auth active in production, off in dev (legacy Bearer-first
    # tests/clients). Set explicitly to true in dev when testing browser flows.
    COOKIE_AUTH_ENABLED: bool | None = None

    # Tenant rule: admin reads are org-scoped unless this flag is explicitly on.
    ADMIN_CROSS_ORG_ACCESS: bool = False

    # Platform owner analytics (/admin/analytics). Comma-separated emails; when
    # set, only these admins can open the platform-wide dashboard. Empty means
    # every is_admin user can.
    PLATFORM_ADMIN_EMAILS: str = ""
    # EUR -> USD rate used to compare subscription revenue (EUR) with costs (USD).
    ANALYTICS_EUR_USD_RATE: float = 1.08
    # Background check of OpenCode limits, balance and key (internal alerts).
    OPENCODE_MONITOR_ENABLED: bool = True
    OPENCODE_MONITOR_INTERVAL_S: int = 300
    # Share of a limit (0-1) at which a warning is raised.
    OPENCODE_ALERT_THRESHOLD: float = 0.8

    WORKER_RECOVERY: bool = True

    # Phase 2 adaptive dispatch (additive settings). Defaults preserve the
    # pre-adaptive behaviour of the settings object; the values used by the
    # dispatch path are read from the environment at call time (see helpers
    # below) so tests/operators can override them without re-importing.
    SKEPT_ADAPTIVE_ENABLED: bool = True
    SKEPT_REQUIRE_APPROVAL_ON_COST_INCREASE_PCT: float = 10.0
    SKEPT_MAX_ADAPTIVE_REVISIONS: int = 3

    @field_validator("COOKIE_SECURE", "COOKIE_AUTH_ENABLED", mode="before")
    @classmethod
    def _empty_optional_bool(cls, value):
        # Treat a blank env assignment ("COOKIE_SECURE=") as unset/auto.
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return value

    @property
    def environment(self) -> str:
        return str(self.ENV or self.APP_ENV or "dev").strip().lower()

    @property
    def is_production(self) -> bool:
        return self.environment in {"production", "prod"}

    @property
    def rate_limit_per_min(self) -> int:
        value = self.RATE_LIMIT_PER_MIN
        if value is None:
            value = self.RATE_LIMIT_PER_MINUTE
        return max(0, int(value))

    @property
    def login_rate_limit_per_min(self) -> int:
        return max(0, int(self.LOGIN_RATE_LIMIT_PER_MIN))

    @property
    def cookie_secure(self) -> bool:
        if self.COOKIE_SECURE is not None:
            return bool(self.COOKIE_SECURE)
        return self.is_production

    @property
    def cookie_auth_enabled(self) -> bool:
        if self.COOKIE_AUTH_ENABLED is not None:
            return bool(self.COOKIE_AUTH_ENABLED)
        return self.is_production

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in (self.CORS_ORIGINS or "").split(",") if origin.strip()]

    @model_validator(mode="after")
    def _fail_fast_in_production(self):
        # Fail-fast for placeholder secrets in ALL environments unless an explicit
        # dev opt-in (ALLOW_DEV_DEFAULTS=true) is set. Production additionally
        # enforces CORS/CSRF requirements.
        if not (self.ALLOW_DEV_DEFAULTS and not self.is_production):
            problems: list[str] = []
            if is_placeholder_secret(self.JWT_SECRET) or len(self.JWT_SECRET) < 32:
                problems.append("JWT_SECRET must be a non-placeholder secret of at least 32 characters")
            if not is_valid_fernet_key(self.CREDENTIALS_KEY) or is_placeholder_secret(self.CREDENTIALS_KEY):
                problems.append("CREDENTIALS_KEY must be a valid, generated Fernet key")
            if problems:
                raise ValueError("Invalid configuration: " + "; ".join(problems))

        if not self.is_production:
            return self

        problems = []
        origins = self.cors_origins_list
        if not origins or "*" in origins:
            problems.append("CORS_ORIGINS must be an explicit allowlist (no '*')")
        else:
            for origin in origins:
                parsed = urlparse(origin)
                if parsed.scheme not in ("http", "https") or not parsed.netloc:
                    problems.append(f"CORS_ORIGINS contains an invalid origin: {origin!r}")
        if self.CSRF_ENABLED is False:
            problems.append("CSRF_ENABLED must be true in production when cookie auth is available")
        if problems:
            raise ValueError("Invalid production configuration: " + "; ".join(problems))
        return self


settings = Settings()


# ---------------------------------------------------------------------------
# Phase 2 adaptive dispatch settings — resolved at call time.
# ---------------------------------------------------------------------------


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return bool(default)
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return float(default)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return float(default)
    return value if value == value and value not in (float("inf"), float("-inf")) else float(default)


def _env_int(name: str, default: int) -> int:
    return int(_env_float(name, float(default)))


def skept_adaptive_enabled() -> bool:
    """True when adaptive re-planning is enabled for dispatch (call time)."""
    return _env_bool("SKEPT_ADAPTIVE_ENABLED", settings.SKEPT_ADAPTIVE_ENABLED)


def skept_require_approval_on_cost_increase_pct() -> float:
    """Cost-increase percentage that forces approval on an adaptive revision."""
    return max(
        0.0,
        _env_float(
            "SKEPT_REQUIRE_APPROVAL_ON_COST_INCREASE_PCT",
            settings.SKEPT_REQUIRE_APPROVAL_ON_COST_INCREASE_PCT,
        ),
    )


def skept_max_adaptive_revisions() -> int:
    """Maximum number of bounded adaptive revisions per execution."""
    return max(0, _env_int("SKEPT_MAX_ADAPTIVE_REVISIONS", settings.SKEPT_MAX_ADAPTIVE_REVISIONS))


# Install global log redaction (Authorization / Set-Cookie / token values) once,
# irrespective of when the application calls logging.basicConfig(). main.py
# ownership is unchanged; this has no side effects on request handling.
from app.core.logging_config import install_log_redaction  # noqa: E402

install_log_redaction()
