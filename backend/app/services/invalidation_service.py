import base64
import json
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    DomainValidationError,
    ResourceNotFoundError,
    UnauthorizedHaciendaError,
)
from app.core.security import EncryptionService
from app.core.timezone import el_salvador_now, to_el_salvador, utc_now
from app.models.dte import Dte
from app.models.invalidation import EventoInvalidacion
from app.models.tenant import Tenant
from app.services.delivery_service import DteDeliveryService
from app.services.hacienda_client import HaciendaApiClient, resolve_mh_base_url
from app.services.schema_validator import validate_mh_payload
from app.services.signer import DteSignerService
from app.services.token_manager import HaciendaTokenManager


class InvalidationService:
    """Gestiona la invalidación (anulación) de DTEs transmitidos ante el MH (schema v3)."""

    def __init__(
        self,
        encryption_service: EncryptionService,
        signer_service: DteSignerService,
        token_manager: HaciendaTokenManager,
        api_client: HaciendaApiClient,
    ) -> None:
        self.encryption_service = encryption_service
        self.signer_service = signer_service
        self.token_manager = token_manager
        self.api_client = api_client

    async def invalidate_dte(
        self,
        db: AsyncSession,
        tenant: Tenant,
        dte_id: uuid.UUID,
        tipo_anulacion: int,
        motivo_anulacion: str,
        nombre_responsable: str,
        tip_doc_responsable: str,
        num_doc_responsable: str,
        nombre_solicita: str,
        tip_doc_solicita: str,
        num_doc_solicita: str,
        codigo_generacion_r: str | None = None,
    ) -> dict:
        dte_res = await db.execute(
            select(Dte).where(Dte.id == dte_id, Dte.tenant_id == tenant.id)
        )
        dte = dte_res.scalar_one_or_none()
        if dte is None:
            raise ResourceNotFoundError(f"DTE con ID {dte_id} no encontrado.")

        if dte.estado != "Transmitido":
            raise DomainValidationError(
                f"No se puede invalidar un DTE con estado '{dte.estado}'. Debe estar 'Transmitido'."
            )

        existing_res = await db.execute(
            select(EventoInvalidacion).where(
                EventoInvalidacion.dte_id == dte_id,
                EventoInvalidacion.estado == "Transmitido",
            )
        )
        if existing_res.scalars().first() is not None:
            raise DomainValidationError("Este DTE ya fue invalidado previamente.")

        # Descifrar credenciales de firma
        try:
            cert_b64 = self.encryption_service.decrypt(
                tenant.certificado_firma_encrypted, tenant.id
            )
            cert_bytes = base64.b64decode(cert_b64)
            cert_pwd_bytes = base64.b64decode(tenant.certificado_password_encrypted)
            cert_password = self.encryption_service.decrypt(cert_pwd_bytes, tenant.id)
        except Exception as exc:
            raise DomainValidationError(
                f"Error al descifrar certificado del emisor para invalidación: {exc}"
            ) from exc

        # Extraer detalles del receptor del JSON original (manejo CCF NIT -> tipoDocumento "36")
        rec_tipo_doc: str | None = None
        rec_num_doc: str | None = None
        rec_nombre: str | None = None
        rec_telefono: str | None = None
        rec_correo: str | None = None

        try:
            original = json.loads(dte.dte_json_original)
            receptor = (
                original.get("documento") if dte.tipo_dte == "18" else original.get("receptor")
            )
            if isinstance(receptor, dict):
                if dte.tipo_dte == "03" and receptor.get("nit"):
                    rec_tipo_doc = "36"
                    rec_num_doc = receptor.get("nit")
                else:
                    rec_tipo_doc = receptor.get("tipoDocumento")
                    rec_num_doc = receptor.get("numDocumento")
                rec_nombre = receptor.get("nombre")
                rec_telefono = receptor.get("telefono")
                rec_correo = receptor.get("correo")
        except Exception:
            pass

        rec_nombre = rec_nombre or dte.receptor_nombre or None
        rec_num_doc = (rec_num_doc or dte.receptor_documento or None)
        if isinstance(rec_num_doc, str):
            rec_num_doc = rec_num_doc.replace("-", "").strip() or None

        invalidation_gen_code = str(uuid.uuid4()).upper()
        now_sv = el_salvador_now()
        dte_emision_sv = to_el_salvador(dte.fecha_emision)
        clean_nit = (tenant.nit or "").replace("-", "").strip()

        payload = {
            "identificacion": {
                "version": 3,
                "ambiente": tenant.ambiente,
                "codigoGeneracion": invalidation_gen_code,
                "fecEmi": now_sv.strftime("%Y-%m-%d"),
                "horEmi": now_sv.strftime("%H:%M:%S"),
                "fusion": None,
            },
            "emisor": {
                "nit": clean_nit,
                "nombre": tenant.nombre_emisor,
                "codEstableMH": tenant.cod_estable_mh or "M001",
                "codEstable": tenant.cod_estable_mh or "M001",
                "codPuntoVentaMH": tenant.cod_punto_venta_mh or "P001",
                "codPuntoVenta": tenant.cod_punto_venta_mh or "P001",
                "telefono": tenant.telefono or "",
                "correo": tenant.correo or "",
            },
            "documento": {
                "tipoDte": dte.tipo_dte,
                "codigoGeneracion": dte.codigo_generacion.upper(),
                "selloRecibido": dte.sello_recepcion,
                "numeroControl": dte.numero_control or None,
                "fecEmi": dte_emision_sv.strftime("%Y-%m-%d"),
                "codigoGeneracionR": codigo_generacion_r.upper() if codigo_generacion_r else None,
                "tipoDocumento": rec_tipo_doc,
                "numDocumento": rec_num_doc,
                "nombre": rec_nombre,
                "telefono": rec_telefono,
                "correo": rec_correo,
            },
            "motivo": {
                "tipoAnulacion": tipo_anulacion,
                "motivoAnulacion": motivo_anulacion or None,
                "nombreResponsable": nombre_responsable,
                "tipDocResponsable": tip_doc_responsable,
                "numDocResponsable": num_doc_responsable.replace("-", "").strip(),
                "nombreSolicita": nombre_solicita,
                "tipDocSolicita": tip_doc_solicita,
                "numDocSolicita": num_doc_solicita.replace("-", "").strip(),
            },
        }

        validate_mh_payload("invalidacion", payload)

        invalidation_json = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
        jws_signed = self.signer_service.sign_document(
            invalidation_json, cert_bytes, cert_password
        )

        event = EventoInvalidacion(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            dte_id=dte.id,
            tipo_anulacion=tipo_anulacion,
            motivo_anulacion=motivo_anulacion,
            nombre_responsable=nombre_responsable,
            tip_doc_responsable=tip_doc_responsable,
            num_doc_responsable=num_doc_responsable.replace("-", "").strip(),
            nombre_solicita=nombre_solicita,
            tip_doc_solicita=tip_doc_solicita,
            num_doc_solicita=num_doc_solicita.replace("-", "").strip(),
            estado="Pendiente",
            codigo_generacion_anulacion=invalidation_gen_code,
            invalidation_json_original=invalidation_json,
            invalidation_jws_firmado=jws_signed,
            codigo_generacion_r=codigo_generacion_r.upper() if codigo_generacion_r else None,
        )
        db.add(event)
        await db.commit()

        base_url = resolve_mh_base_url(tenant.ambiente)
        try:
            token = await self.token_manager.get_token(db, tenant.id)
            try:
                mh_resp = await self.api_client.transmit_invalidation(
                    base_url, token, tenant.ambiente, 1, jws_signed
                )
            except UnauthorizedHaciendaError:
                await self.token_manager.invalidate_token_async(db, tenant.id)
                fresh_token = await self.token_manager.get_token(
                    db, tenant.id, force_refresh=True
                )
                mh_resp = await self.api_client.transmit_invalidation(
                    base_url, fresh_token, tenant.ambiente, 1, jws_signed
                )

            if mh_resp.estado == "PROCESADO":
                event.estado = "Transmitido"
                event.sello_recepcion_anulacion = mh_resp.sello_recibido
                event.mensaje_respuesta = mh_resp.descripcion_msg
                dte.estado = "Invalidado"
                dte.updated_at = utc_now()
                dte.tenant = tenant
                await DteDeliveryService().send_invalidation_email(dte, event)
            else:
                event.estado = "Error"
                obs = f" - Obs: {'; '.join(mh_resp.observaciones)}" if mh_resp.observaciones else ""
                event.mensaje_respuesta = f"{mh_resp.descripcion_msg or 'RECHAZADO'}{obs}"
        except Exception as exc:
            event.estado = "Error"
            event.mensaje_respuesta = f"Transmission failed: {exc}"

        event.updated_at = utc_now()
        await db.commit()

        return {
            "invalidationId": event.id,
            "codigoGeneracionAnulacion": event.codigo_generacion_anulacion,
            "estado": event.estado,
            "selloRecepcion": event.sello_recepcion_anulacion,
            "mensajeRespuesta": event.mensaje_respuesta,
        }
