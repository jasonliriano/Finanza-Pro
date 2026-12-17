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

    # CORS vacío por defecto: el despliegue de producción es mismo origen
    # (el backend sirve el SPA compilado, ver Fase 19) y no hace falta CORS.
    # Solo fijar FP_CORS_ORIGINS si el frontend se sirve desde otro origen.
    cors_origins: str = ""
    rate_limit_per_minute: int = 120
    max_upload_bytes: int = 10 * 1024 * 1024

    # Directorio del build del frontend (debe contener index.html). Vacío =
    # autodetección en <repo>/frontend/dist relativo a app/main.py. Si el
    # build existe, el backend lo sirve: /assets montado + fallback SPA.
    static_dir: str = ""

    bootstrap_superadmin_email: str = "superadmin@finanza.pro"
    bootstrap_superadmin_password: str = "ChangeMe!2024"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()