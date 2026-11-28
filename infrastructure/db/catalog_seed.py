"""
Config BASE del proyecto (idempotente, solo si la tabla está vacía). Aquí van los
datos que NO se ingieren del cliente sino que son cimiento del software:
  - `escenarios_seed.csv`  → escenarios económicos (con mult/impacto).
  - `parquet_column_seed.csv` → registro de clases (bootstrap de la ingesta).
Si falta el archivo, avisa y omite (no hardcodea fallback).

⚠️ Los DATOS DEL CLIENTE NO se siembran aquí: en modo backend la única fuente de
verdad es la BD, poblada por INGESTA (h3/csv/xlsx/json). Si no se ha ingerido,
NO hay nada — ni variables ni NORMAS (real o vacío, sin proxy que falsee):
  - `catalog_variable` → ingesta de InfoVariables (`metadata_ingest`, por `master_id`).
  - `catalog_norma`    → ingesta de InfoVariables regulatoria (REG… → catalog_norma).
"""
from __future__ import annotations
import csv
import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.db.models import Escenario, ParquetColumn, Turbine

log = logging.getLogger("vento")

_DATA = Path(__file__).resolve().parent.parent / "data"
_ESCENARIOS_CSV = _DATA / "escenarios_seed.csv"
_PARQUET_COLUMN_CSV = _DATA / "parquet_column_seed.csv"


def _read_csv(path: Path) -> list[dict]:
    """Lee un CSV de datos → lista de dicts. [] si no existe (avisa)."""
    if not path.exists():
        log.warning("Seed: falta %s → tabla no sembrada (debe venir del archivo).", path.name)
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def seed_catalog(db: Session) -> None:
    """Siembra la CONFIG BASE (escenarios/turbinas/registro de clases) desde sus
    archivos. VARIABLES y NORMAS no se siembran: los puebla la ingesta del cliente."""
    if db.scalar(select(Escenario.id).limit(1)) is None:
        rows = _read_csv(_ESCENARIOS_CSV)
        db.add_all(
            Escenario(id=r["id"], label=r["label"], description=r["description"],
                      horizonte=int(r["horizonte"]), mult=float(r["mult"]),
                      impacto=r["impacto"])
            for r in rows
        )
        if rows:
            log.info("Seed: %s escenarios insertados (escenarios_seed.csv).", len(rows))

    if db.scalar(select(ParquetColumn.name).limit(1)) is None:
        rows = _read_csv(_PARQUET_COLUMN_CSV)
        db.add_all(
            ParquetColumn(name=r["name"], base_code=r["base_code"], kind=r["kind"],
                          target_ref=r["target_ref"], usos=r["usos"],
                          tipo_dato=r["tipo_dato"], estado=r["estado"], nota=r["nota"])
            for r in rows
        )
        if rows:
            log.info("Seed: %s columnas de registro (parquet_column_seed.csv).", len(rows))

    # Aerogeneradores S/M/L — parámetros oficiales de D. Técnica (oct-2026). Base del
    # cálculo de nº de turbinas, elegibilidad por capacidad y área. Idempotente.
    # (L = 2.66 MW; el correo decía "2.66 KW" pero con rotor de 103 m es MW.)
    if db.scalar(select(Turbine.id).limit(1)) is None:
        db.add_all([
            Turbine(id="S", label="S", detail="Turbina pequeña · 29 kW · rotor 8 m · buje 19 m",
                    potencia_kw=29, rotor_d_m=8, hub_h_m=19,
                    elegib_min_mw=0, elegib_max_mw=1, turbinas_por_hex=100, max_turbinas_proyecto=30),
            Turbine(id="M", label="M", detail="Turbina mediana · 582 kW · rotor 45 m · buje 55 m",
                    potencia_kw=582, rotor_d_m=45, hub_h_m=55,
                    elegib_min_mw=0.5, elegib_max_mw=25, turbinas_por_hex=8, max_turbinas_proyecto=0),
            Turbine(id="L", label="L", detail="Turbina grande · 2.66 MW · rotor 103 m · buje 108 m",
                    potencia_kw=2660, rotor_d_m=103, hub_h_m=108,
                    elegib_min_mw=20, elegib_max_mw=0, turbinas_por_hex=2, max_turbinas_proyecto=0),
        ])
        log.info("Seed: 3 aerogeneradores S/M/L insertados (D. Técnica).")

    db.commit()
