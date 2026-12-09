from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.dependencies import get_active_tenant
from app.core.exceptions import DomainValidationError, ResourceNotFoundError
from app.core.security import EncryptionService
from app.models.tenant import Tenant
from app.schemas.invalidation import InvalidateDteRequest, InvalidateDteResponse
from app.services.hacienda_client import HaciendaApiClient
from app.services.invalidation_service import InvalidationService
from app.services.signer import DteSignerService
from app.services.token_manager import HaciendaTokenManager

router = APIRouter(prefix="/api/Invalidation", tags=["Invalidación (Anulación)"])


def get_invalidation_service() -> InvalidationService:
    enc = EncryptionService()
    client = HaciendaApiClient()
    return InvalidationService(
        encryption_service=enc,
        signer_service=DteSignerService(),
        token_manager=HaciendaTokenManager(enc, client),
        api_client=client,
    )


@router.post("", response_model=InvalidateDteResponse)
async def invalidate_dte(
    request: InvalidateDteRequest,
    tenant: Annotated[Tenant, Depends(get_active_tenant)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[InvalidationService, Depends(get_invalidation_service)],
):
    try:
        result = await service.invalidate_dte(
            db=db,
            tenant=tenant,
            dte_id=request.dte_id,
            tipo_anulacion=request.tipo_anulacion,
            motivo_anulacion=request.motivo_anulacion,
            nombre_responsable=request.nombre_responsable,
            tip_doc_responsable=request.tip_doc_responsable,
            num_doc_responsable=request.num_doc_responsable,
            nombre_solicita=request.nombre_solicita,
            tip_doc_solicita=request.tip_doc_solicita,
            num_doc_solicita=request.num_doc_solicita,
            codigo_generacion_r=request.codigo_generacion_r,
        )
        return InvalidateDteResponse.model_validate(result)
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except DomainValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
