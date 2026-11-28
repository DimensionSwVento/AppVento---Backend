"""catalog_variable: período + cobertura (B10)

Metadatos de ficha técnica por variable: `periodo` (rango temporal del dato) y
`cobertura` (alcance espacial). Editables en admin e ingestables por el actualizador
de metadatos (InfoVariables) si el archivo trae esas columnas.

Revision ID: 0024_variable_periodo_cobertura
Revises: 0023_turbine_specs
Create Date: 2026-11-19
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0024_variable_periodo_cobertura"
down_revision: Union[str, None] = "0023_turbine_specs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("catalog_variable", sa.Column("periodo", sa.String(), nullable=False, server_default=""))
    op.add_column("catalog_variable", sa.Column("cobertura", sa.String(), nullable=False, server_default=""))
    op.alter_column("catalog_variable", "periodo", server_default=None)
    op.alter_column("catalog_variable", "cobertura", server_default=None)


def downgrade() -> None:
    op.drop_column("catalog_variable", "cobertura")
    op.drop_column("catalog_variable", "periodo")
