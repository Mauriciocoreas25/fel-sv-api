import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Numeric, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.timezone import utc_now


class Dte(Base):
    """Documento Tributario Electrónico (DTE) emitido y/o en cola diferida."""

    __tablename__ = "dtes"
    __table_args__ = (
        Index("ix_dtes_tenant_estado", "tenant_id", "estado"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    tipo_dte: Mapped[str] = mapped_column(String(2), nullable=False)  # 01,03,04,05,06,07,08,09,11,14,15,17(EOP),18(ERET)
    numero_control: Mapped[str | None] = mapped_column(String(50), nullable=True)
    codigo_generacion: Mapped[str] = mapped_column(String(36), nullable=False, unique=True, index=True)
    fecha_emision: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    monto_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    receptor_documento: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    receptor_nombre: Mapped[str] = mapped_column(String(250), nullable=False, default="")
    estado: Mapped[str] = mapped_column(
        String(30), nullable=False, default="Creado"
    )  # Creado | Firmado | Transmitido | Rechazado | Contingencia_Pendiente | Invalidado

    dte_json_original: Mapped[str] = mapped_column(Text, nullable=False)
    dte_jws_firmado: Mapped[str | None] = mapped_column(Text, nullable=True)
    sello_recepcion: Mapped[str | None] = mapped_column(String(60), nullable=True)
    fecha_recepcion: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mensaje_respuesta: Mapped[str | None] = mapped_column(Text, nullable=True)

    es_contingencia: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    contingencia_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("eventos_contingencia.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )

    # Evidencia de entrega electrónica al receptor (Normativa DTE 2.0 Sec. 11)
    email_destinatario: Mapped[str | None] = mapped_column(String(254), nullable=True)
    email_enviado_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    email_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    tenant = relationship("Tenant", lazy="joined")
    contingencia = relationship("EventoContingencia", lazy="select")
