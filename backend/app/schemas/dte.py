import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import Field

from app.schemas.tenant import CamelModel


class EmitDteRequest(CamelModel):
    raw_dte_json: str
    tipo_dte: str = ""
    numero_control: str = ""
    receptor_documento: str = ""
    receptor_nombre: str = ""
    monto_total: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))


class EmitDteResponse(CamelModel):
    dte_id: uuid.UUID
    codigo_generacion: str
    numero_control: str | None = None
    estado: str
    sello_recepcion: str | None = None
    mensaje_respuesta: str | None = None
    es_contingencia: bool = False
    jws_signed: str | None = None
    email_sent: bool = False
    email_destinatario: str | None = None
    public_pdf_url: str | None = None
    public_json_url: str | None = None


class DteItemResponse(CamelModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    tipo_dte: str
    numero_control: str | None = None
    codigo_generacion: str
    fecha_emision: datetime
    monto_total: Decimal
    receptor_documento: str
    receptor_nombre: str
    estado: str
    sello_recepcion: str | None = None
    fecha_recepcion: datetime | None = None
    mensaje_respuesta: str | None = None
    es_contingencia: bool
    contingencia_id: uuid.UUID | None = None
    email_destinatario: str | None = None
    email_enviado_at: datetime | None = None
    email_error: str | None = None
    created_at: datetime


class SendDteEmailRequest(CamelModel):
    email: str | None = None


class SendDteEmailResponse(CamelModel):
    sent: bool
    recipient: str | None = None
    provider: str = "none"
    error: str | None = None
    email_enviado_at: datetime | None = None


class PublicDownloadLinksResponse(CamelModel):
    codigo_generacion: str
    token: str
    pdf_url: str
    json_url: str
    ticket_url: str
