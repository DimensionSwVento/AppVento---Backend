"""catalog_norma: categoría para agrupar normas en el modal (H20)

Agrupa las normas regulatorias en categorías (p.ej. Regulación-Incentivos /
-Social / -Ambiental / -Técnica). Se ingiere de la dimensión de la fila del
InfoVariables; editable en admin.

Revision ID: 0025_norma_categoria
Revises: 0024_variable_periodo_cobertura
Create Date: 2026-11-19
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0025_norma_categoria"
down_revision: Union[str, None] = "0024_variable_periodo_cobertura"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("catalog_norma", sa.Column("categoria", sa.String(), nullable=False, server_default=""))
    op.alter_column("catalog_norma", "categoria", server_default=None)


def downgrade() -> None:
    op.drop_column("catalog_norma", "categoria")
