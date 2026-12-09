"""Esquema inicial FEL-SV PostgreSQL (tenants, eventos_contingencia, dtes, eventos_invalidacion).

Revision ID: 20261208_0001
Revises:
Create Date: 2026-12-08 20:20:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tenants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("nombre_emisor", sa.String(length=250), nullable=False),
        sa.Column("nit", sa.String(length=14), nullable=False),
        sa.Column("nrc", sa.String(length=10), nullable=False),
        sa.Column("certificado_firma_encrypted", sa.LargeBinary(), nullable=False),
        sa.Column("certificado_password_encrypted", sa.String(length=500), nullable=False),
        sa.Column("api_password_encrypted", sa.String(length=500), nullable=False),
        sa.Column("api_key_hash", sa.String(length=128), nullable=True),
        sa.Column("canal_comercial", sa.String(length=20), nullable=False, server_default="HYBRID"),
        sa.Column("ambiente", sa.String(length=2), nullable=False, server_default="00"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("nombre_responsable", sa.String(length=150), nullable=True),
        sa.Column("tipo_doc_responsable", sa.String(length=2), nullable=True),
        sa.Column("numero_doc_responsable", sa.String(length=25), nullable=True),
        sa.Column("tipo_establecimiento", sa.String(length=2), nullable=True),
        sa.Column("cod_estable_mh", sa.String(length=4), nullable=True),
        sa.Column("cod_punto_venta_mh", sa.String(length=4), nullable=True),
        sa.Column("cod_actividad", sa.String(length=10), nullable=True),
        sa.Column("desc_actividad", sa.String(length=250), nullable=True),
        sa.Column("nombre_comercial", sa.String(length=250), nullable=True),
        sa.Column("cat_departamento", sa.String(length=2), nullable=True),
        sa.Column("cat_municipio", sa.String(length=4), nullable=True),
        sa.Column("direccion_texto", sa.String(length=300), nullable=True),
        sa.Column("telefono", sa.String(length=30), nullable=True),
        sa.Column("correo", sa.String(length=150), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("nit"),
    )
    op.create_index("ix_tenants_nit", "tenants", ["nit"], unique=True)
    op.create_index("ix_tenants_api_key_hash", "tenants", ["api_key_hash"], unique=False)

    op.create_table(
        "eventos_contingencia",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("codigo_motivo", sa.String(length=2), nullable=False),
        sa.Column("descripcion_motivo", sa.String(length=500), nullable=False),
        sa.Column("fecha_inicio", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fecha_fin", sa.DateTime(timezone=True), nullable=True),
        sa.Column("estado", sa.String(length=20), nullable=False, server_default="Pendiente"),
        sa.Column("sello_recepcion_contingencia", sa.String(length=60), nullable=True),
        sa.Column("mensaje_respuesta", sa.String(length=2000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_eventos_contingencia_tenant_id", "eventos_contingencia", ["tenant_id"])
    op.create_index("ix_eventos_contingencia_estado", "eventos_contingencia", ["estado"])

    op.create_table(
        "dtes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("tipo_dte", sa.String(length=2), nullable=False),
        sa.Column("numero_control", sa.String(length=50), nullable=False),
        sa.Column("codigo_generacion", sa.String(length=36), nullable=False),
        sa.Column("fecha_emision", sa.DateTime(timezone=True), nullable=False),
        sa.Column("monto_total", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("receptor_documento", sa.String(length=50), nullable=False, server_default=""),
        sa.Column("receptor_nombre", sa.String(length=250), nullable=False, server_default=""),
        sa.Column("estado", sa.String(length=30), nullable=False, server_default="Creado"),
        sa.Column("dte_json_original", sa.Text(), nullable=False),
        sa.Column("dte_jws_firmado", sa.Text(), nullable=True),
        sa.Column("sello_recepcion", sa.String(length=60), nullable=True),
        sa.Column("fecha_recepcion", sa.DateTime(timezone=True), nullable=True),
        sa.Column("mensaje_respuesta", sa.Text(), nullable=True),
        sa.Column("es_contingencia", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("contingencia_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["contingencia_id"], ["eventos_contingencia.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("codigo_generacion"),
    )
    op.create_index("ix_dtes_tenant_id", "dtes", ["tenant_id"])
    op.create_index("ix_dtes_codigo_generacion", "dtes", ["codigo_generacion"], unique=True)
    op.create_index("ix_dtes_contingencia_id", "dtes", ["contingencia_id"])
    op.create_index("ix_dtes_tenant_estado", "dtes", ["tenant_id", "estado"])

    op.create_table(
        "eventos_invalidacion",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("dte_id", sa.Uuid(), nullable=False),
        sa.Column("tipo_anulacion", sa.Integer(), nullable=False),
        sa.Column("motivo_anulacion", sa.String(length=250), nullable=False),
        sa.Column("nombre_responsable", sa.String(length=100), nullable=False),
        sa.Column("tip_doc_responsable", sa.String(length=2), nullable=False),
        sa.Column("num_doc_responsable", sa.String(length=20), nullable=False),
        sa.Column("nombre_solicita", sa.String(length=100), nullable=False),
        sa.Column("tip_doc_solicita", sa.String(length=2), nullable=False),
        sa.Column("num_doc_solicita", sa.String(length=20), nullable=False),
        sa.Column("estado", sa.String(length=20), nullable=False, server_default="Pendiente"),
        sa.Column("sello_recepcion_anulacion", sa.String(length=60), nullable=True),
        sa.Column("codigo_generacion_anulacion", sa.String(length=36), nullable=True),
        sa.Column("invalidation_json_original", sa.Text(), nullable=True),
        sa.Column("invalidation_jws_firmado", sa.Text(), nullable=True),
        sa.Column("mensaje_respuesta", sa.Text(), nullable=True),
        sa.Column("codigo_generacion_r", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["dte_id"], ["dtes.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_eventos_invalidacion_tenant_id", "eventos_invalidacion", ["tenant_id"])
    op.create_index("ix_eventos_invalidacion_dte_id", "eventos_invalidacion", ["dte_id"])


def downgrade() -> None:
    op.drop_table("eventos_invalidacion")
    op.drop_table("dtes")
    op.drop_table("eventos_contingencia")
    op.drop_table("tenants")
