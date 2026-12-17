"""Configuración central vía variables de entorno (pydantic-settings)."""
from __future__ import annotations

from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Valores de ejemplo de .env.example: NO son seguros para producción. El
# validador de abajo hace fail-fast si se despliega en production con ellos
# (Fase 23 / P0.1). Generar secretos reales:
#   python3 -c "import secrets; print(secrets.token_urlsafe(48))"
DEFAULT_SECRET_KEY = "change-me-in-production"
# Contraseña de bootstrap por defecto (Fase 24). Débil a propósito: el
# validador de production exige override vía FP_BOOTSTRAP_SUPERADMIN_PASSWORD.
DEFAULT_BOOTSTRAP_PASSWORD = "mikejason1118"
DEFAULT_BOOTSTRAP_SUPERADMIN_EMAIL = "jasonliriano11@gmail.com"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FP_", env_file=".env", extra="ignore")

    app_name: str = "Finanza Pro"
    environment: str = "development"
    secret_key: str = DEFAULT_SECRET_KEY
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
    # Fotos de garantía por solicitud/subida (Fase 25).
    max_collateral_images: int = 6

    # Fase 25: directorio de archivos subidos (logo de empresa, imágenes de
    # garantías), con scope por empresa en subdirectorios. Ruta relativa al
    # CWD del proceso (en dev: backend/). Fijar FP_UPLOAD_DIR en producción
    # y montar un volumen persistente (ver docker-compose.yml).
    upload_dir: str = "./uploads"

    # P0.3 (Fase 23): el rate limiting usa request.client.host (IP del peer)
    # salvo que esto esté activo, en cuyo caso se confía en la primera IP de
    # X-Forwarded-For (solo detrás de un proxy inverso de confianza).
    trust_x_forwarded_for: bool = False

    # Directorio del build del frontend (debe contener index.html). Vacío =
    # autodetección en <repo>/frontend/dist relativo a app/main.py. Si el
    # build existe, el backend lo sirve: /assets montado + fallback SPA.
    static_dir: str = ""

    bootstrap_superadmin_email: str = DEFAULT_BOOTSTRAP_SUPERADMIN_EMAIL
    bootstrap_superadmin_password: str = DEFAULT_BOOTSTRAP_PASSWORD

    @model_validator(mode="after")
    def _fail_fast_insecure_production(self) -> "Settings":
        """P0.1 (Fase 23): producción con secretos de ejemplo → arrancar fallando.

        Un despliegue con FP_ENVIRONMENT=production y secretos por defecto
        (secret_key de ejemplo o contraseña de bootstrap conocida) es una
        instalación vulnerable: se prefiere un fallo ruidoso al arranque que
        un silencio inseguro.
        """
        if self.environment != "production":
            return self
        problems = []
        if not self.secret_key or self.secret_key == DEFAULT_SECRET_KEY:
            problems.append(
                "FP_SECRET_KEY no está fijado (o usa el valor de ejemplo). "
                "Genere uno con: python3 -c \"import secrets; "
                "print(secrets.token_urlsafe(48))\"")
        if self.bootstrap_superadmin_password == DEFAULT_BOOTSTRAP_PASSWORD:
            problems.append(
                "FP_BOOTSTRAP_SUPERADMIN_PASSWORD usa la contraseña de "
                "ejemplo conocida; fije una contraseña fuerte y única")
        if problems:
            raise ValueError(
                "Configuración insegura en production: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()