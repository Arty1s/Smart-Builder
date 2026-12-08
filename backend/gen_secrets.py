#!/usr/bin/env python3
"""Generate strong secrets for backend/.env — never commit the output.

Usage:  python backend/gen_secrets.py
Prints a 64-char URL-safe JWT secret (>= 32 required in production) and a
fresh Fernet key. Re-running invalidates existing encrypted provider
credentials and JWTs; rotate deliberately.
"""
from __future__ import annotations

import secrets

from cryptography.fernet import Fernet


def generate_env_block() -> str:
    return "\n".join(
        [
            "# Add to backend/.env (or export in your deployment environment).",
            "# Never commit these values; store them in your secret manager.",
            "ENV=production",
            f"JWT_SECRET={secrets.token_urlsafe(48)}",
            f"CREDENTIALS_KEY={Fernet.generate_key().decode()}",
            "CORS_ORIGINS=https://app.example.com",
            "COOKIE_SECURE=true",
            "CSRF_ENABLED=true",
            "RATE_LIMIT_PER_MIN=120",
            "LOGIN_RATE_LIMIT_PER_MIN=10",
            "REFRESH_TOKEN_TTL_DAYS=30",
        ]
    )


def main() -> None:
    print(generate_env_block())


if __name__ == "__main__":
    main()
