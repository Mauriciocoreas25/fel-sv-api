"""Agrega columnas de caché persistente de token MH en tenants para entornos serverless sin Redis.

Revision ID: 20261208_0002
Revises: 20261208_0001
Create Date: 2026-12-08 21:18:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0002"
down_revision: Union[str, None] = "20261208_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("mh_token_encrypted", sa.Text(), nullable=True))
    op.add_column(
        "tenants",
        sa.Column("mh_token_expires_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tenants", "mh_token_expires_at")
    op.drop_column("tenants", "mh_token_encrypted")
