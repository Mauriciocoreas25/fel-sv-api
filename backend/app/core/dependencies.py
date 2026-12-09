import hmac
import uuid
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.security import hash_api_key
from app.models.tenant import Tenant


async def require_admin_auth(
    x_internal_secret: Annotated[str | None, Header(alias="X-Internal-Service-Secret")] = None,
) -> None:
    """Protege endpoints administrativos (/api/Tenants) con comparación en tiempo constante."""
    settings = get_settings()
    if not x_internal_secret or not hmac.compare_digest(
        x_internal_secret, settings.internal_service_secret
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autenticación administrativa requerida (X-Internal-Service-Secret inválido o ausente).",
        )


async def get_tenant_id(
    x_tenant_id: Annotated[str | None, Header(alias="X-Tenant-Id")] = None,
) -> uuid.UUID:
    """Resuelve y valida el identificador de inquilino enviado en `X-Tenant-Id`."""
    if not x_tenant_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El encabezado X-Tenant-Id es obligatorio.",
        )
    try:
        return uuid.UUID(x_tenant_id.strip())
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El encabezado X-Tenant-Id debe ser un UUID válido.",
        ) from exc


async def get_active_tenant(
    tenant_id: Annotated[uuid.UUID, Depends(get_tenant_id)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
    x_internal_secret: Annotated[str | None, Header(alias="X-Internal-Service-Secret")] = None,
) -> Tenant:
    """Obtiene el Tenant activo y valida API Key / secreto interno con tiempo constante."""
    result = await db.execute(
        select(Tenant).where(Tenant.id == tenant_id, Tenant.is_active.is_(True))
    )
    tenant = result.scalar_one_or_none()
    if tenant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tenant {tenant_id} no encontrado o inactivo.",
        )

    settings = get_settings()
    if settings.require_api_key:
        is_internal = bool(
            x_internal_secret
            and hmac.compare_digest(x_internal_secret, settings.internal_service_secret)
        )
        if not is_internal:
            if (
                not x_api_key
                or not tenant.api_key_hash
                or not hmac.compare_digest(hash_api_key(x_api_key), tenant.api_key_hash)
            ):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="X-API-Key inválida o ausente para el inquilino solicitado.",
                )

    return tenant
