import uuid

from app.schemas.tenant import CamelModel


class InvalidateDteRequest(CamelModel):
    dte_id: uuid.UUID
    tipo_anulacion: int
    motivo_anulacion: str
    nombre_responsable: str
    tip_doc_responsable: str
    num_doc_responsable: str
    nombre_solicita: str
    tip_doc_solicita: str
    num_doc_solicita: str
    codigo_generacion_r: str | None = None


class InvalidateDteResponse(CamelModel):
    invalidation_id: uuid.UUID
    codigo_generacion_anulacion: str | None = None
    estado: str
    sello_recepcion: str | None = None
    mensaje_respuesta: str | None = None
