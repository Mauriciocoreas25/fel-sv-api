"""Endpoint público de autogestión para descarga segura de DTEs por el receptor (Normativa DTE 2.0 Sec. 11).

Permite entregar un enlace URL o QR seguro a consumidores finales que no proporcionen correo electrónico
(Aviso Mandatario DGII). Exige un token HMAC-SHA256 válido derivado del `tenant_id` y `codigoGeneracion`.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.models.dte import Dte
from app.services.delivery_service import (
    build_official_dte_json_bytes,
    verify_public_download_token,
)
from app.services.report_service import DteReportService

router = APIRouter(prefix="/public/dte", tags=["Descarga Pública Receptor (HMAC)"])


@router.get("/{codigo_generacion}")
async def download_public_dte(
    codigo_generacion: str,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    token: str = Query(..., min_length=16, max_length=128),
    format: str = Query(default="pdf", pattern=r"^(pdf|json|ticket)$"),
):
    """Descarga el Archivo DTE oficial (.json) o Representación Gráfica (.pdf / ticket) con token HMAC."""
    cod_upper = codigo_generacion.strip().upper()
    result = await db.execute(select(Dte).where(Dte.codigo_generacion == cod_upper))
    dte = result.scalar_one_or_none()

    if dte is None or not verify_public_download_token(dte.tenant_id, dte.codigo_generacion, token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Enlace de descarga inválido o no autorizado.",
        )

    if format == "json":
        content = build_official_dte_json_bytes(dte)
        return Response(
            content=content,
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="DTE_{dte.codigo_generacion}.json"'
            },
        )
    if format == "ticket":
        content = DteReportService().generate_ticket(dte)
        return Response(
            content=content,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'inline; filename="DTE_Ticket_{dte.codigo_generacion}.pdf"'
            },
        )
    content = DteReportService().generate_pdf(dte)
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="DTE_{dte.codigo_generacion}.pdf"'
        },
    )
