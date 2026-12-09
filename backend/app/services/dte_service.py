import base64
import json
import uuid
from decimal import Decimal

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
from app.services.delivery_service import DteDeliveryService, build_public_download_urls
from app.services.dte_builder import build_full_dte_json
from app.services.hacienda_client import HaciendaApiClient, resolve_mh_base_url
from app.services.signer import DteSignerService
from app.services.token_manager import HaciendaTokenManager


class DteService:
    """Servicio de orquestación para emisión, firmado y transmisión de DTEs."""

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

    async def emit_dte(
        self,
        db: AsyncSession,
        tenant: Tenant,
        raw_dte_json: str,
        tipo_dte: str,
        numero_control: str,
        receptor_documento: str,
        receptor_nombre: str,
        monto_total: Decimal,
    ) -> dict:
        # 1. Validar JSON de entrada y extraer llaves
        try:
            root = json.loads(raw_dte_json)
            ident = root["identificacion"]
            codigo_generacion = str(
                ident.get("codigoGeneracion") or uuid.uuid4()
            ).upper()
            if not numero_control:
                numero_control = str(ident.get("numeroControl") or "")
            if not tipo_dte:
                tipo_dte = str(ident.get("tipoDte") or "")
        except Exception as exc:
            raise DomainValidationError(
                "JSON DTE inválido. El bloque 'identificacion' con 'codigoGeneracion' es obligatorio."
            ) from exc

        # 2. Descifrar credenciales de firma del Tenant
        try:
            cert_b64 = self.encryption_service.decrypt(
                tenant.certificado_firma_encrypted, tenant.id
            )
            cert_bytes = base64.b64decode(cert_b64)
            cert_pwd_bytes = base64.b64decode(tenant.certificado_password_encrypted)
            cert_password = self.encryption_service.decrypt(cert_pwd_bytes, tenant.id)
        except Exception as exc:
            raise DomainValidationError(
                f"Error al descifrar las credenciales del certificado del emisor: {exc}"
            ) from exc

        # 3. Verificar contingencia activa del Tenant
        cont_res = await db.execute(
            select(EventoContingencia).where(
                EventoContingencia.tenant_id == tenant.id,
                EventoContingencia.fecha_fin.is_(None),
                EventoContingencia.estado == "Pendiente",
            )
        )
        active_contingencia = cont_res.scalars().first()
        es_contingencia = active_contingencia is not None

        # 4. Construir JSON completo conforme a esquemas MH
        full_dte_json = build_full_dte_json(
            raw_dte_json=raw_dte_json,
            tenant=tenant,
            receptor_documento=receptor_documento,
            receptor_nombre=receptor_nombre,
            monto_total=monto_total,
            active_contingencia=active_contingencia,
        )

        # 5. Firmar digitalmente en JWS (RS512)
        jws_signed = self.signer_service.sign_document(
            full_dte_json, cert_bytes, cert_password
        )

        # 6. Calcular monto final desde el resumen construido
        final_monto = monto_total
        try:
            parsed_full = json.loads(full_dte_json)
            resumen = parsed_full.get("resumen") or {}
            if "totalPagar" in resumen and resumen["totalPagar"] is not None:
                final_monto = Decimal(str(resumen["totalPagar"]))
            elif "montoTotalOperacion" in resumen and resumen["montoTotalOperacion"] is not None:
                final_monto = Decimal(str(resumen["montoTotalOperacion"]))
            elif "totalIvaRetenido" in resumen and resumen["totalIvaRetenido"] is not None:
                final_monto = Decimal(str(resumen["totalIvaRetenido"]))
            elif "valorTotal" in resumen and resumen["valorTotal"] is not None:
                final_monto = Decimal(str(resumen["valorTotal"]))
            elif "total" in resumen and resumen["total"] is not None:
                final_monto = Decimal(str(resumen["total"]))
        except Exception:
            pass

        # 7. Persistir registro DTE en PostgreSQL
        dte_entity = Dte(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            tipo_dte=tipo_dte,
            numero_control=numero_control,
            codigo_generacion=codigo_generacion,
            fecha_emision=utc_now(),
            monto_total=final_monto,
            receptor_documento=receptor_documento,
            receptor_nombre=receptor_nombre,
            estado="Contingencia_Pendiente" if es_contingencia else "Firmado",
            dte_json_original=full_dte_json,
            dte_jws_firmado=jws_signed,
            es_contingencia=es_contingencia,
            contingencia_id=active_contingencia.id if active_contingencia else None,
        )
        db.add(dte_entity)
        await db.commit()
        await db.refresh(dte_entity)

        # 8. Si hay contingencia activa, diferir transmisión inmediatamente (Normativa Sec. 11.2: entrega transitoria)
        dte_entity.tenant = tenant
        pub_links = build_public_download_urls(dte_entity)
        if es_contingencia:
            return {
                "dteId": dte_entity.id,
                "codigoGeneracion": dte_entity.codigo_generacion,
                "numeroControl": dte_entity.numero_control,
                "estado": dte_entity.estado,
                "selloRecepcion": None,
                "mensajeRespuesta": None,
                "esContingencia": True,
                "jwsSigned": jws_signed,
                "emailSent": False,
                "emailDestinatario": None,
                "publicPdfUrl": pub_links["pdfUrl"],
                "publicJsonUrl": pub_links["jsonUrl"],
            }

        # 9. Transmisión síncrona ante Ministerio de Hacienda
        base_url = resolve_mh_base_url(tenant.ambiente)
        try:
            token = await self.token_manager.get_token(db, tenant.id)
            try:
                mh_resp = await self.api_client.transmit_dte(
                    base_url=base_url,
                    token=token,
                    ambiente=tenant.ambiente,
                    id_envio=1,
                    tipo_dte=tipo_dte,
                    codigo_generacion=codigo_generacion,
                    jws_document=jws_signed,
                )
            except UnauthorizedHaciendaError:
                await self.token_manager.invalidate_token_async(db, tenant.id)
                fresh_token = await self.token_manager.get_token(
                    db, tenant.id, force_refresh=True
                )
                mh_resp = await self.api_client.transmit_dte(
                    base_url=base_url,
                    token=fresh_token,
                    ambiente=tenant.ambiente,
                    id_envio=1,
                    tipo_dte=tipo_dte,
                    codigo_generacion=codigo_generacion,
                    jws_document=jws_signed,
                )

            email_sent = False
            if mh_resp.estado == "PROCESADO":
                dte_entity.estado = "Transmitido"
                dte_entity.sello_recepcion = mh_resp.sello_recibido
                dte_entity.fecha_recepcion = utc_now()
                dte_entity.mensaje_respuesta = mh_resp.descripcion_msg

                # Entrega electrónica automática (JSON + PDF) si el receptor dio correo y EMAIL_ENABLED=true
                delivery = await self.delivery_service.send_dte_email(dte_entity)
                if delivery.recipient:
                    dte_entity.email_destinatario = delivery.recipient
                if delivery.sent:
                    dte_entity.email_enviado_at = utc_now()
                    dte_entity.email_error = None
                    email_sent = True
                elif delivery.error and delivery.provider != "none":
                    dte_entity.email_error = delivery.error
            else:
                dte_entity.estado = "Rechazado"
                obs = f" - Obs: {'; '.join(mh_resp.observaciones)}" if mh_resp.observaciones else ""
                dte_entity.mensaje_respuesta = f"{mh_resp.descripcion_msg or 'RECHAZADO'}{obs}"

            dte_entity.updated_at = utc_now()
            await db.commit()

            return {
                "dteId": dte_entity.id,
                "codigoGeneracion": dte_entity.codigo_generacion,
                "numeroControl": dte_entity.numero_control,
                "estado": dte_entity.estado,
                "selloRecepcion": dte_entity.sello_recepcion,
                "mensajeRespuesta": dte_entity.mensaje_respuesta,
                "esContingencia": False,
                "jwsSigned": jws_signed,
                "emailSent": email_sent,
                "emailDestinatario": dte_entity.email_destinatario,
                "publicPdfUrl": pub_links["pdfUrl"],
                "publicJsonUrl": pub_links["jsonUrl"],
            }
        except UnauthorizedHaciendaError as exc:
            raise DomainValidationError(
                "Hacienda rechazó la transmisión del DTE (401 Unauthorized) usando un token recién renovado. "
                "Verifique que el certificado digital esté registrado/activo en el Portal de Hacienda para este ambiente."
            ) from exc
        except HaciendaUnavailableError:
            raise
