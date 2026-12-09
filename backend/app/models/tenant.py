import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, LargeBinary, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.timezone import utc_now


class Tenant(Base):
    """Entidad Emisor Tributario (Inquilino Multitenant)."""

    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    nombre_emisor: Mapped[str] = mapped_column(String(250), nullable=False)
    nit: Mapped[str] = mapped_column(String(14), nullable=False, unique=True, index=True)
    nrc: Mapped[str] = mapped_column(String(10), nullable=False)

    # Credenciales cifradas en reposo con AES-256-GCM + clave derivada por tenant
    certificado_firma_encrypted: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    certificado_password_encrypted: Mapped[str] = mapped_column(String(500), nullable=False)
    api_password_encrypted: Mapped[str] = mapped_column(String(500), nullable=False)

    # Preparado para comercialización B2B (API Key opcional por tenant)
    api_key_hash: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    canal_comercial: Mapped[str] = mapped_column(
        String(20), nullable=False, default="HYBRID"
    )  # API_ONLY | SAAS_WEB | HYBRID

    # Caché persistente del token JWT de Hacienda (para entornos serverless sin Redis, ej. Vercel)
    mh_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    mh_token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    ambiente: Mapped[str] = mapped_column(String(2), nullable=False, default="00")  # 00=Pruebas, 01=Producción
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    nombre_responsable: Mapped[str | None] = mapped_column(String(150), nullable=True)
    tipo_doc_responsable: Mapped[str | None] = mapped_column(String(2), nullable=True)
    numero_doc_responsable: Mapped[str | None] = mapped_column(String(25), nullable=True)
    tipo_establecimiento: Mapped[str | None] = mapped_column(String(2), nullable=True)
    cod_estable_mh: Mapped[str | None] = mapped_column(String(4), nullable=True)
    cod_punto_venta_mh: Mapped[str | None] = mapped_column(String(4), nullable=True)
    cod_actividad: Mapped[str | None] = mapped_column(String(10), nullable=True)
    desc_actividad: Mapped[str | None] = mapped_column(String(250), nullable=True)
    nombre_comercial: Mapped[str | None] = mapped_column(String(250), nullable=True)
    cat_departamento: Mapped[str | None] = mapped_column(String(2), nullable=True)
    cat_municipio: Mapped[str | None] = mapped_column(String(4), nullable=True)
    cat_distrito: Mapped[str | None] = mapped_column(String(2), nullable=True)
    direccion_texto: Mapped[str | None] = mapped_column(String(300), nullable=True)
    telefono: Mapped[str | None] = mapped_column(String(30), nullable=True)
    correo: Mapped[str | None] = mapped_column(String(150), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )
