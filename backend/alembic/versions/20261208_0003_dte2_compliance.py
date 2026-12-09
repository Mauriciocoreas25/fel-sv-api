"""DTE 2.0 compliance: nullable dtes.numero_control (para eventos 17 EOP / 18 ERET) y tenants.cat_distrito.

Revision ID: 20261208_0003
Revises: 20261208_0002
Create Date: 2026-12-08
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0003"
down_revision: Union[str, None] = "20261208_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("cat_distrito", sa.String(length=2), nullable=True))
    op.alter_column(
        "dtes",
        "numero_control",
        existing_type=sa.String(length=50),
        nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        "dtes",
        "numero_control",
        existing_type=sa.String(length=50),
        nullable=False,
    )
    op.drop_column("tenants", "cat_distrito")
