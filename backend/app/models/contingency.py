import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.timezone import utc_now


class EventoContingencia(Base):
    """Registro de eventos de contingencia declarados por un Tenant."""

    __tablename__ = "eventos_contingencia"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    codigo_motivo: Mapped[str] = mapped_column(String(2), nullable=False)  # CAT-005 (1..5)
    descripcion_motivo: Mapped[str] = mapped_column(String(500), nullable=False)
    fecha_inicio: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    fecha_fin: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    estado: Mapped[str] = mapped_column(
        String(20), nullable=False, default="Pendiente", index=True
    )  # Pendiente | Transmitido | Error
    sello_recepcion_contingencia: Mapped[str | None] = mapped_column(String(60), nullable=True)
    mensaje_respuesta: Mapped[str | None] = mapped_column(String(2000), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    tenant = relationship("Tenant", lazy="joined")
