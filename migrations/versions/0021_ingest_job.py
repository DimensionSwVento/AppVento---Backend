"""ingest_job: estado de la ingesta de máster en 2º plano (subproceso resiliente)

Permite que la subida de máster siga aunque el admin cierre la web, y que todos
los admins vean el progreso (barra "actualización en curso") + popup de concurrencia.

Revision ID: 0021_ingest_job
Revises: 0020_hexagon_res_ladder
Create Date: 2026-11-13
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0021_ingest_job"
down_revision: Union[str, None] = "0020_hexagon_res_ladder"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ingest_job",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("kind", sa.String(), nullable=False, server_default="bundle"),
        sa.Column("status", sa.String(), nullable=False, server_default="running"),
        sa.Column("root", sa.String(), nullable=False, server_default=""),
        sa.Column("emplazamiento", sa.String(), nullable=False, server_default="onshore"),
        sa.Column("started_by", sa.String(), nullable=False, server_default=""),
        sa.Column("total_chunks", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("done_chunks", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("done_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("current_file", sa.String(), nullable=False, server_default=""),
        sa.Column("error", sa.String(), nullable=False, server_default=""),
        sa.Column("pid", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("summary", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    # Índice para encontrar rápido el job ACTIVO (status='running').
    op.create_index("ix_ingest_job_status", "ingest_job", ["status"])


def downgrade() -> None:
    op.drop_index("ix_ingest_job_status", table_name="ingest_job")
    op.drop_table("ingest_job")
