import base64
import json
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import EncryptionService
from app.core.timezone import el_salvador_now, to_el_salvador, utc_now
from app.models.contingency import EventoContingencia
from app.models.dte import Dte
from app.models.tenant import Tenant
from app.services.delivery_service import DteDeliveryService
from app.services.hacienda_client import HaciendaApiClient, resolve_mh_base_url
from app.services.schema_validator import validate_mh_payload
from app.services.signer import DteSignerService
from app.services.token_manager import HaciendaTokenManager

logger = logging.getLogger(__name__)


async def process_pending_contingencies_async(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID | None = None,
    max_dtes: int | None = None,
    encryption_service: EncryptionService | None = None,
    signer_service: DteSignerService | None = None,
    api_client: HaciendaApiClient | None = None,
    token_manager: HaciendaTokenManager | None = None,
) -> dict[str, int]:
    """Procesa contingencias cerradas (Pendiente/Transmitido/Error) y transmite sus DTEs diferidos.

    Desacoplado de Celery para ejecutarse tanto en:
    - Workers Celery + Redis (despliegue comercial en VPS/Cloud)
    - Modo Serverless HTTP/Cron (Vercel + Supabase Free, sin Redis ni Celery)

    Salvaguardas MH implementadas:
    1. Reintento automático de contingencias en estado `Error`.
    2. Idempotencia ante respuesta 'Ya existe evento de contingencia'.
    3. Refirmado en caliente si faltan `tipoModelo=2`, `tipoOperacion=2`, `tipoContingencia` o `motivoContin`.
    4. Límite de lote `max_dtes` para evitar timeouts en Vercel Hobby/Pro.
    """
    enc = encryption_service or EncryptionService()
    signer = signer_service or DteSignerService()
    client = api_client or HaciendaApiClient()
    tok_mgr = token_manager or HaciendaTokenManager(enc, client)

    query = select(EventoContingencia).where(
        EventoContingencia.fecha_fin.is_not(None),
        EventoContingencia.estado.in_(["Pendiente", "Transmitido", "Error"]),
    )
    if tenant_id is not None:
        query = query.where(EventoContingencia.tenant_id == tenant_id)
    query = query.order_by(EventoContingencia.fecha_inicio.asc())

    cont_res = await db.execute(query)
    closed_contingencies = list(cont_res.scalars().all())

    stats = {"events_processed": 0, "dtes_transmitted": 0, "dtes_rejected": 0}
    processed_dte_count = 0

    for contingency in closed_contingencies:
        if max_dtes is not None and processed_dte_count >= max_dtes:
            break

        tenant_res = await db.execute(
            select(Tenant).where(
                Tenant.id == contingency.tenant_id, Tenant.is_active.is_(True)
            )
        )
        tenant = tenant_res.scalar_one_or_none()
        if tenant is None:
            logger.warning(
                "Tenant %s inactivo. Omitiendo contingencia %s.",
                contingency.tenant_id,
                contingency.id,
            )
            continue

        dtes_res = await db.execute(
            select(Dte)
            .where(
                Dte.contingencia_id == contingency.id,
                Dte.estado == "Contingencia_Pendiente",
            )
            .order_by(Dte.fecha_emision.asc())
        )
        dtes = list(dtes_res.scalars().all())

        if not dtes:
            if contingency.estado != "Transmitido":
                contingency.estado = "Transmitido"
                contingency.updated_at = utc_now()
                await db.commit()
            continue

        try:
            cert_b64 = enc.decrypt(tenant.certificado_firma_encrypted, tenant.id)
            cert_bytes = base64.b64decode(cert_b64)
            cert_pwd_bytes = base64.b64decode(tenant.certificado_password_encrypted)
            cert_pwd = enc.decrypt(cert_pwd_bytes, tenant.id)

            tipo_cont = int(contingency.codigo_motivo)
            if not (1 <= tipo_cont <= 5):
                raise ValueError(
                    f"Código de motivo de contingencia inválido: {contingency.codigo_motivo}"
                )

            for field_val, label in [
                (tenant.nombre_responsable, "nombre del responsable"),
                (tenant.tipo_doc_responsable, "tipo de documento del responsable"),
                (tenant.numero_doc_responsable, "número de documento del responsable"),
                (tenant.telefono, "teléfono del emisor"),
                (tenant.correo, "correo del emisor"),
            ]:
                if not (field_val or "").strip():
                    raise ValueError(
                        f"El {label} es obligatorio para transmitir la contingencia."
                    )

            local_inicio = to_el_salvador(contingency.fecha_inicio)
            local_fin = to_el_salvador(contingency.fecha_fin)
            local_tx = el_salvador_now()

            detail_list = [
                {
                    "noItem": idx,
                    "tipoDoc": dte.tipo_dte,
                    "codigoGeneracion": dte.codigo_generacion.upper(),
                }
                for idx, dte in enumerate(dtes, start=1)
            ]

            clean_nit = (tenant.nit or "").replace("-", "").strip()
            event_payload = {
                "identificacion": {
                    "version": 4,
                    "ambiente": tenant.ambiente,
                    "codigoGeneracion": str(uuid.uuid4()).upper(),
                    "fTransmision": local_tx.strftime("%Y-%m-%d"),
                    "hTransmision": local_tx.strftime("%H:%M:%S"),
                },
                "emisor": {
                    "nit": clean_nit,
                    "nombre": tenant.nombre_emisor,
                    "nombreResponsable": tenant.nombre_responsable,
                    "tipoDocResponsable": tenant.tipo_doc_responsable,
                    "numeroDocResponsable": (tenant.numero_doc_responsable or "")
                    .replace("-", "")
                    .strip(),
                    "tipoEstablecimiento": tenant.tipo_establecimiento or "01",
                    "codEstableMH": tenant.cod_estable_mh or "0000",
                    "codPuntoVentaMH": tenant.cod_punto_venta_mh or "0000",
                    "telefono": tenant.telefono,
                    "correo": tenant.correo,
                },
                "detalleDTE": detail_list,
                "motivo": {
                    "fInicio": local_inicio.strftime("%Y-%m-%d"),
                    "fFin": local_fin.strftime("%Y-%m-%d"),
                    "hInicio": local_inicio.strftime("%H:%M:%S"),
                    "hFin": local_fin.strftime("%H:%M:%S"),
                    "tipoContingencia": tipo_cont,
                    "motivoContingencia": contingency.descripcion_motivo,
                },
            }

            validate_mh_payload("contingencia", event_payload)
            event_json = json.dumps(event_payload, separators=(",", ":"), ensure_ascii=False)
            signed_event_jws = signer.sign_document(event_json, cert_bytes, cert_pwd)

            token = await tok_mgr.get_token(db, tenant.id)
            base_url = resolve_mh_base_url(tenant.ambiente)

            event_processed = contingency.estado == "Transmitido"
            if not event_processed:
                event_resp = await client.transmit_contingency_event(
                    base_url, token, clean_nit, signed_event_jws
                )
                already_registered = event_resp.estado != "PROCESADO" and any(
                    "ya existe envento de contingencia" in obs.lower()
                    or "ya existe evento de contingencia" in obs.lower()
                    for obs in event_resp.observaciones
                )

                if event_resp.estado == "PROCESADO" or already_registered:
                    contingency.estado = "Transmitido"
                    if event_resp.estado == "PROCESADO":
                        contingency.sello_recepcion_contingencia = event_resp.sello_recibido
                    contingency.mensaje_respuesta = event_resp.descripcion_msg
                    contingency.updated_at = utc_now()
                    await db.commit()
                    event_processed = True
                    stats["events_processed"] += 1
                else:
                    contingency.estado = "Error"
                    obs_txt = (
                        "; ".join(event_resp.observaciones) if event_resp.observaciones else ""
                    )
                    contingency.mensaje_respuesta = (
                        f"{event_resp.descripcion_msg or 'RECHAZADO'} {obs_txt}".strip()
                    )
                    contingency.updated_at = utc_now()
                    await db.commit()
                    logger.warning(
                        "Contingencia %s rechazada por MH: %s",
                        contingency.id,
                        contingency.mensaje_respuesta,
                    )

            if event_processed:
                for dte in dtes:
                    if max_dtes is not None and processed_dte_count >= max_dtes:
                        break
                    try:
                        final_jws = dte.dte_jws_firmado or ""
                        dte_dict = json.loads(dte.dte_json_original)
                        ident = dte_dict.get("identificacion") or {}
                        expected_motivo = (
                            (contingency.descripcion_motivo or "Otro motivo de contingencia")
                            if (dte.tipo_dte != "18" or tipo_cont == 5)
                            else None
                        )
                        needs_resign = (
                            ident.get("tipoOperacion") != 2
                            or ident.get("tipoModelo") != 2
                            or ident.get("tipoContingencia") != tipo_cont
                            or ident.get("motivoContin") != expected_motivo
                        )
                        if needs_resign or not final_jws:
                            ident["tipoModelo"] = 2
                            ident["tipoOperacion"] = 2
                            ident["tipoContingencia"] = tipo_cont
                            ident["motivoContin"] = expected_motivo
                            dte_dict["identificacion"] = ident
                            updated_json = json.dumps(
                                dte_dict, separators=(",", ":"), ensure_ascii=False
                            )
                            final_jws = signer.sign_document(updated_json, cert_bytes, cert_pwd)
                            dte.dte_json_original = updated_json
                            dte.dte_jws_firmado = final_jws

                        dte_resp = await client.transmit_dte(
                            base_url=base_url,
                            token=token,
                            ambiente=tenant.ambiente,
                            id_envio=1,
                            tipo_dte=dte.tipo_dte,
                            codigo_generacion=dte.codigo_generacion,
                            jws_document=final_jws,
                        )
                        if dte_resp.estado == "PROCESADO":
                            dte.estado = "Transmitido"
                            dte.sello_recepcion = dte_resp.sello_recibido
                            dte.fecha_recepcion = utc_now()
                            dte.mensaje_respuesta = dte_resp.descripcion_msg
                            dte.tenant = tenant
                            delivery = await DteDeliveryService().send_dte_email(dte)
                            if delivery.recipient:
                                dte.email_destinatario = delivery.recipient
                            if delivery.sent:
                                dte.email_enviado_at = utc_now()
                                dte.email_error = None
                            elif delivery.error and delivery.provider != "none":
                                dte.email_error = delivery.error
                            stats["dtes_transmitted"] += 1
                        else:
                            dte.estado = "Rechazado"
                            obs = (
                                f" - Obs: {'; '.join(dte_resp.observaciones)}"
                                if dte_resp.observaciones
                                else ""
                            )
                            dte.mensaje_respuesta = (
                                f"{dte_resp.descripcion_msg or 'RECHAZADO'}{obs}"
                            )
                            stats["dtes_rejected"] += 1

                        dte.updated_at = utc_now()
                        await db.commit()
                        processed_dte_count += 1
                    except Exception as exc:
                        logger.error("Fallo transmitiendo DTE diferido %s: %s", dte.id, exc)
                        break
        except Exception as exc:
            logger.error("Error procesando contingencia %s: %s", contingency.id, exc)

    return stats
