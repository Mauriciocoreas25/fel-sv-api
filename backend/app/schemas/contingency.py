import uuid
from datetime import datetime

from app.schemas.tenant import CamelModel


class StartContingencyRequest(CamelModel):
    codigo_motivo: str
    descripcion_motivo: str


class ContingencyEventResponse(CamelModel):
    id: uuid.UUID
    codigo_motivo: str
    descripcion_motivo: str
    fecha_inicio: datetime
    fecha_fin: datetime | None = None
    estado: str
    sello_recepcion_contingencia: str | None = None
    mensaje_respuesta: str | None = None
