import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.timezone import utc_now


class EventoInvalidacion(Base):
    """Evento de anulación / invalidación de un DTE transmitido ante el MH."""

    __tablename__ = "eventos_invalidacion"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dte_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("dtes.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    tipo_anulacion: Mapped[int] = mapped_column(Integer, nullable=False)  # CAT-024
    motivo_anulacion: Mapped[str] = mapped_column(String(250), nullable=False)
    nombre_responsable: Mapped[str] = mapped_column(String(100), nullable=False)
    tip_doc_responsable: Mapped[str] = mapped_column(String(2), nullable=False)
    num_doc_responsable: Mapped[str] = mapped_column(String(20), nullable=False)
    nombre_solicita: Mapped[str] = mapped_column(String(100), nullable=False)
    tip_doc_solicita: Mapped[str] = mapped_column(String(2), nullable=False)
    num_doc_solicita: Mapped[str] = mapped_column(String(20), nullable=False)

    estado: Mapped[str] = mapped_column(String(20), nullable=False, default="Pendiente")
    sello_recepcion_anulacion: Mapped[str | None] = mapped_column(String(60), nullable=True)
    codigo_generacion_anulacion: Mapped[str | None] = mapped_column(String(36), nullable=True)
    invalidation_json_original: Mapped[str | None] = mapped_column(Text, nullable=True)
    invalidation_jws_firmado: Mapped[str | None] = mapped_column(Text, nullable=True)
    mensaje_respuesta: Mapped[str | None] = mapped_column(Text, nullable=True)
    codigo_generacion_r: Mapped[str | None] = mapped_column(String(36), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    tenant = relationship("Tenant", lazy="select")
    dte = relationship("Dte", lazy="select")
