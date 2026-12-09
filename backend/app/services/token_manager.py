import base64
from datetime import timedelta, timezone
import logging
import time
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import DomainValidationError
from app.core.security import EncryptionService
from app.core.timezone import utc_now
from app.models.tenant import Tenant
from app.services.hacienda_client import HaciendaApiClient, resolve_mh_base_url

logger = logging.getLogger(__name__)


class HaciendaTokenManager:
    """Gestiona y cachea tokens JWT de Hacienda (23h TTL).

    Jerarquía de caché (100% compatible con Docker+Redis y Vercel Serverless sin Redis):
    1. Redis (si `REDIS_URL` está configurado y `SERVERLESS_MODE=False`).
    2. Memoria local del proceso (rápido para requests calientes).
    3. Base de datos PostgreSQL (`tenants.mh_token_encrypted` cifrado en AES-256-GCM),
       evitando re-autenticaciones ante Hacienda en cada cold start de Vercel.
    """

    _memory_cache: dict[str, tuple[str, float]] = {}

    def __init__(
        self,
        encryption_service: EncryptionService,
        api_client: HaciendaApiClient,
    ) -> None:
        self.encryption_service = encryption_service
        self.api_client = api_client
        self.settings = get_settings()
        self._redis_client = None
        self._redis_checked = False

    def _get_redis(self):
        if self.settings.serverless_mode or not (self.settings.redis_url or "").strip():
            return None
        if not self._redis_checked:
            self._redis_checked = True
            try:
                import redis

                client = redis.Redis.from_url(
                    self.settings.redis_url,
                    decode_responses=True,
                    socket_connect_timeout=1.0,
                    socket_timeout=1.0,
                )
                client.ping()
                self._redis_client = client
            except Exception:
                self._redis_client = None
        return self._redis_client

    def _cache_key(self, tenant_id: uuid.UUID) -> str:
        return f"felsv:mh_token:{tenant_id}"

    def _get_fast_cached_token(self, tenant_id: uuid.UUID) -> str | None:
        key = self._cache_key(tenant_id)
        client = self._get_redis()
        if client is not None:
            try:
                token = client.get(key)
                if token:
                    return str(token)
            except Exception as exc:
                logger.warning("Fallo lectura caché Redis, usando memoria/BD: %s", exc)

        entry = self._memory_cache.get(key)
        if entry and entry[1] > time.time():
            return entry[0]
        self._memory_cache.pop(key, None)
        return None

    def _set_fast_cached_token(self, tenant_id: uuid.UUID, token: str, ttl_seconds: int) -> None:
        key = self._cache_key(tenant_id)
        client = self._get_redis()
        if client is not None:
            try:
                client.setex(key, ttl_seconds, token)
                return
            except Exception as exc:
                logger.warning("Fallo escritura caché Redis, usando memoria/BD: %s", exc)
        self._memory_cache[key] = (token, time.time() + ttl_seconds)

    def invalidate_token(self, tenant_id: uuid.UUID) -> None:
        key = self._cache_key(tenant_id)
        self._memory_cache.pop(key, None)
        client = self._get_redis()
        if client is not None:
            try:
                client.delete(key)
            except Exception:
                pass

    async def invalidate_token_async(self, db: AsyncSession, tenant_id: uuid.UUID) -> None:
        """Invalida caché en Redis/memoria y limpia también el token persistido en PostgreSQL."""
        self.invalidate_token(tenant_id)
        result = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
        tenant = result.scalar_one_or_none()
        if tenant is not None and tenant.mh_token_encrypted is not None:
            tenant.mh_token_encrypted = None
            tenant.mh_token_expires_at = None
            await db.commit()

    async def get_token(
        self, db: AsyncSession, tenant_id: uuid.UUID, *, force_refresh: bool = False
    ) -> str:
        if not force_refresh:
            cached = self._get_fast_cached_token(tenant_id)
            if cached:
                return cached

        result = await db.execute(
            select(Tenant).where(Tenant.id == tenant_id, Tenant.is_active.is_(True))
        )
        tenant = result.scalar_one_or_none()
        if tenant is None:
            raise DomainValidationError(f"Tenant {tenant_id} no encontrado o inactivo.")

        now = utc_now()

        # Verificar caché persistida en PostgreSQL (clave en serverless tras cold start)
        if not force_refresh and tenant.mh_token_encrypted and tenant.mh_token_expires_at:
            exp = tenant.mh_token_expires_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp > now:
                try:
                    raw_enc = base64.b64decode(tenant.mh_token_encrypted)
                    db_token = self.encryption_service.decrypt(raw_enc, tenant.id)
                    remaining = max(60, int((exp - now).total_seconds()))
                    self._set_fast_cached_token(tenant_id, db_token, remaining)
                    return db_token
                except Exception:
                    pass

        # Solicitar token fresco al Ministerio de Hacienda
        api_pwd_bytes = base64.b64decode(tenant.api_password_encrypted)
        api_password = self.encryption_service.decrypt(api_pwd_bytes, tenant.id)
        base_url = resolve_mh_base_url(tenant.ambiente)
        clean_nit = tenant.nit.replace("-", "").strip()

        auth_resp = await self.api_client.authenticate(base_url, clean_nit, api_password)
        if auth_resp.status != "OK" or not auth_resp.token:
            detail = (
                auth_resp.message
                or auth_resp.error
                or auth_resp.descripcion_msg
                or "Error desconocido de autenticación ante Hacienda."
            )
            raise DomainValidationError(
                f"No se pudo obtener token de Hacienda: {detail} (Status: {auth_resp.status})"
            )

        token = auth_resp.token.strip()
        if token.lower().startswith("bearer "):
            token = token[7:].strip()

        ttl = self.settings.mh_token_ttl_seconds
        self._set_fast_cached_token(tenant_id, token, ttl)

        # Persistir token cifrado en PostgreSQL para sobrevivir cold starts en Vercel
        try:
            enc_token = self.encryption_service.encrypt(token, tenant.id)
            tenant.mh_token_encrypted = base64.b64encode(enc_token).decode("ascii")
            tenant.mh_token_expires_at = now + timedelta(seconds=ttl)
            await db.commit()
        except Exception as exc:
            logger.warning("No se pudo persistir caché de token MH en BD: %s", exc)

        return token
