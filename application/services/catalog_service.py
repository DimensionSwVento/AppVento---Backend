"""
Servicio del catálogo de administración (US08-01/02/03). Traduce entre el shape
del frontend (camelCase, ver `docs/api/admin-catalog.md`) y el modelo ORM
(snake_case). La lógica de BD vive en `infrastructure/db/catalog_repository`.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from infrastructure.db import catalog_repository as repo
from infrastructure.db.models import CatalogVariable, Dimension, Escenario, Norma
from infrastructure.data.variable_catalog import DIMENSIONS

# Etiqueta de dimensión por id (para `dimensionLabel`).
_DIM_LABEL = {
    "tecnica": "Técnica",
    "ambiental": "Ambiental",
    "social": "Social",
    "macroeconomica": "Económica",
    "regulatoria": "Regulatoria",
}


def _dim_label(dim: str) -> str:
    return _DIM_LABEL.get(dim) or DIMENSIONS.get(dim.upper()[:3], dim)


def _dim_label_map(db: Session) -> dict[str, str]:
    """`{dim_id → nombre}` desde `catalog_dimension` (BD, ingerido de InfoVariables).
    Es la fuente REAL del nombre de dimensión; `_dim_label` es solo fallback."""
    return {d.id: d.nombre for d in db.scalars(select(Dimension)) if d.nombre}


def _mid_base(master_id: str) -> str:
    """`master_id` del catálogo (AMB-012-A, SOC-001-SE) → `base_code` del parquet
    (AMB_012, SOC_001) para casar con las columnas crudas de la master."""
    parts = master_id.replace("-", "_").split("_")
    return f"{parts[0]}_{parts[1]}" if len(parts) >= 2 else master_id


def tile_labels(db: Session) -> dict[str, dict]:
    """Mapa `base_code → {label, dimension, dimensionLabel}` desde `catalog_variable`
    (BD, ingerido de InfoVariables). Lo consume el runtime de tiles para etiquetar
    variables con el dato REAL en vez del stub `variable_catalog`. Vacío si aún no
    se ingirió nada → el tile cae al nombre derivado del código (real o nada)."""
    dim_names = _dim_label_map(db)
    out: dict[str, dict] = {}
    for v in repo.list_variables(db):
        if not v.master_id or v.master_id.upper() in ("NA", ""):
            continue
        out[_mid_base(v.master_id)] = {
            "label": v.label,
            "dimension": v.dimension,
            "dimensionLabel": dim_names.get(v.dimension) or _dim_label(v.dimension),
        }
    return out


# ── Variables ────────────────────────────────────────────────────────────────

def _var_to_dict(v: CatalogVariable, dim_names: dict[str, str] | None = None) -> dict:
    return {
        "id": v.id,
        "label": v.label,
        "dimension": v.dimension,
        # Nombre de dimensión: BD (`catalog_dimension`) → denormalizado → fallback.
        "dimensionLabel": (dim_names or {}).get(v.dimension)
        or v.dimension_label
        or _dim_label(v.dimension),
        "tipo": v.tipo,
        "enabled": v.enabled,
        "enMapa": v.en_mapa,
        "enMenu": v.en_menu,
        "excluyente": v.excluyente,
        "fuente": v.fuente,
        "unidad": v.unidad,
        "rango": v.rango,
        "descripcion": v.descripcion,
        "datasetVersion": v.dataset_version,
        "datasetUpdatedAt": v.dataset_updated_at,
        # Reales por-variable (antes hardcode en el front).
        "masterId": v.master_id,
        "criterio": v.criterio,
        "subcriterio": v.subcriterio,
        "aplicaEn": v.aplica_en,
        "noCalculo": v.no_calculo,
        "polaridad": v.polaridad,
        "peso": v.peso,
        "mapKind": v.map_kind,
        "mapThreshold": v.map_threshold,
        # ── Metadatos anidados (Fase 1): InfoVariables(2) ──
        "emplazamiento": v.emplazamiento,
        "licencia": v.licencia,
        "url": v.url_fuente,
        "clase": v.clase,
        "subcriterioId": v.subcriterio_id,
        "iconKey": v.icon_key,
        "comentarios": v.comentarios,
        "metodoCalculo": v.metodo_calculo,
        "periodo": v.periodo,
        "cobertura": v.cobertura,
    }


# Mapeo camelCase (frontend) → snake_case (ORM) para variables.
_VAR_FIELDS = {
    "label": "label",
    "dimension": "dimension",
    "dimensionLabel": "dimension_label",
    "tipo": "tipo",
    "enabled": "enabled",
    "enMapa": "en_mapa",
    "enMenu": "en_menu",
    "excluyente": "excluyente",
    "fuente": "fuente",
    "unidad": "unidad",
    "rango": "rango",
    "descripcion": "descripcion",
    "datasetVersion": "dataset_version",
    "datasetUpdatedAt": "dataset_updated_at",
    "masterId": "master_id",
    "criterio": "criterio",
    "subcriterio": "subcriterio",
    "aplicaEn": "aplica_en",
    "noCalculo": "no_calculo",
    "polaridad": "polaridad",
    "peso": "peso",
    "mapKind": "map_kind",
    "mapThreshold": "map_threshold",
    "emplazamiento": "emplazamiento",
    "licencia": "licencia",
    "url": "url_fuente",
    "clase": "clase",
    "subcriterioId": "subcriterio_id",
    "iconKey": "icon_key",
    "comentarios": "comentarios",
    "metodoCalculo": "metodo_calculo",
    "periodo": "periodo",
    "cobertura": "cobertura",
}


def _var_body_to_columns(body: dict) -> dict:
    return {
        col: body[camel]
        for camel, col in _VAR_FIELDS.items()
        if camel in body
    }


def list_variables(db: Session, tipo: str | None) -> list[dict]:
    dim_names = _dim_label_map(db)
    return [_var_to_dict(v, dim_names) for v in repo.list_variables(db, tipo)]


def create_variable(db: Session, body: dict) -> dict:
    """Crea una variable INFORMATIVA (las del modelo no se crean aquí)."""
    cols = _var_body_to_columns(body)
    cols["tipo"] = "informativa"  # forzado por contrato
    cols.setdefault("id", _slug(body.get("label", "variable")))
    cols.setdefault("dimension_label", _dim_label(cols.get("dimension", "")))
    return _var_to_dict(repo.create_variable(db, cols))


def update_variable(db: Session, var_id: str, body: dict) -> dict | None:
    v = repo.update_variable(db, var_id, _var_body_to_columns(body))
    return _var_to_dict(v) if v else None


def set_variable_icon(db: Session, var_id: str, content_type: str, data: bytes) -> str | None:
    """Guarda la imagen de ícono (opción B: archivo en BD) y apunta la variable a ella
    con `iconKey = img:/api/catalog/icons/{id}`. Devuelve el iconKey o None si no existe."""
    if repo.get_variable(db, var_id) is None:
        return None
    repo.set_variable_icon(db, var_id, content_type, data)
    icon_key = f"img:/api/catalog/icons/{var_id}"
    repo.update_variable(db, var_id, {"icon_key": icon_key})
    return icon_key


def delete_variable(db: Session, var_id: str) -> dict:
    """Elimina una variable del catálogo (INFORMATIVA o del MODELO). Devuelve
    `{ok, code?, error?}`.

    Nota: borrar una variable del MODELO la quita del catálogo (menú/mapa/informe),
    pero NO borra su columna en la máster (`hexagon.variables`) ni los scores
    precomputados (`global`/`criterios.parquet`): es un borrado a nivel catálogo. Si
    luego se reingiere la máster, la variable puede volver a aparecer."""
    v = repo.get_variable(db, var_id)
    if v is None:
        return {"ok": False, "code": 404, "error": "Variable no encontrada"}
    master_id = v.master_id
    repo.delete_variable(db, var_id)
    # Metadata RELACIONADA: si estaba vinculada a una columna de la máster, limpia su
    # registro de clase (parquet_column) y su rango (hexagon_meta) por base_code.
    meta_removed = 0
    if master_id and master_id.upper() not in ("NA", ""):
        meta_removed = repo.delete_variable_metadata(db, _mid_base(master_id))
    return {"ok": True, "meta_removed": meta_removed}


def master_codes(db: Session) -> list[str]:
    """Códigos REALES presentes en `hexagon.variables` (para el combobox del admin:
    vincular cada variable a su columna real de la máster). Muestra sobre 2000 hex
    —las claves son el mismo set por hex— → rápido, sin escanear millones."""
    rows = db.execute(text(
        "SELECT DISTINCT k FROM (SELECT variables FROM hexagon LIMIT 2000) s, "
        "jsonb_object_keys(s.variables) k ORDER BY k"
    ))
    return [r[0] for r in rows]


def update_dataset(db: Session, var_id: str, version: str) -> dict | None:
    v = repo.update_variable(
        db,
        var_id,
        {"dataset_version": version, "dataset_updated_at": date.today().isoformat()},
    )
    return _var_to_dict(v) if v else None


# ── Normas ───────────────────────────────────────────────────────────────────

def _norma_to_dict(n: Norma) -> dict:
    return {"id": n.id, "nombre": n.nombre, "descripcion": n.descripcion,
            "estado": n.estado, "fuente": n.fuente, "url": n.url_fuente,
            "condicion": n.condicion, "variableRef": n.variable_ref,
            "categoria": n.categoria}


def list_normas(db: Session) -> list[dict]:
    return [_norma_to_dict(n) for n in repo.list_normas(db)]


_NORMA_BODY = {"fuente": "fuente", "url": "url_fuente", "condicion": "condicion",
               "variableRef": "variable_ref", "categoria": "categoria"}


def create_norma(db: Session, body: dict) -> dict:
    data = {
        "nombre": body.get("nombre", ""),
        "descripcion": body.get("descripcion", ""),
        "estado": body.get("estado", "verificacion"),
    }
    for camel, attr in _NORMA_BODY.items():
        if camel in body:
            data[attr] = body[camel]
    return _norma_to_dict(repo.create_norma(db, data))


def update_norma(db: Session, norma_id: str, body: dict) -> dict | None:
    patch = {k: body[k] for k in ("nombre", "descripcion", "estado") if k in body}
    for camel, attr in _NORMA_BODY.items():
        if camel in body:
            patch[attr] = body[camel]
    n = repo.update_norma(db, norma_id, patch)
    return _norma_to_dict(n) if n else None


def delete_norma(db: Session, norma_id: str) -> bool:
    return repo.delete_norma(db, norma_id)


# ── Escenarios ───────────────────────────────────────────────────────────────

def _esc_to_dict(e: Escenario) -> dict:
    return {
        "id": e.id, "label": e.label, "description": e.description,
        "horizonte": e.horizonte, "mult": e.mult, "impacto": e.impacto,
    }


def list_escenarios(db: Session) -> list[dict]:
    return [_esc_to_dict(e) for e in repo.list_escenarios(db)]


def create_escenario(db: Session, body: dict) -> dict:
    return _esc_to_dict(repo.create_escenario(db, {
        "label": body.get("label", ""),
        "description": body.get("description", ""),
        "horizonte": int(body.get("horizonte", 10) or 10),
        "mult": float(body.get("mult", 1.03) or 1.03),
        "impacto": body.get("impacto", ""),
    }))


def update_escenario(db: Session, esc_id: str, body: dict) -> dict | None:
    patch: dict = {}
    if "label" in body:
        patch["label"] = body["label"]
    if "description" in body:
        patch["description"] = body["description"]
    if "horizonte" in body:
        patch["horizonte"] = int(body["horizonte"] or 10)
    if "mult" in body:
        patch["mult"] = float(body["mult"] or 1.03)
    if "impacto" in body:
        patch["impacto"] = body["impacto"]
    e = repo.update_escenario(db, esc_id, patch)
    return _esc_to_dict(e) if e else None


def delete_escenario(db: Session, esc_id: str) -> bool:
    return repo.delete_escenario(db, esc_id)


# ── Turbinas (aerogeneradores S/M/L) ─────────────────────────────────────────

def _turbine_to_dict(t) -> dict:
    return {
        "id": t.id,
        "label": t.label,
        "detail": t.detail,
        "potenciaKw": t.potencia_kw,
        "rotorDm": t.rotor_d_m,
        "hubHm": t.hub_h_m,
        "elegibMinMw": t.elegib_min_mw,
        "elegibMaxMw": t.elegib_max_mw,
        "turbinasPorHex": t.turbinas_por_hex,
        "maxTurbinasProyecto": t.max_turbinas_proyecto,
    }


_TURBINE_FIELDS = {
    "label": "label",
    "detail": "detail",
    "potenciaKw": "potencia_kw",
    "rotorDm": "rotor_d_m",
    "hubHm": "hub_h_m",
    "elegibMinMw": "elegib_min_mw",
    "elegibMaxMw": "elegib_max_mw",
    "turbinasPorHex": "turbinas_por_hex",
    "maxTurbinasProyecto": "max_turbinas_proyecto",
}


def list_turbines(db: Session) -> list[dict]:
    return [_turbine_to_dict(t) for t in repo.list_turbines(db)]


def update_turbine(db: Session, turbine_id: str, body: dict) -> dict | None:
    patch = {col: body[camel] for camel, col in _TURBINE_FIELDS.items() if camel in body}
    t = repo.update_turbine(db, turbine_id, patch)
    return _turbine_to_dict(t) if t else None


def create_turbine(db: Session, body: dict) -> dict | None:
    """Crea una turbina (CRUD admin). `id` explícito o derivado del label. Los specs
    (área/espaciamiento/MW) son de ingeniería, editables en admin — no vienen del
    cliente. Devuelve None si el id ya existe."""
    tid = (str(body.get("id") or "").strip() or _slug(str(body.get("label") or "")))
    data = {col: body[camel] for camel, col in _TURBINE_FIELDS.items() if camel in body}
    data.setdefault("label", tid)  # label es NOT NULL
    t = repo.create_turbine(db, tid, data)
    return _turbine_to_dict(t) if t else None


def delete_turbine(db: Session, turbine_id: str) -> bool:
    return repo.delete_turbine(db, turbine_id)


# ── util ─────────────────────────────────────────────────────────────────────

def _slug(text: str) -> str:
    import re
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s or "variable"
