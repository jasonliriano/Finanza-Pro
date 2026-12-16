"""Configuración central vía variables de entorno (pydantic-settings)."""
from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FP_", env_file=".env", extra="ignore")

    app_name: str = "Finanza Pro"
    environment: str = "development"
    secret_key: str = "change-me-in-production"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 14
    jwt_algorithm: str = "HS256"

    # SQLite por defecto (dev); PostgreSQL en producción vía DATABASE_URL.
    database_url: str = "sqlite:///./finanza.db"
    echo_sql: bool = False

    cors_origins: str = "*"
    rate_limit_per_minute: int = 120
    max_upload_bytes: int = 10 * 1024 * 1024

    bootstrap_superadmin_email: str = "superadmin@finanza.pro"
    bootstrap_superadmin_password: str = "ChangeMe!2024"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()