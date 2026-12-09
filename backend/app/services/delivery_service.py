"""Servicio de Entrega Legal al Receptor conforme a la Normativa DTE 2.0 (Sección 11, págs. 23-25).

Cumple las dos vías oficiales permitidas por el Ministerio de Hacienda de El Salvador:
1. Envío electrónico automático por correo (Resend HTTP API o SMTP TLS/SSL) adjuntando:
   - Archivo DTE oficial `.json` (con `firmaElectronica` y `selloRecibido` en la raíz)
   - Representación Gráfica `.pdf` (A4 con QR oficial del MH)
   Aplica tanto para DTEs (`01`..`15`), Evento de Retorno (`18`) como Evento de Invalidación v3.
2. Enlace público seguro de autogestión firmado con HMAC-SHA256 (`/public/dte/{codGen}?token=...`)
   para consumidores finales que no proporcionen correo electrónico (Aviso Mandatario DGII).
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
from email.message import EmailMessage
import hashlib
import hmac
import html
import json
import logging
import re
import smtplib
import uuid
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.core.timezone import to_el_salvador
from app.models.dte import Dte
from app.models.invalidation import EventoInvalidacion
from app.services.report_service import DTE_TITLES_A4, DteReportService

logger = logging.getLogger(__name__)

# Validación estricta de correo (impide inyección de cabeceras SMTP con \r o \n)
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,253}\.[A-Za-z]{2,24}$")


@dataclass
class DeliveryResult:
    sent: bool
    recipient: str | None = None
    provider: str = "none"
    error: str | None = None


def validate_email_address(email: str | None) -> str | None:
    """Normaliza y valida un correo electrónico rechazando saltos de línea e inyección de headers."""
    if not email:
        return None
    cleaned = email.strip()
    if "\r" in cleaned or "\n" in cleaned or len(cleaned) > 254:
        return None
    if not _EMAIL_RE.match(cleaned):
        return None
    return cleaned


def _derive_public_token_key(settings: Settings) -> bytes:
    master = bytes.fromhex(settings.master_encryption_key)
    return hmac.new(master, b"felsv-public-dte-download-v1", hashlib.sha256).digest()


def generate_public_download_token(
    tenant_id: uuid.UUID,
    codigo_generacion: str,
    settings: Settings | None = None,
) -> str:
    """Genera un token HMAC-SHA256 infalsificable para descarga pública de un DTE específico."""
    cfg = settings or get_settings()
    key = _derive_public_token_key(cfg)
    msg = f"{tenant_id}:{codigo_generacion.upper()}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()[:32]


def verify_public_download_token(
    tenant_id: uuid.UUID,
    codigo_generacion: str,
    token: str | None,
    settings: Settings | None = None,
) -> bool:
    """Verifica en tiempo constante un token HMAC de descarga pública."""
    if not token or not isinstance(token, str):
        return False
    expected = generate_public_download_token(tenant_id, codigo_generacion, settings=settings)
    return hmac.compare_digest(token.strip(), expected)


def build_public_download_urls(
    dte: Dte,
    *,
    base_url: str | None = None,
    settings: Settings | None = None,
) -> dict[str, str]:
    """Construye los enlaces públicos firmados (JSON, PDF A4 y Ticket) para el receptor."""
    cfg = settings or get_settings()
    token = generate_public_download_token(dte.tenant_id, dte.codigo_generacion, settings=cfg)
    prefix = (base_url if base_url is not None else cfg.public_base_url).rstrip("/")
    cod = dte.codigo_generacion.upper()
    return {
        "token": token,
        "pdfUrl": f"{prefix}/public/dte/{cod}?token={token}&format=pdf",
        "jsonUrl": f"{prefix}/public/dte/{cod}?token={token}&format=json",
        "ticketUrl": f"{prefix}/public/dte/{cod}?token={token}&format=ticket",
    }


def build_official_dte_json_bytes(dte: Dte) -> bytes:
    """Arma el Archivo DTE oficial (Sec. 6.5 Manual Técnico v2.0) con firma y sello en raíz."""
    payload = json.loads(dte.dte_json_original)
    payload["firmaElectronica"] = dte.dte_jws_firmado
    payload["selloRecibido"] = dte.sello_recepcion
    return json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")


def build_official_invalidation_json_bytes(event: EventoInvalidacion) -> bytes:
    """Arma el Archivo de Evento de Invalidación oficial con firma y sello en raíz."""
    payload = json.loads(event.invalidation_json_original or "{}")
    payload["firmaElectronica"] = event.invalidation_jws_firmado
    payload["selloRecibido"] = event.sello_recepcion_anulacion
    return json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")


def extract_recipient_email(dte: Dte) -> str | None:
    """Extrae y valida el correo electrónico del receptor desde el JSON del DTE o Evento ERET."""
    try:
        root = json.loads(dte.dte_json_original)
    except Exception:
        return None
    block = root.get("documento") if dte.tipo_dte == "18" else root.get("receptor")
    if isinstance(block, dict):
        return validate_email_address(block.get("correo"))
    return None


class DteDeliveryService:
    """Despacha DTEs, Eventos de Retorno e Invalidaciones por correo (Resend o SMTP)."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def _effective_provider(self) -> str:
        if not self.settings.email_enabled:
            return "none"
        provider = (self.settings.email_provider or "none").strip().lower()
        return provider if provider in ("resend", "smtp") else "none"

    async def send_dte_email(
        self,
        dte: Dte,
        *,
        recipient_email: str | None = None,
        public_base_url: str | None = None,
    ) -> DeliveryResult:
        """Envía el `.json` oficial y `.pdf` A4 del DTE/ERET al correo del receptor."""
        provider = self._effective_provider()
        target_email = (
            validate_email_address(recipient_email)
            if recipient_email is not None
            else extract_recipient_email(dte)
        )
        if recipient_email is not None and not target_email:
            return DeliveryResult(
                sent=False,
                recipient=None,
                provider=provider,
                error="El correo electrónico proporcionado no tiene un formato válido.",
            )
        if not target_email:
            return DeliveryResult(
                sent=False,
                recipient=None,
                provider=provider,
                error=None,  # Cliente sin correo (permitido por Aviso Mandatario DGII)
            )
        if provider == "none":
            return DeliveryResult(
                sent=False,
                recipient=target_email,
                provider="none",
                error="Envío automático de correo desactivado (EMAIL_ENABLED=false).",
            )

        try:
            json_bytes = build_official_dte_json_bytes(dte)
            pdf_bytes = DteReportService().generate_pdf(dte)
        except Exception as exc:
            logger.error("Error generando adjuntos JSON/PDF para DTE %s: %s", dte.id, exc)
            return DeliveryResult(
                sent=False,
                recipient=target_email,
                provider=provider,
                error=f"Error generando adjuntos: {exc}",
            )

        emisor_name = dte.tenant.nombre_emisor if dte.tenant else "Emisor DTE"
        ambiente = dte.tenant.ambiente if dte.tenant else "00"
        doc_title = DTE_TITLES_A4.get(dte.tipo_dte, "DOCUMENTO TRIBUTARIO ELECTRÓNICO")
        fecha_sv = to_el_salvador(dte.fecha_emision).strftime("%d/%m/%Y %H:%M:%S")
        links = build_public_download_urls(dte, base_url=public_base_url, settings=self.settings)

        sandbox_notice_html = (
            "<p style='background:#fef2f2;color:#991b1b;padding:10px;border-radius:6px;'>"
            "<strong>AVISO AMBIENTE DE PRUEBAS:</strong> Este documento fue emitido en ambiente de "
            "pruebas del Ministerio de Hacienda y carece de valor legal.</p>"
            if ambiente == "00"
            else ""
        )
        link_block_html = (
            f"<p>También puede descargar sus archivos en cualquier momento desde estos enlaces seguros:<br>"
            f"• <a href='{html.escape(links['pdfUrl'])}'>Descargar Representación Gráfica (PDF)</a><br>"
            f"• <a href='{html.escape(links['jsonUrl'])}'>Descargar Archivo DTE Oficial (JSON)</a></p>"
            if links["pdfUrl"].startswith("http")
            else ""
        )

        subject = f"{doc_title} — {emisor_name} ({dte.codigo_generacion[:8]})"
        html_body = (
            f"<div style='font-family:Arial,sans-serif;max-width:620px;color:#111827;'>"
            f"<h2 style='color:#0D47A1;margin-bottom:4px;'>{html.escape(emisor_name)}</h2>"
            f"<p style='margin-top:0;color:#4b5563;'>Entrega electrónica conforme a Normativa DTE 2.0 (El Salvador)</p>"
            f"{sandbox_notice_html}"
            f"<p>Estimado/a <strong>{html.escape(dte.receptor_nombre or 'Cliente')}</strong>,</p>"
            f"<p>Adjunto encontrará su <strong>Archivo DTE oficial (.json)</strong> y su "
            f"<strong>Representación Gráfica (.pdf)</strong> correspondientes a:</p>"
            f"<table style='border-collapse:collapse;width:100%;font-size:13px;margin:12px 0;'>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e5e7eb;'><strong>Documento:</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e5e7eb;'>{html.escape(doc_title)} ({html.escape(dte.tipo_dte)})</td></tr>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e5e7eb;'><strong>No. Control:</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e5e7eb;'>{html.escape(dte.numero_control or 'N/A (Evento DTE 2.0)')}</td></tr>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e5e7eb;'><strong>Código Generación:</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e5e7eb;'><code>{html.escape(dte.codigo_generacion)}</code></td></tr>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e5e7eb;'><strong>Sello de Recepción MH:</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e5e7eb;'><code>{html.escape(dte.sello_recepcion or 'Pendiente (Contingencia)')}</code></td></tr>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e5e7eb;'><strong>Fecha Emisión:</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e5e7eb;'>{fecha_sv}</td></tr>"
            f"<tr><td style='padding:6px;'><strong>Monto Total:</strong></td>"
            f"<td style='padding:6px;'><strong>${float(dte.monto_total):.2f} USD</strong></td></tr>"
            f"</table>"
            f"{link_block_html}"
            f"<p style='font-size:11px;color:#6b7280;'>Conserve el archivo JSON original firmado y sellado para sus registros contables y declaraciones tributarias.</p>"
            f"</div>"
        )
        text_body = (
            f"{emisor_name} — {doc_title}\n"
            f"No. Control: {dte.numero_control or 'N/A'}\n"
            f"Código Generación: {dte.codigo_generacion}\n"
            f"Sello MH: {dte.sello_recepcion or 'Pendiente (Contingencia)'}\n"
            f"Fecha: {fecha_sv}\n"
            f"Monto Total: ${float(dte.monto_total):.2f} USD\n\n"
            f"Adjuntos: Archivo DTE (.json) y Representación Gráfica (.pdf)."
        )

        attachments = [
            (f"DTE_{dte.codigo_generacion}.json", "application/json", json_bytes),
            (f"DTE_{dte.codigo_generacion}.pdf", "application/pdf", pdf_bytes),
        ]

        return await self._dispatch(
            provider=provider,
            to_email=target_email,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            attachments=attachments,
        )

    async def send_invalidation_email(
        self,
        dte: Dte,
        event: EventoInvalidacion,
        *,
        recipient_email: str | None = None,
    ) -> DeliveryResult:
        """Notifica al receptor la invalidación del DTE adjuntando el JSON oficial de Invalidación v3."""
        provider = self._effective_provider()
        target_email = (
            validate_email_address(recipient_email)
            if recipient_email is not None
            else extract_recipient_email(dte)
        )
        if not target_email or provider == "none":
            return DeliveryResult(sent=False, recipient=target_email, provider=provider, error=None)

        emisor_name = dte.tenant.nombre_emisor if dte.tenant else "Emisor DTE"
        inv_json_bytes = build_official_invalidation_json_bytes(event)
        subject = f"Evento de Invalidación DTE — {emisor_name} ({dte.codigo_generacion[:8]})"
        html_body = (
            f"<div style='font-family:Arial,sans-serif;max-width:620px;color:#111827;'>"
            f"<h2 style='color:#B91C1C;'>Notificación de Invalidación de DTE</h2>"
            f"<p>Le informamos que <strong>{html.escape(emisor_name)}</strong> ha procesado el "
            f"Evento de Invalidación ante el Ministerio de Hacienda para el siguiente documento:</p>"
            f"<ul>"
            f"<li><strong>Código de Generación DTE:</strong> <code>{html.escape(dte.codigo_generacion)}</code></li>"
            f"<li><strong>Código Evento Invalidación:</strong> <code>{html.escape(event.codigo_generacion_anulacion or '')}</code></li>"
            f"<li><strong>Sello Invalidación MH:</strong> <code>{html.escape(event.sello_recepcion_anulacion or '')}</code></li>"
            f"<li><strong>Motivo:</strong> {html.escape(event.motivo_anulacion or '')}</li>"
            f"</ul>"
            f"<p>Se adjunta el archivo JSON oficial firmado y sellado del Evento de Invalidación.</p>"
            f"</div>"
        )
        text_body = (
            f"Notificación de Invalidación DTE — {emisor_name}\n"
            f"DTE Código Generación: {dte.codigo_generacion}\n"
            f"Sello Invalidación MH: {event.sello_recepcion_anulacion or ''}\n"
            f"Motivo: {event.motivo_anulacion or ''}\n"
        )
        attachments = [
            (
                f"INVALIDACION_{event.codigo_generacion_anulacion or dte.codigo_generacion}.json",
                "application/json",
                inv_json_bytes,
            )
        ]
        return await self._dispatch(
            provider=provider,
            to_email=target_email,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            attachments=attachments,
        )

    async def _dispatch(
        self,
        *,
        provider: str,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str,
        attachments: list[tuple[str, str, bytes]],
    ) -> DeliveryResult:
        try:
            if provider == "resend":
                await self._send_via_resend(to_email, subject, text_body, html_body, attachments)
            elif provider == "smtp":
                await asyncio.to_thread(
                    self._send_via_smtp_sync, to_email, subject, text_body, html_body, attachments
                )
            else:
                return DeliveryResult(
                    sent=False,
                    recipient=to_email,
                    provider=provider,
                    error=f"Proveedor de correo no soportado: {provider}",
                )
            return DeliveryResult(sent=True, recipient=to_email, provider=provider, error=None)
        except Exception as exc:
            logger.warning("Fallo enviando correo DTE a %s (%s): %s", to_email, provider, exc)
            return DeliveryResult(sent=False, recipient=to_email, provider=provider, error=str(exc))

    async def _send_via_resend(
        self,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str,
        attachments: list[tuple[str, str, bytes]],
    ) -> None:
        if not self.settings.resend_api_key.strip():
            raise RuntimeError("RESEND_API_KEY no está configurada.")

        from_header = (
            f"{self.settings.email_from_name} <{self.settings.email_from}>"
            if self.settings.email_from_name
            else self.settings.email_from
        )
        payload: dict[str, Any] = {
            "from": from_header,
            "to": [to_email],
            "subject": subject,
            "text": text_body,
            "html": html_body,
            "attachments": [
                {
                    "filename": filename,
                    "content": base64.b64encode(content).decode("ascii"),
                }
                for filename, _mime, content in attachments
            ],
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {self.settings.resend_api_key.strip()}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            if not resp.is_success:
                raise RuntimeError(f"Resend API HTTP {resp.status_code}: {resp.text}")

    def _send_via_smtp_sync(
        self,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str,
        attachments: list[tuple[str, str, bytes]],
    ) -> None:
        if not self.settings.smtp_host.strip():
            raise RuntimeError("SMTP_HOST no está configurado.")

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = (
            f"{self.settings.email_from_name} <{self.settings.email_from}>"
            if self.settings.email_from_name
            else self.settings.email_from
        )
        msg["To"] = to_email
        msg.set_content(text_body)
        msg.add_alternative(html_body, subtype="html")

        for filename, mime_type, content in attachments:
            maintype, subtype = mime_type.split("/", 1)
            msg.add_attachment(content, maintype=maintype, subtype=subtype, filename=filename)

        port = int(self.settings.smtp_port)
        if port == 465:
            with smtplib.SMTP_SSL(self.settings.smtp_host, port, timeout=15) as server:
                if self.settings.smtp_user:
                    server.login(self.settings.smtp_user, self.settings.smtp_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(self.settings.smtp_host, port, timeout=15) as server:
                if self.settings.smtp_use_tls:
                    server.starttls()
                if self.settings.smtp_user:
                    server.login(self.settings.smtp_user, self.settings.smtp_password)
                server.send_message(msg)
