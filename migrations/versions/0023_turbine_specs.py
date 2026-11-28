"""catalog_turbine: specs oficiales de D. Técnica (potencia/rotor/buje, elegibilidad
por capacidad de proyecto, turbinas por hex res8 + tope por proyecto).

Reemplaza el modelo anterior (rango de potencia + área/espaciamiento por turbina) por
el que dicta D. Técnica. Se re-seedean S/M/L en el arranque (seed idempotente).

Revision ID: 0023_turbine_specs
Revises: 0022_variable_icon
Create Date: 2026-11-19
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0023_turbine_specs"
down_revision: Union[str, None] = "0022_variable_icon"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_COLS = [
    ("potencia_kw", sa.Float()),
    ("rotor_d_m", sa.Float()),
    ("hub_h_m", sa.Float()),
    ("elegib_min_mw", sa.Float()),
    ("elegib_max_mw", sa.Float()),
    ("turbinas_por_hex", sa.Integer()),
    ("max_turbinas_proyecto", sa.Integer()),
]
_OLD_COLS = ["potencia_min_mw", "potencia_max_mw", "area_por_aero_km2", "espaciamiento_m"]


# Valores oficiales de D. Técnica (idénticos al seed). Pobla las filas S/M/L que ya
# existían: el seed solo inserta en tabla VACÍA, así que en un despliegue EXISTENTE
# quedarían en 0 sin esta data-migration. En un despliegue nuevo la tabla está vacía
# y estos UPDATE no afectan a nadie (el seed de arranque inserta los valores).
_SEED = {
    "S": dict(detail="Turbina pequeña · 29 kW · rotor 8 m · buje 19 m",
              potencia_kw=29, rotor_d_m=8, hub_h_m=19,
              elegib_min_mw=0, elegib_max_mw=1, turbinas_por_hex=100, max_turbinas_proyecto=30),
    "M": dict(detail="Turbina mediana · 582 kW · rotor 45 m · buje 55 m",
              potencia_kw=582, rotor_d_m=45, hub_h_m=55,
              elegib_min_mw=0.5, elegib_max_mw=25, turbinas_por_hex=8, max_turbinas_proyecto=0),
    "L": dict(detail="Turbina grande · 2.66 MW · rotor 103 m · buje 108 m",
              potencia_kw=2660, rotor_d_m=103, hub_h_m=108,
              elegib_min_mw=20, elegib_max_mw=0, turbinas_por_hex=2, max_turbinas_proyecto=0),
}


def upgrade() -> None:
    for name, type_ in _NEW_COLS:
        op.add_column("catalog_turbine", sa.Column(name, type_, nullable=False, server_default="0"))
    for name, type_ in _NEW_COLS:
        op.alter_column("catalog_turbine", name, server_default=None)
    for name in _OLD_COLS:
        op.drop_column("catalog_turbine", name)
    # Pobla S/M/L existentes con los valores de D. Técnica (no-op en tabla vacía).
    conn = op.get_bind()
    for tid, vals in _SEED.items():
        sets = ", ".join(f"{k} = :{k}" for k in vals)
        conn.execute(sa.text(f"UPDATE catalog_turbine SET {sets} WHERE id = :id"),
                     {**vals, "id": tid})


def downgrade() -> None:
    op.add_column("catalog_turbine", sa.Column("potencia_min_mw", sa.Float(), nullable=False, server_default="0"))
    op.add_column("catalog_turbine", sa.Column("potencia_max_mw", sa.Float(), nullable=False, server_default="0"))
    op.add_column("catalog_turbine", sa.Column("area_por_aero_km2", sa.Float(), nullable=False, server_default="0"))
    op.add_column("catalog_turbine", sa.Column("espaciamiento_m", sa.Integer(), nullable=False, server_default="0"))
    for name, _ in _NEW_COLS:
        op.drop_column("catalog_turbine", name)
