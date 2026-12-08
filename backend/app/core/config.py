from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    APP_NAME: str = "AI Orchestration Platform"
    APP_ENV: str = "dev"
    DEBUG: bool = False

    DATABASE_URL: str = "sqlite:///./data/app.db"
    REDIS_URL: str = "redis://localhost:6379/0"

    JWT_SECRET: str = "dev-secret-change-me-in-production"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440

    CREDENTIALS_KEY: str = "t7XE1fKUhd70eoUdZcDNA-fK9FPbgowRRydwqR_FIPU="

    OPENCODE_BASE_URL: str = "https://api.opencode.example"

    CORS_ORIGINS: str = "*"
    RATE_LIMIT_PER_MINUTE: int = 120

    WORKER_RECOVERY: bool = True


settings = Settings()
