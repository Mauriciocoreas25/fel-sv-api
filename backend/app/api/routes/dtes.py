import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.dependencies import get_active_tenant
from app.core.exceptions import DomainValidationError, HaciendaUnavailableError
from app.core.security import EncryptionService
from app.models.dte import Dte
from app.models.tenant import Tenant
from app.api.routes.events import get_event_service
from app.core.timezone import utc_now
from app.schemas.dte import (
    DteItemResponse,
    EmitDteRequest,
    EmitDteResponse,
    PublicDownloadLinksResponse,
    SendDteEmailRequest,
    SendDteEmailResponse,
)
from app.schemas.events import ConsultDteRequest, ConsultDteResponse
from app.services.delivery_service import (
    DteDeliveryService,
    build_official_dte_json_bytes,
    build_public_download_urls,
)
from app.services.dte_service import DteService
from app.services.event_service import Dte2EventService
from app.services.hacienda_client import HaciendaApiClient
from app.services.report_service import DteReportService
from app.services.signer import DteSignerService
from app.services.token_manager import HaciendaTokenManager

router = APIRouter(prefix="/api/Dtes", tags=["DTEs (Documentos Tributarios)"])


def get_delivery_service() -> DteDeliveryService:
    return DteDeliveryService()


def get_dte_service() -> DteService:
    enc = EncryptionService()
    client = HaciendaApiClient()
    return DteService(
        encryption_service=enc,
        signer_service=DteSignerService(),
        token_manager=HaciendaTokenManager(enc, client),
        api_client=client,
        delivery_service=get_delivery_service(),
    )


@router.post("/emit", response_model=EmitDteResponse)
async def emit_dte(
    request: EmitDteRequest,
    tenant: Annotated[Tenant, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    dte_service: Annotated[DteService, Depends(get_dte_service)],
):
    try:
        result = await dte_service.emit_dte(
            db=db,
            tenant=tenant,
            raw_dte_json=request.raw_dte_json,
            tipo_dte=request.tipo_dte,
            numero_control=request.numero_control,
            receptor_documento=request.receptor_documento,
            receptor_nombre=request.receptor_nombre,
            monto_total=request.monto_total,
        )
        return EmitDteResponse.model_validate(result)
    except HaciendaUnavailableError as exc:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"errorCode": "HACIENDA_UNAVAILABLE", "message": str(exc)},
        )
    except DomainValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("", response_model=list[DteItemResponse])
async def list_dtes(
    tenant: Annotated[Tenant, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
):
    result = await db.execute(
        select(Dte)
        .where(Dte.tenant_id == tenant.id)
        .order_by(Dte.fecha_emision.desc())
    )
    dtes = result.scalars().all()
    return [DteItemResponse.model_validate(d) for d in dtes]


@router.get("/{dte_id}/pdf")
async def get_dte_pdf(
    dte_id: uuid.UUID,
    tenant: Annotated[Tenant, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
):
    result = await db.execute(
        select(Dte).where(Dte.id == dte_id, Dte.tenant_id == tenant.id)
    )
    dte = result.scalar_one_or_none()
    if dte is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"DTE {dte_id} not found.")

    pdf_bytes = DteReportService().generate_pdf(dte)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="DTE_{dte_id}.pdf"'},
    )


@router.get("/{dte_id}/ticket")
async def get_dte_ticket(
    dte_id: uuid.UUID,
    tenant: Annotated[Tenant, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
):
    result = await db.execute(
        select(Dte).where(Dte.id == dte_id, Dte.tenant_id == tenant.id)
    )
    dte = result.scalar_one_or_none()
    if dte is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"DTE {dte_id} not found.")

    ticket_bytes = DteReportService().generate_ticket(dte)
    return Response(
        content=ticket_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="DTE_Ticket_{dte_id}.pdf"'},
    )


@router.get("/{dte_id}/json")
async def get_dte_json(
    dte_id: uuid.UUID,
    tenant: Annotated[Tenant, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
):
    result = await db.execute(
        select(Dte).where(Dte.id == dte_id, Dte.tenant_id == tenant.id)
    )
    dte = result.scalar_one_or_none()
    if dte is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"DTE {dte_id} not found.")

    formatted = build_official_dte_json_bytes(dte)

    return Response(
        content=formatted,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="DTE_{dte.codigo_generacion}.json"'
        },
    )


@router.post("/{dte_id}/send-email", response_model=SendDteEmailResponse)
async def send_dte_email_manual(
    dte_id: uuid.UUID,
    request: SendDteEmailRequest,
    tenant: Annotated[Tenant, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    delivery_service: Annotated[DteDeliveryService, Depends(get_delivery_service)],
):
    """Envía o reenvía manualmente el Archivo DTE (.json) y PDF al correo del receptor."""
    result = await db.execute(
        select(Dte).where(Dte.id == dte_id, Dte.tenant_id == tenant.id)
    )
    dte = result.scalar_one_or_none()
    if dte is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"DTE {dte_id} not found.")

    dte.tenant = tenant
    delivery = await delivery_service.send_dte_email(dte, recipient_email=request.email)
    if delivery.recipient:
        dte.email_destinatario = delivery.recipient
    if delivery.sent:
        dte.email_enviado_at = utc_now()
        dte.email_error = None
    elif delivery.error:
        dte.email_error = delivery.error
    dte.updated_at = utc_now()
    await db.commit()

    return SendDteEmailResponse(
        sent=delivery.sent,
        recipient=delivery.recipient,
        provider=delivery.provider,
        error=delivery.error,
        email_enviado_at=dte.email_enviado_at,
    )


@router.get("/{dte_id}/public-link", response_model=PublicDownloadLinksResponse)
async def get_dte_public_links(
    dte_id: uuid.UUID,
    tenant: Annotated[Tenant, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
):
    """Genera los enlaces públicos firmados (HMAC) para entregar al consumidor final sin correo."""
    result = await db.execute(
        select(Dte).where(Dte.id == dte_id, Dte.tenant_id == tenant.id)
    )
    dte = result.scalar_one_or_none()
    if dte is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"DTE {dte_id} not found.")

    links = build_public_download_urls(dte)
    return PublicDownloadLinksResponse(
        codigo_generacion=dte.codigo_generacion,
        token=links["token"],
        pdf_url=links["pdfUrl"],
        json_url=links["jsonUrl"],
        ticket_url=links["ticketUrl"],
    )


@router.post("/consult", response_model=ConsultDteResponse)
async def consult_dte_status(
    request: ConsultDteRequest,
    tenant: Annotated[Tenant, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    evt_service: Annotated[Dte2EventService, Depends(get_event_service)],
):
    """Consulta el estado oficial de un DTE o Evento DTE 2.0 ante el Ministerio de Hacienda (Sección 4.3.1)."""
    try:
        resp = await evt_service.consult_dte(
            db=db,
            tenant=tenant,
            tipo_dte=request.tipo_dte,
            codigo_generacion=request.codigo_generacion,
        )
        return ConsultDteResponse(
            estado=resp.estado,
            codigo_generacion=resp.codigo_generacion,
            sello_recibido=resp.sello_recibido,
            fh_procesamiento=resp.fh_procesamiento,
            clasifica_msg=resp.clasifica_msg,
            codigo_msg=resp.codigo_msg,
            descripcion_msg=resp.descripcion_msg,
            observaciones=resp.observaciones,
        )
    except HaciendaUnavailableError as exc:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"errorCode": "HACIENDA_UNAVAILABLE", "message": str(exc)},
        )
    except DomainValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
