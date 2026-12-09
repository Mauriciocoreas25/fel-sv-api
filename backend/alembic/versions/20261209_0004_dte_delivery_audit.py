"""Agrega columnas de evidencia de entrega por correo electrónico al receptor (Normativa DTE 2.0 Sec. 11).

Revision ID: 20261209_0004
Revises: 20261208_0003
Create Date: 2026-12-09
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20261209_0004"
down_revision: Union[str, None] = "20261208_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("dtes", sa.Column("email_destinatario", sa.String(length=254), nullable=True))
    op.add_column("dtes", sa.Column("email_enviado_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("dtes", sa.Column("email_error", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("dtes", "email_error")
    op.drop_column("dtes", "email_enviado_at")
    op.drop_column("dtes", "email_destinatario")
