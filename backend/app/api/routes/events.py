from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.dependencies import get_active_tenant
from app.core.exceptions import DomainValidationError, HaciendaUnavailableError
from app.core.security import EncryptionService
from app.models.dte import Dte
from app.models.tenant import Tenant
from app.schemas.events import (
    EmitEopRequest,
    EmitEretRequest,
    EmitEventResponse,
    EventListItemResponse,
)
from app.services.event_service import Dte2EventService
from app.services.hacienda_client import HaciendaApiClient
from app.services.signer import DteSignerService
from app.services.token_manager import HaciendaTokenManager

router = APIRouter(prefix="/api/Events", tags=["Eventos DTE 2.0 (ERET / EOP)"])


def get_event_service() -> Dte2EventService:
    enc = EncryptionService()
    client = HaciendaApiClient()
    return Dte2EventService(
        encryption_service=enc,
        signer_service=DteSignerService(),
        token_manager=HaciendaTokenManager(enc, client),
        api_client=client,
    )


@router.post("/eret", response_model=EmitEventResponse)
async def emit_eret_event(
    request: EmitEretRequest,
    tenant: Annotated[Tenant, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    event_service: Annotated[Dte2EventService, Depends(get_event_service)],
):
    """Emite y transmite un Evento de Retorno (ERET, tipoEvento='18', versión 1)."""
    try:
        result = await event_service.emit_eret(
            db=db,
            tenant=tenant,
            documentos_relacionados=[
                d.model_dump(by_alias=True) for d in request.documentos_relacionados
            ],
            items=[i.model_dump(by_alias=True) for i in request.items],
            documento_receptor=(
                request.documento_receptor.model_dump(by_alias=True)
                if request.documento_receptor
                else None
            ),
            fusion=request.fusion,
            recinto_fiscal=request.recinto_fiscal,
            tipo_regimen=request.tipo_regimen,
            regimen=request.regimen,
            tipo_item_expor=request.tipo_item_expor,
            venta_tercero=request.venta_tercero,
            compra_tercero=request.compra_tercero,
            apendice=request.apendice,
        )
        return EmitEventResponse.model_validate(result)
    except HaciendaUnavailableError as exc:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"errorCode": "HACIENDA_UNAVAILABLE", "message": str(exc)},
        )
    except DomainValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/eop", response_model=EmitEventResponse)
async def emit_eop_event(
    request: EmitEopRequest,
    tenant: Annotated[Tenant, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    event_service: Annotated[Dte2EventService, Depends(get_event_service)],
):
    """Emite y transmite un Evento de Operaciones Especiales (EOP, tipoEvento='17', versión 1)."""
    try:
        result = await event_service.emit_eop(
            db=db,
            tenant=tenant,
            items=[i.model_dump(by_alias=True) for i in request.items],
            apendice=request.apendice,
        )
        return EmitEventResponse.model_validate(result)
    except HaciendaUnavailableError as exc:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"errorCode": "HACIENDA_UNAVAILABLE", "message": str(exc)},
        )
    except DomainValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("", response_model=list[EventListItemResponse])
async def list_dte2_events(
    tenant: Annotated[Tenant, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
):
    """Lista los Eventos DTE 2.0 (17 EOP y 18 ERET) emitidos por el tenant autenticado."""
    result = await db.execute(
        select(Dte)
        .where(Dte.tenant_id == tenant.id, Dte.tipo_dte.in_(["17", "18"]))
        .order_by(Dte.fecha_emision.desc())
    )
    events = result.scalars().all()
    return [EventListItemResponse.model_validate(e) for e in events]
