"""variable_icon: ícono en imagen (subido por admin) por variable — opción B

El admin puede subir una imagen como ícono de una variable; el archivo se guarda en
la BD (no en disco ni host externo) y se sirve por GET /catalog/icons/{id}.

Revision ID: 0022_variable_icon
Revises: 0021_ingest_job
Create Date: 2026-11-18
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0022_variable_icon"
down_revision: Union[str, None] = "0021_ingest_job"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "variable_icon",
        sa.Column(
            "variable_id", sa.String(),
            sa.ForeignKey("catalog_variable.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("content_type", sa.String(), nullable=False, server_default="image/png"),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("variable_icon")
