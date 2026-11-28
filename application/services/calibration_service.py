"""
Calibración de la herramienta (admin). Agrupa los parámetros que ajustan cómo se
NORMALIZA y se PRESENTA cada variable, SIN recalcular el modelo (el índice de
idoneidad viene precomputado de la máster; eso se calibra con pesos/polaridad en el
admin de Variables):

- Intervalos min–max por variable (`hexagon_meta.vmin/vmax`): normalizan el valor
  crudo a [0,1] para la escala de color / valor normalizado por variable. Se listan
  agrupados por CÓMO se usan (`parquet_column.usos`) y por dimensión, para editarlos
  con contexto y evitar imprecisiones.
- Bandas de idoneidad (media/alta) y umbral global del heatmap: en `app_config`
  (clave `calibration`), consumidos por el informe (Gauge) y las capas.

Fuente única = BD (coherente con la directiva de datos editables). "Restaurar ancla"
usa el snapshot oficial que la ingesta guarda en `app_config` (`minmax_anchors_official`).
"""
from __future__ import annotations

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from infrastructure.db.models import HexagonMeta, ParquetColumn, CatalogVariable
from application.services import config_service

# Claves en app_config.
CALIB_KEY = "calibration"
ANCHORS_KEY = "minmax_anchors_official"

# Defaults de los parámetros globales (si el admin no los ha fijado).
# `class_cuts` = 4 CORTES ascendentes (0–100 %) que definen las 5 CLASES de idoneidad
# (Muy poco / Poco / Moderadamente / Favorable / Muy favorable). Por defecto caen en
# los puntos medios entre los enteros del score 1–5 mapeado a % (12.5/37.5/62.5/87.5),
# de modo que cada clase corresponde a un entero del modelo pero se muestra en %.
CALIB_DEFAULTS: dict = {
    "class_cuts": [12.5, 37.5, 62.5, 87.5],
    "heatmap_threshold": 0.0,
}


# ── Intervalos (hexagon_meta.vmin/vmax) ──────────────────────────────────────
def list_intervals(db: Session) -> list[dict]:
    """Intervalos min–max por variable + contexto de catálogo (label, dimensión,
    cómo se dibuja y cómo se usa) para agruparlos en el editor. El join va por
    `hexagon_meta.variable` → `parquet_column.name` → `target_ref` → catálogo."""
    pcols = {p.name: p for p in db.scalars(select(ParquetColumn))}
    cats = {c.id: c for c in db.scalars(select(CatalogVariable))}
    anchors = config_service.get_config(db, ANCHORS_KEY) or {}

    out: list[dict] = []
    for m in db.scalars(select(HexagonMeta)):
        p = pcols.get(m.variable)
        cat = cats.get(p.target_ref) if p and p.target_ref else None
        out.append({
            "variable": m.variable,
            "vmin": m.vmin,
            "vmax": m.vmax,
            "label": cat.label if cat else m.variable,
            "dimension": cat.dimension if cat else "",
            "dimensionLabel": cat.dimension_label if cat else "",
            "mapKind": cat.map_kind if cat else "",
            "enMapa": bool(cat.en_mapa) if cat else False,
            "clase": (p.kind if p else ""),
            "usos": (p.usos if p else "") or "",
            "hasAnchor": m.variable in anchors,
        })
    out.sort(key=lambda r: (r["dimension"] or "zzz", r["label"].lower()))
    return out


def _upsert_interval(db: Session, variable: str, vmin: float, vmax: float) -> dict:
    m = db.get(HexagonMeta, variable)
    if m is None:
        db.add(HexagonMeta(variable=variable, vmin=float(vmin), vmax=float(vmax)))
    else:
        m.vmin, m.vmax = float(vmin), float(vmax)
    db.commit()
    return {"ok": True, "variable": variable, "vmin": float(vmin), "vmax": float(vmax)}


def update_interval(db: Session, variable: str, vmin, vmax) -> dict:
    """Edición manual del intervalo. Valida vmin < vmax."""
    if vmin is None or vmax is None:
        return {"ok": False, "code": 400, "error": "vmin y vmax son obligatorios"}
    try:
        lo, hi = float(vmin), float(vmax)
    except (TypeError, ValueError):
        return {"ok": False, "code": 400, "error": "vmin y vmax deben ser numéricos"}
    if lo >= hi:
        return {"ok": False, "code": 400, "error": "vmin debe ser menor que vmax"}
    return _upsert_interval(db, variable, lo, hi)


def data_minmax(db: Session, variable: str) -> dict | None:
    """Rango REAL de la variable en los datos (min/max sobre `hexagon.variables`).
    None si no tiene valores numéricos."""
    row = db.execute(text(
        "SELECT min((variables ->> :v)::float8) AS vmin, "
        "max((variables ->> :v)::float8) AS vmax "
        "FROM hexagon WHERE jsonb_typeof(variables -> :v) = 'number'"
    ).bindparams(v=variable)).first()
    if not row or row[0] is None:
        return None
    return {"vmin": float(row[0]), "vmax": float(row[1])}


def recompute_interval(db: Session, variable: str) -> dict:
    """Fija el intervalo al rango REAL de los datos (recalcula min/max)."""
    mm = data_minmax(db, variable)
    if mm is None:
        return {"ok": False, "code": 404,
                "error": "La variable no tiene valores numéricos en los datos"}
    lo, hi = mm["vmin"], mm["vmax"]
    if lo >= hi:  # degenerado (todo igual): ensancha un épsilon para mantener vmin<vmax
        hi = lo + 1e-9
    return {**_upsert_interval(db, variable, lo, hi), "source": "datos"}


def restore_anchor(db: Session, variable: str) -> dict:
    """Restaura el ancla OFICIAL (snapshot de `minmax_anchors.json` guardado en la
    última ingesta). 404 si esa variable no tiene ancla oficial."""
    anchors = config_service.get_config(db, ANCHORS_KEY) or {}
    a = anchors.get(variable)
    if not a or a.get("vmin") is None or a.get("vmax") is None:
        return {"ok": False, "code": 404,
                "error": "Esta variable no tiene ancla oficial (no vino en minmax_anchors)"}
    return {**_upsert_interval(db, variable, a["vmin"], a["vmax"]), "source": "ancla"}


# ── Parámetros globales (bandas + umbral heatmap) ────────────────────────────
def get_calibration(db: Session) -> dict:
    """Parámetros globales de calibración con defaults aplicados."""
    cfg = config_service.get_config(db, CALIB_KEY) or {}
    return {**CALIB_DEFAULTS, **{k: cfg[k] for k in CALIB_DEFAULTS if k in cfg}}


def set_calibration(db: Session, patch: dict) -> dict:
    """Edita los parámetros globales. Valida que `class_cuts` sean 4 cortes
    ascendentes dentro de (0, 100) y que el umbral del heatmap sea ≥ 0."""
    cur = get_calibration(db)
    merged = {**cur, **{k: patch[k] for k in CALIB_DEFAULTS if k in patch}}
    try:
        cuts = [float(c) for c in merged["class_cuts"]]
        thr = float(merged["heatmap_threshold"])
    except (TypeError, ValueError):
        return {"ok": False, "code": 400, "error": "Valores de calibración inválidos"}
    if len(cuts) != 4:
        return {"ok": False, "code": 400,
                "error": "Se requieren exactamente 4 cortes (5 clases de idoneidad)"}
    if not (0 < cuts[0] < cuts[1] < cuts[2] < cuts[3] < 100):
        return {"ok": False, "code": 400,
                "error": "Los cortes deben ser ascendentes y estar entre 0 y 100"}
    if thr < 0:
        return {"ok": False, "code": 400, "error": "El umbral del heatmap no puede ser negativo"}
    value = {"class_cuts": cuts, "heatmap_threshold": thr}
    config_service.set_config(db, CALIB_KEY, value)
    return {"ok": True, **value}
