"""Application settings. Everything environment-specific comes from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+psycopg://kobo_app@localhost:5432/kobo"
    # Owner role; only used by Alembic, never by the running application.
    migration_database_url: str | None = None
    redis_url: str = "redis://localhost:6379/0"
    secret_key: SecretStr = SecretStr("development-only-secret-key-change-me-now")
    cors_origins: list[str] = Field(default_factory=list)
    storage_dir: Path = Path("storage")

    access_token_minutes: int = 15
    refresh_token_days: int = 7
    cookie_secure: bool = True
    max_failed_logins: int = 5
    lockout_minutes: int = 15
    login_rate_per_minute: int = 20
    api_rate_per_minute: int = 300

    max_upload_mb: int = 50
    max_uncompressed_mb: int = 500
    max_page_size: int = 100_000
    max_export_rows: int = 500_000
    export_retention_hours: int = 24
    dashboard_cache_seconds: int = 300

    db_pool_size: int = 10
    db_max_overflow: int = 10
    celery_eager: bool = False

    @model_validator(mode="after")
    def _production_guards(self) -> "Settings":
        if self.environment == "production":
            secret = self.secret_key.get_secret_value()
            if len(secret) < 32 or secret.startswith("development-only"):
                raise ValueError("SECRET_KEY must be a random value of 32+ characters in production")
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production")
            if "*" in self.cors_origins:
                raise ValueError("CORS_ORIGINS must not contain * in production")
        return self

    @property
    def uploads_dir(self) -> Path:
        return self.storage_dir / "uploads"

    @property
    def exports_dir(self) -> Path:
        return self.storage_dir / "exports"


@lru_cache
def get_settings() -> Settings:
    return Settings()
