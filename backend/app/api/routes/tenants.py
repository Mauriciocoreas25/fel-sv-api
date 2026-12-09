import base64
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.dependencies import require_admin_auth
from app.core.exceptions import DomainValidationError
from app.core.security import EncryptionService, generate_api_key, hash_api_key
from app.core.timezone import utc_now
from app.models.contingency import EventoContingencia
from app.models.dte import Dte
from app.models.invalidation import EventoInvalidacion
from app.models.tenant import Tenant
from app.schemas.tenant import (
    RegisterTenantRequest,
    TenantResponse,
    UpdateTenantRequest,
)
from app.services.signer import DteSignerService

MAX_CERT_BYTES = 256 * 1024  # 256 KB máximo permitido para certificados digitales

router = APIRouter(
    prefix="/api/Tenants",
    tags=["Tenants (Emisores)"],
    dependencies=[Depends(require_admin_auth)],
)


def _decode_and_validate_certificate(cert_b64: str, cert_password: str) -> bytes:
    """Valida Base64, tamaño máximo (256 KB) y que el contenido sea una llave RSA real (.p12/.pfx o <CertificadoMH>)."""
    try:
        raw_cert_bytes = base64.b64decode(cert_b64, validate=True)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"El certificado no tiene un formato Base64 válido: {exc}",
        ) from exc

    if not raw_cert_bytes or len(raw_cert_bytes) > MAX_CERT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El certificado es inválido o excede el tamaño máximo permitido de 256 KB.",
        )

    try:
        DteSignerService(firmador_enabled=False)._load_private_key(raw_cert_bytes, cert_password)
    except DomainValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Certificado rechazado por validación criptográfica: {exc}",
        ) from exc

    return raw_cert_bytes


def _to_tenant_response(t: Tenant) -> TenantResponse:
    return TenantResponse(
        id=t.id,
        nombre_emisor=t.nombre_emisor,
        nit=t.nit,
        nrc=t.nrc,
        ambiente=t.ambiente,
        canal_comercial=t.canal_comercial,
        is_active=t.is_active,
        has_api_key=bool(t.api_key_hash),
        nombre_responsable=t.nombre_responsable,
        tipo_doc_responsable=t.tipo_doc_responsable,
        numero_doc_responsable=t.numero_doc_responsable,
        tipo_establecimiento=t.tipo_establecimiento,
        cod_estable_mh=t.cod_estable_mh,
        cod_punto_venta_mh=t.cod_punto_venta_mh,
        cod_actividad=t.cod_actividad,
        desc_actividad=t.desc_actividad,
        nombre_comercial=t.nombre_comercial,
        cat_departamento=t.cat_departamento,
        cat_municipio=t.cat_municipio,
        cat_distrito=t.cat_distrito,
        direccion_texto=t.direccion_texto,
        telefono=t.telefono,
        correo=t.correo,
        created_at=t.created_at,
    )


@router.get("", response_model=list[TenantResponse])
async def list_tenants(db: Annotated[AsyncSession, Depends(get_db_session)]):
    result = await db.execute(select(Tenant).order_by(Tenant.created_at.desc()))
    tenants = result.scalars().all()
    return [_to_tenant_response(t) for t in tenants]


@router.get("/{tenant_id}", response_model=TenantResponse)
async def get_tenant(
    tenant_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db_session)],
):
    result = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = result.scalar_one_or_none()
    if tenant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tenant {tenant_id} not found.",
        )
    return _to_tenant_response(tenant)


@router.post("")
async def register_tenant(
    dto: RegisterTenantRequest,
    db: Annotated[AsyncSession, Depends(get_db_session)],
):
    existing = await db.execute(select(Tenant).where(Tenant.nit == dto.nit.strip()))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Ya existe un emisor registrado con el NIT '{dto.nit}'.",
        )

    tenant_id = uuid.uuid4()
    enc = EncryptionService()
    raw_cert_bytes = _decode_and_validate_certificate(
        dto.certificado_pfx_base64, dto.certificado_password
    )
    cert_b64_clean = base64.b64encode(raw_cert_bytes).decode("ascii")
    cert_encrypted = enc.encrypt(cert_b64_clean, tenant_id)
    cert_pwd_encrypted = base64.b64encode(
        enc.encrypt(dto.certificado_password, tenant_id)
    ).decode("ascii")
    api_pwd_encrypted = base64.b64encode(
        enc.encrypt(dto.api_password, tenant_id)
    ).decode("ascii")

    tenant = Tenant(
        id=tenant_id,
        nombre_emisor=dto.nombre_emisor.strip(),
        nit=dto.nit.strip(),
        nrc=dto.nrc.strip(),
        certificado_firma_encrypted=cert_encrypted,
        certificado_password_encrypted=cert_pwd_encrypted,
        api_password_encrypted=api_pwd_encrypted,
        ambiente=dto.ambiente,
        canal_comercial=dto.canal_comercial or "HYBRID",
        is_active=True,
        nombre_responsable=dto.nombre_responsable,
        tipo_doc_responsable=dto.tipo_doc_responsable,
        numero_doc_responsable=dto.numero_doc_responsable,
        tipo_establecimiento=dto.tipo_establecimiento,
        cod_estable_mh=dto.cod_estable_mh,
        cod_punto_venta_mh=dto.cod_punto_venta_mh,
        cod_actividad=dto.cod_actividad,
        desc_actividad=dto.desc_actividad,
        nombre_comercial=dto.nombre_comercial,
        cat_departamento=dto.cat_departamento,
        cat_municipio=dto.cat_municipio,
        cat_distrito=dto.cat_distrito,
        direccion_texto=dto.direccion_texto,
        telefono=dto.telefono,
        correo=dto.correo,
    )
    db.add(tenant)
    await db.commit()

    return {"tenantId": str(tenant.id), "message": "Tenant registered successfully."}


@router.put("/{tenant_id}")
async def update_tenant(
    tenant_id: uuid.UUID,
    dto: UpdateTenantRequest,
    db: Annotated[AsyncSession, Depends(get_db_session)],
):
    result = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = result.scalar_one_or_none()
    if tenant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tenant {tenant_id} not found.",
        )

    tenant.nombre_emisor = dto.nombre_emisor.strip()
    tenant.nit = dto.nit.strip()
    tenant.nrc = dto.nrc.strip()
    tenant.ambiente = dto.ambiente
    if dto.canal_comercial:
        tenant.canal_comercial = dto.canal_comercial
    tenant.nombre_responsable = dto.nombre_responsable
    tenant.tipo_doc_responsable = dto.tipo_doc_responsable
    tenant.numero_doc_responsable = dto.numero_doc_responsable
    tenant.tipo_establecimiento = dto.tipo_establecimiento
    tenant.cod_estable_mh = dto.cod_estable_mh
    tenant.cod_punto_venta_mh = dto.cod_punto_venta_mh
    tenant.cod_actividad = dto.cod_actividad
    tenant.desc_actividad = dto.desc_actividad
    tenant.nombre_comercial = dto.nombre_comercial
    tenant.cat_departamento = dto.cat_departamento
    tenant.cat_municipio = dto.cat_municipio
    tenant.cat_distrito = dto.cat_distrito
    tenant.direccion_texto = dto.direccion_texto
    tenant.telefono = dto.telefono
    tenant.correo = dto.correo
    tenant.updated_at = utc_now()

    enc = EncryptionService()
    if dto.certificado_pfx_base64 and dto.certificado_pfx_base64.strip():
        effective_pwd = (
            dto.certificado_password
            if (dto.certificado_password and dto.certificado_password.strip())
            else enc.decrypt(base64.b64decode(tenant.certificado_password_encrypted), tenant_id)
        )
        raw_cert_bytes = _decode_and_validate_certificate(dto.certificado_pfx_base64, effective_pwd)
        cert_b64_clean = base64.b64encode(raw_cert_bytes).decode("ascii")
        tenant.certificado_firma_encrypted = enc.encrypt(cert_b64_clean, tenant_id)
    if dto.certificado_password and dto.certificado_password.strip():
        tenant.certificado_password_encrypted = base64.b64encode(
            enc.encrypt(dto.certificado_password, tenant_id)
        ).decode("ascii")
    if dto.api_password and dto.api_password.strip():
        tenant.api_password_encrypted = base64.b64encode(
            enc.encrypt(dto.api_password, tenant_id)
        ).decode("ascii")

    await db.commit()
    return {"message": "Tenant updated successfully."}


@router.post("/{tenant_id}/api-key")
async def rotate_tenant_api_key(
    tenant_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db_session)],
):
    """Genera o rota una API Key comercial para integraciones POS externas."""
    result = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = result.scalar_one_or_none()
    if tenant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tenant {tenant_id} not found.",
        )

    raw_key = generate_api_key()
    tenant.api_key_hash = hash_api_key(raw_key)
    tenant.updated_at = utc_now()
    await db.commit()

    return {
        "tenantId": str(tenant.id),
        "apiKey": raw_key,
        "message": "Guarde esta API Key en un lugar seguro; no se volverá a mostrar.",
    }


@router.delete("/{tenant_id}")
async def delete_tenant(
    tenant_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db_session)],
):
    result = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = result.scalar_one_or_none()
    if tenant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tenant {tenant_id} not found.",
        )

    await db.execute(delete(EventoInvalidacion).where(EventoInvalidacion.tenant_id == tenant_id))
    await db.execute(delete(Dte).where(Dte.tenant_id == tenant_id))
    await db.execute(delete(EventoContingencia).where(EventoContingencia.tenant_id == tenant_id))
    await db.delete(tenant)
    await db.commit()

    return {"message": "Tenant and all related Dtes/events deleted successfully."}
