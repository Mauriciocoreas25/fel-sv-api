import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import Field

from app.schemas.tenant import CamelModel


class EretDocumentoRelacionadoInput(CamelModel):
    tipo_documento: str = Field(..., pattern=r"^(01|11|14)$")
    codigo_generacion: str = Field(..., min_length=36, max_length=36)
    fecha_emision: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")


class EretDocumentoReceptorInput(CamelModel):
    tipo_documento: str | None = None
    num_documento: str | None = None
    nombre: str | None = None
    cod_pais: str | None = None
    nombre_pais: str | None = None
    telefono: str | None = None
    correo: str | None = None


class EretItemInput(CamelModel):
    tipo_item: int = Field(default=1, ge=1, le=4)
    codigo_generacion: str | None = None
    cantidad: float = Field(..., gt=0, le=1_000_000)
    precio_uni: float = Field(..., ge=0, le=10_000_000)
    descripcion: str = Field(..., min_length=1, max_length=1000)
    codigo: str | None = None
    uni_medida: int = Field(default=59, ge=1, le=99)
    monto_descu: float = Field(default=0.0, ge=0)
    cod_tributo: str | None = None
    venta_no_suj: float = Field(default=0.0, ge=0)
    venta_exenta: float = Field(default=0.0, ge=0)
    venta_gravada: float = Field(default=0.0, ge=0)
    compra: float = Field(default=0.0, ge=0)
    tributos: list[str] | None = None
    psv: float = Field(default=0.0, ge=0)
    no_gravado: float = Field(default=0.0, ge=0)
    seguro: float = Field(default=0.0, ge=0)
    flete: float = Field(default=0.0, ge=0)
    iva_rete: float = Field(default=0.0, ge=0)
    rete_renta: float = Field(default=0.0, ge=0)


class EmitEretRequest(CamelModel):
    """Solicitud para emitir un Evento de Retorno (ERET, tipoEvento '18' v1)."""

    documentos_relacionados: list[EretDocumentoRelacionadoInput] = Field(..., min_length=1)
    documento_receptor: EretDocumentoReceptorInput | None = None
    items: list[EretItemInput] = Field(..., min_length=1)
    fusion: str | None = None
    recinto_fiscal: str | None = None
    tipo_regimen: str | None = None
    regimen: str | None = None
    tipo_item_expor: int | None = None
    venta_tercero: dict[str, Any] | None = None
    compra_tercero: dict[str, Any] | None = None
    apendice: list[dict[str, str]] | None = None


class EopItemInput(CamelModel):
    codigo_generacion_ref: str | None = None
    tipo_documento: str = Field(..., pattern=r"^(02|97)$")
    num_documento: str | None = None
    fecha_emision: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    cantidad: int = Field(default=1, ge=1, le=1_000_000)
    descripcion: str = Field(..., min_length=1, max_length=1000)
    doc_del: str | None = None
    doc_al: str | None = None
    precio_uni: float = Field(default=0.0, ge=0, le=10_000_000)
    venta_no_suj: float = Field(default=0.0, ge=0)
    venta_exenta: float = Field(default=0.0, ge=0)
    venta_gravada: float = Field(default=0.0, ge=0)
    tributos: list[str] | None = None


class EmitEopRequest(CamelModel):
    """Solicitud para emitir un Evento de Operaciones Especiales (EOP, tipoEvento '17' v1)."""

    items: list[EopItemInput] = Field(..., min_length=1)
    apendice: list[dict[str, str]] | None = None


class EmitEventResponse(CamelModel):
    event_id: uuid.UUID
    tipo_evento: str
    codigo_generacion: str
    estado: str
    monto_total: Decimal
    sello_recepcion: str | None = None
    mensaje_respuesta: str | None = None
    es_contingencia: bool = False
    jws_signed: str | None = None


class EventListItemResponse(CamelModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    tipo_dte: str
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
    created_at: datetime


class ConsultDteRequest(CamelModel):
    tipo_dte: str = Field(..., pattern=r"^(01|03|04|05|06|07|08|09|11|14|15|17|18)$")
    codigo_generacion: str = Field(..., min_length=36, max_length=36)


class ConsultDteResponse(CamelModel):
    estado: str
    codigo_generacion: str | None = None
    sello_recibido: str | None = None
    fh_procesamiento: str | None = None
    clasifica_msg: str | None = None
    codigo_msg: str | None = None
    descripcion_msg: str | None = None
    observaciones: list[str] = Field(default_factory=list)
