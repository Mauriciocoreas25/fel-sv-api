"""Orquestador de Eventos Oficiales DTE 2.0:
- Evento de Retorno (`18` ERET v1, con soporte de contingencia diferida e invalidación)
- Evento de Operaciones Especiales (`17` EOP v1, FVS '02' y Control Interno '97')
- Consulta directa de estado de DTE/Evento ante Hacienda (`/fesv/recepcion/consultadte`)
"""

from __future__ import annotations

import base64
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    DomainValidationError,
    HaciendaUnavailableError,
    UnauthorizedHaciendaError,
)
from app.core.security import EncryptionService
from app.core.timezone import utc_now
from app.models.contingency import EventoContingencia
from app.models.dte import Dte
from app.models.tenant import Tenant
from app.services.delivery_service import DteDeliveryService
from app.services.event_builder import build_eop_json, build_eret_json
from app.services.hacienda_client import (
    HaciendaApiClient,
    HaciendaTransmissionResponse,
    resolve_mh_base_url,
)
from app.services.signer import DteSignerService
from app.services.token_manager import HaciendaTokenManager


class Dte2EventService:
    """Gestiona la emisión, firma, persistencia y transmisión de eventos DTE 2.0 (ERET 18 y EOP 17)."""

    def __init__(
        self,
        encryption_service: EncryptionService,
        signer_service: DteSignerService,
        token_manager: HaciendaTokenManager,
        api_client: HaciendaApiClient,
        delivery_service: DteDeliveryService | None = None,
    ) -> None:
        self.encryption_service = encryption_service
        self.signer_service = signer_service
        self.token_manager = token_manager
        self.api_client = api_client
        self.delivery_service = delivery_service or DteDeliveryService()

    def _decrypt_cert(self, tenant: Tenant) -> tuple[bytes, str]:
        try:
            cert_b64 = self.encryption_service.decrypt(
                tenant.certificado_firma_encrypted, tenant.id
            )
            cert_bytes = base64.b64decode(cert_b64)
            cert_pwd_bytes = base64.b64decode(tenant.certificado_password_encrypted)
            cert_password = self.encryption_service.decrypt(cert_pwd_bytes, tenant.id)
            return cert_bytes, cert_password
        except Exception as exc:
            raise DomainValidationError(
                f"Error al descifrar las credenciales del certificado del emisor: {exc}"
            ) from exc

    async def _transmit_with_token_retry(
        self,
        db: AsyncSession,
        tenant: Tenant,
        tipo_evento: str,
        codigo_generacion: str,
        jws_signed: str,
    ) -> HaciendaTransmissionResponse:
        base_url = resolve_mh_base_url(tenant.ambiente)
        token = await self.token_manager.get_token(db, tenant.id)
        try:
            return await self.api_client.transmit_dte(
                base_url=base_url,
                token=token,
                ambiente=tenant.ambiente,
                id_envio=1,
                tipo_dte=tipo_evento,
                codigo_generacion=codigo_generacion,
                jws_document=jws_signed,
            )
        except UnauthorizedHaciendaError:
            await self.token_manager.invalidate_token_async(db, tenant.id)
            fresh_token = await self.token_manager.get_token(
                db, tenant.id, force_refresh=True
            )
            return await self.api_client.transmit_dte(
                base_url=base_url,
                token=fresh_token,
                ambiente=tenant.ambiente,
                id_envio=1,
                tipo_dte=tipo_evento,
                codigo_generacion=codigo_generacion,
                jws_document=jws_signed,
            )

    async def emit_eret(
        self,
        db: AsyncSession,
        tenant: Tenant,
        documentos_relacionados: list[dict[str, Any]],
        items: list[dict[str, Any]],
        *,
        documento_receptor: dict[str, Any] | None = None,
        fusion: str | None = None,
        recinto_fiscal: str | None = None,
        tipo_regimen: str | None = None,
        regimen: str | None = None,
        tipo_item_expor: int | None = None,
        venta_tercero: dict[str, Any] | None = None,
        compra_tercero: dict[str, Any] | None = None,
        apendice: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Emite un Evento de Retorno (ERET, tipoEvento '18' v1)."""
        cert_bytes, cert_password = self._decrypt_cert(tenant)

        # Según Cuadro 5 Normativa v2.0, el Evento de Retorno soporta contingencia diferida
        cont_res = await db.execute(
            select(EventoContingencia).where(
                EventoContingencia.tenant_id == tenant.id,
                EventoContingencia.fecha_fin.is_(None),
                EventoContingencia.estado == "Pendiente",
            )
        )
        active_contingencia = cont_res.scalars().first()
        es_contingencia = active_contingencia is not None

        # Normalizar fechaEmision contra el DTE original almacenado en BD (si existe) para evitar desfases UTC del POS
        normalized_docs_rel: list[dict[str, Any]] = []
        for doc_rel in documentos_relacionados:
            doc_copy = dict(doc_rel)
            ref_code = str(doc_copy.get("codigoGeneracion") or "").upper().strip()
            if ref_code:
                orig_res = await db.execute(
                    select(Dte.dte_json_original).where(
                        Dte.tenant_id == tenant.id,
                        Dte.codigo_generacion == ref_code,
                    )
                )
                orig_json_str = orig_res.scalar_one_or_none()
                if orig_json_str:
                    try:
                        import json as _json

                        orig_fec = (_json.loads(orig_json_str).get("identificacion") or {}).get("fecEmi")
                        if orig_fec:
                            doc_copy["fechaEmision"] = str(orig_fec)
                    except Exception:
                        pass
            normalized_docs_rel.append(doc_copy)

        event_json, gen_code, total_pagar = build_eret_json(
            tenant=tenant,
            documentos_relacionados=normalized_docs_rel,
            items=items,
            documento_receptor=documento_receptor,
            active_contingencia=active_contingencia,
            fusion=fusion,
            recinto_fiscal=recinto_fiscal,
            tipo_regimen=tipo_regimen,
            regimen=regimen,
            tipo_item_expor=tipo_item_expor,
            venta_tercero=venta_tercero,
            compra_tercero=compra_tercero,
            apendice=apendice,
        )

        jws_signed = self.signer_service.sign_document(event_json, cert_bytes, cert_password)

        rec_doc = str((documento_receptor or {}).get("numDocumento") or "")
        rec_nom = str((documento_receptor or {}).get("nombre") or "Receptor Evento de Retorno")

        entity = Dte(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            tipo_dte="18",
            numero_control=None,
            codigo_generacion=gen_code,
            fecha_emision=utc_now(),
            monto_total=Decimal(f"{total_pagar:.2f}"),
            receptor_documento=rec_doc,
            receptor_nombre=rec_nom,
            estado="Contingencia_Pendiente" if es_contingencia else "Firmado",
            dte_json_original=event_json,
            dte_jws_firmado=jws_signed,
            es_contingencia=es_contingencia,
            contingencia_id=active_contingencia.id if active_contingencia else None,
        )
        db.add(entity)
        await db.commit()
        await db.refresh(entity)

        if es_contingencia:
            return {
                "eventId": entity.id,
                "tipoEvento": "18",
                "codigoGeneracion": entity.codigo_generacion,
                "estado": entity.estado,
                "montoTotal": entity.monto_total,
                "selloRecepcion": None,
                "mensajeRespuesta": None,
                "esContingencia": True,
                "jwsSigned": jws_signed,
            }

        try:
            mh_resp = await self._transmit_with_token_retry(
                db, tenant, "18", gen_code, jws_signed
            )
            if mh_resp.estado == "PROCESADO":
                entity.estado = "Transmitido"
                entity.sello_recepcion = mh_resp.sello_recibido
                entity.fecha_recepcion = utc_now()
                entity.mensaje_respuesta = mh_resp.descripcion_msg
                entity.tenant = tenant
                delivery = await self.delivery_service.send_dte_email(entity)
                if delivery.recipient:
                    entity.email_destinatario = delivery.recipient
                if delivery.sent:
                    entity.email_enviado_at = utc_now()
                    entity.email_error = None
                elif delivery.error and delivery.provider != "none":
                    entity.email_error = delivery.error
            else:
                entity.estado = "Rechazado"
                obs = f" - Obs: {'; '.join(mh_resp.observaciones)}" if mh_resp.observaciones else ""
                entity.mensaje_respuesta = f"{mh_resp.descripcion_msg or 'RECHAZADO'}{obs}"
            entity.updated_at = utc_now()
            await db.commit()
            return {
                "eventId": entity.id,
                "tipoEvento": "18",
                "codigoGeneracion": entity.codigo_generacion,
                "estado": entity.estado,
                "montoTotal": entity.monto_total,
                "selloRecepcion": entity.sello_recepcion,
                "mensajeRespuesta": entity.mensaje_respuesta,
                "esContingencia": False,
                "jwsSigned": jws_signed,
            }
        except UnauthorizedHaciendaError as exc:
            raise DomainValidationError(
                "Hacienda rechazó la transmisión del Evento de Retorno (401 Unauthorized)."
            ) from exc
        except HaciendaUnavailableError:
            raise

    async def emit_eop(
        self,
        db: AsyncSession,
        tenant: Tenant,
        items: list[dict[str, Any]],
        *,
        apendice: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Emite un Evento de Operaciones Especiales (EOP, tipoEvento '17' v1)."""
        cert_bytes, cert_password = self._decrypt_cert(tenant)

        event_json, gen_code, total_evento = build_eop_json(
            tenant=tenant,
            items=items,
            apendice=apendice,
        )
        jws_signed = self.signer_service.sign_document(event_json, cert_bytes, cert_password)

        entity = Dte(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            tipo_dte="17",
            numero_control=None,
            codigo_generacion=gen_code,
            fecha_emision=utc_now(),
            monto_total=Decimal(f"{total_evento:.2f}"),
            receptor_documento=tenant.nit,
            receptor_nombre="Ministerio de Hacienda (Operaciones Especiales)",
            estado="Firmado",
            dte_json_original=event_json,
            dte_jws_firmado=jws_signed,
            es_contingencia=False,
            contingencia_id=None,
        )
        db.add(entity)
        await db.commit()
        await db.refresh(entity)

        try:
            mh_resp = await self._transmit_with_token_retry(
                db, tenant, "17", gen_code, jws_signed
            )
            if mh_resp.estado == "PROCESADO":
                entity.estado = "Transmitido"
                entity.sello_recepcion = mh_resp.sello_recibido
                entity.fecha_recepcion = utc_now()
                entity.mensaje_respuesta = mh_resp.descripcion_msg
                entity.tenant = tenant
                delivery = await self.delivery_service.send_dte_email(entity)
                if delivery.recipient:
                    entity.email_destinatario = delivery.recipient
                if delivery.sent:
                    entity.email_enviado_at = utc_now()
                    entity.email_error = None
                elif delivery.error and delivery.provider != "none":
                    entity.email_error = delivery.error
            else:
                entity.estado = "Rechazado"
                obs = f" - Obs: {'; '.join(mh_resp.observaciones)}" if mh_resp.observaciones else ""
                entity.mensaje_respuesta = f"{mh_resp.descripcion_msg or 'RECHAZADO'}{obs}"
            entity.updated_at = utc_now()
            await db.commit()
            return {
                "eventId": entity.id,
                "tipoEvento": "17",
                "codigoGeneracion": entity.codigo_generacion,
                "estado": entity.estado,
                "montoTotal": entity.monto_total,
                "selloRecepcion": entity.sello_recepcion,
                "mensajeRespuesta": entity.mensaje_respuesta,
                "esContingencia": False,
                "jwsSigned": jws_signed,
            }
        except UnauthorizedHaciendaError as exc:
            raise DomainValidationError(
                "Hacienda rechazó la transmisión del Evento de Operaciones Especiales (401 Unauthorized)."
            ) from exc
        except HaciendaUnavailableError:
            raise

    async def consult_dte(
        self,
        db: AsyncSession,
        tenant: Tenant,
        tipo_dte: str,
        codigo_generacion: str,
    ) -> HaciendaTransmissionResponse:
        """Consulta el estado oficial de un DTE/Evento ante MH (`/fesv/recepcion/consultadte`)."""
        base_url = resolve_mh_base_url(tenant.ambiente)
        token = await self.token_manager.get_token(db, tenant.id)
        try:
            return await self.api_client.query_dte(
                base_url=base_url,
                token=token,
                nit_emisor=tenant.nit,
                tipo_dte=tipo_dte,
                codigo_generacion=codigo_generacion,
            )
        except UnauthorizedHaciendaError:
            await self.token_manager.invalidate_token_async(db, tenant.id)
            fresh_token = await self.token_manager.get_token(
                db, tenant.id, force_refresh=True
            )
            return await self.api_client.query_dte(
                base_url=base_url,
                token=fresh_token,
                nit_emisor=tenant.nit,
                tipo_dte=tipo_dte,
                codigo_generacion=codigo_generacion,
            )
