from functools import lru_cache
from typing import List

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuración centralizada de la API FastAPI FEL-SV (soporta modo Docker/Celery y Vercel/Supabase)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "FEL-SV API (Facturación Electrónica El Salvador)"
    app_version: str = "2.1.0"
    environment: str = "development"

    # Modo Serverless (true en Vercel: usa NullPool, caché de token en BD y procesamiento sin Celery/Redis)
    serverless_mode: bool = False
    # Esquema PostgreSQL dedicado (ej. "felsv" para compartir la misma BD Supabase con un POS sin mezclar tablas)
    db_schema: str | None = None
    # Secreto para proteger el endpoint cron /api/Contingency/process en despliegues serverless
    cron_secret: str = "change-me-cron-secret"
    contingency_batch_limit: int = 10

    # PostgreSQL (async para FastAPI, sync para Celery/Alembic)
    database_url: str = (
        "postgresql+asyncpg://felsv_user:felsv_password@localhost:5432/felsv_core"
    )
    sync_database_url: str = (
        "postgresql+psycopg://felsv_user:felsv_password@localhost:5432/felsv_core"
    )

    # Redis & Celery (opcionales cuando serverless_mode=True)
    redis_url: str = ""
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    # Criptografía AES-256-GCM (32 bytes = 64 hex chars)
    master_encryption_key: str = (
        "2E3F4A5B6C7D8E9F0A1B2C3D4E5F6A7B8C9D0E1F2A3B4C5D6E7F8A9B0C1D2E3F"
    )

    # Firmador externo opcional (microservicio Java MH)
    firmador_url: str = "http://localhost:8113/firmardocumento/"
    firmador_enabled: bool = False

    # Seguridad API Keys (desactivado por defecto para compatibilidad 100% POS actual)
    require_api_key: bool = False
    internal_service_secret: str = "change-me-internal-secret-for-django"

    # Hacienda URLs oficiales
    mh_sandbox_url: str = "https://apitest.dtes.mh.gob.sv"
    mh_production_url: str = "https://api.dtes.mh.gob.sv"
    mh_http_timeout_seconds: float = 20.0
    mh_token_ttl_seconds: int = 23 * 3600  # 23 horas (MH expira a las 24h)

    # CORS
    cors_origins: str = "http://localhost:8080,http://127.0.0.1:8080"

    # Entrega Legal al Receptor (Normativa DTE 2.0 Sección 11: Correo JSON+PDF y Enlace Público HMAC)
    email_enabled: bool = False
    email_provider: str = "none"  # none | resend | smtp
    email_from: str = "facturacion@tudominio.sv"
    email_from_name: str = "Facturación Electrónica FEL-SV"
    resend_api_key: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    public_base_url: str = ""  # Ej. https://mi-api.vercel.app (para enlaces de autogestión)

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def normalized_async_database_url(self) -> str:
        """Permite pegar directamente la URL estándar de Supabase (`postgresql://...`) y la adapta a asyncpg."""
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            return "postgresql+asyncpg://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            return "postgresql+asyncpg://" + url[len("postgresql://") :]
        return url

    @field_validator("db_schema")
    @classmethod
    def normalize_schema(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("master_encryption_key")
    @classmethod
    def validate_master_key(cls, value: str) -> str:
        raw = bytes.fromhex(value)
        if len(raw) != 32:
            raise ValueError("MASTER_ENCRYPTION_KEY debe tener exactamente 32 bytes (64 hex).")
        return value

    @model_validator(mode="after")
    def validate_production_secrets(self) -> "Settings":
        """Fail-fast: impide arrancar en producción con secretos por defecto del repositorio."""
        if self.environment.strip().lower() == "production":
            if self.master_encryption_key.upper().startswith("2E3F4A5B6C7D8E9F"):
                raise ValueError(
                    "Seguridad: debe configurar una MASTER_ENCRYPTION_KEY aleatoria única en producción."
                )
            if (
                not self.internal_service_secret
                or "change-me" in self.internal_service_secret.lower()
                or len(self.internal_service_secret) < 24
            ):
                raise ValueError(
                    "Seguridad: INTERNAL_SERVICE_SECRET debe tener al menos 24 caracteres y no usar valores por defecto en producción."
                )
            if (
                not self.cron_secret
                or "change-me" in self.cron_secret.lower()
                or len(self.cron_secret) < 24
            ):
                raise ValueError(
                    "Seguridad: CRON_SECRET debe tener al menos 24 caracteres y no usar valores por defecto en producción."
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
