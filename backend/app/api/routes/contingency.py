import asyncio
import hmac
import logging
from typing import Annotated
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.dependencies import get_active_tenant
from app.core.exceptions import DomainValidationError
from app.models.tenant import Tenant
from app.schemas.contingency import ContingencyEventResponse, StartContingencyRequest
from app.services.contingency_processor import process_pending_contingencies_async
from app.services.contingency_service import ContingencyService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/Contingency", tags=["Contingencia (Offline / Diferido)"])


@router.post("/start", response_model=ContingencyEventResponse)
async def start_contingency(
    request: StartContingencyRequest,
    tenant: Annotated[Tenant, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
):
    service = ContingencyService()
    try:
        event = await service.start(
            db, tenant.id, request.codigo_motivo, request.descripcion_motivo
        )
        return ContingencyEventResponse.model_validate(event)
    except DomainValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/stop", response_model=ContingencyEventResponse)
async def stop_contingency(
    tenant: Annotated[Tenant, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
):
    service = ContingencyService()
    try:
        event = await service.stop(db, tenant.id)
    except DomainValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    settings = get_settings()
    if settings.serverless_mode:
        # En Vercel (sin Celery ni Redis), transmitimos la contingencia y sus DTEs inmediatamente en lote acotado
        await process_pending_contingencies_async(
            db,
            tenant_id=tenant.id,
            max_dtes=settings.contingency_batch_limit,
        )
        await db.refresh(event)
    else:
        # En despliegue Docker/VPS, delegamos al worker Celery + Redis si el broker está accesible
        try:
            parsed_broker = urlparse(settings.celery_broker_url)
            host = parsed_broker.hostname or "localhost"
            port = parsed_broker.port or 6379
            _, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port), timeout=0.3
            )
            writer.close()
            await writer.wait_closed()

            from app.workers.tasks import process_pending_contingencies

            process_pending_contingencies.apply_async(
                retry=False, retry_policy={"max_retries": 0}
            )
        except Exception as exc:
            logger.debug(
                "No se pudo despachar tarea Celery inmediata (Beat reintentará): %s", exc
            )

    return ContingencyEventResponse.model_validate(event)


@router.get("/active")
async def get_active_contingency(
    tenant: Annotated[Tenant, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
):
    service = ContingencyService()
    active = await service.get_active(db, tenant.id)
    if active is None:
        return {"active": False, "message": "No active contingency event found."}
    return {
        "active": True,
        "eventDetails": ContingencyEventResponse.model_validate(active).model_dump(by_alias=True),
    }


@router.get("/history", response_model=list[ContingencyEventResponse])
async def list_contingency_history(
    tenant: Annotated[Tenant, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
):
    service = ContingencyService()
    events = await service.list_history(db, tenant.id)
    return [ContingencyEventResponse.model_validate(e) for e in events]


@router.api_route("/process", methods=["GET", "POST"])
async def process_contingencies_cron(
    db: Annotated[AsyncSession, Depends(get_db_session)],
    x_cron_secret: Annotated[str | None, Header(alias="X-Cron-Secret")] = None,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
):
    """Endpoint seguro para Vercel Cron Jobs (GET con Bearer) o cron-job.org (POST con X-Cron-Secret).

    Permite reintentar automáticamente contingencias pendientes o con error en despliegues
    serverless sin Celery ni Redis.
    """
    settings = get_settings()
    expected = settings.cron_secret

    bearer_token = None
    if authorization and authorization.lower().startswith("bearer "):
        bearer_token = authorization[7:].strip()

    valid_header = bool(x_cron_secret and hmac.compare_digest(x_cron_secret, expected))
    valid_bearer = bool(bearer_token and hmac.compare_digest(bearer_token, expected))
    if not expected or not (valid_header or valid_bearer):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credencial de cron inválida o ausente.",
        )

    stats = await process_pending_contingencies_async(
        db,
        max_dtes=settings.contingency_batch_limit,
    )
    return {"status": "ok", **stats}
