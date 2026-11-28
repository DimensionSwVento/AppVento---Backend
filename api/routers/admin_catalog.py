"""
Router del CATÁLOGO de administración (US08-01/02/03): variables, normas,
escenarios y turbinas. Las ESCRITURAS exigen rol `admin` (`require_admin`); las
LECTURAS (list) exigen solo usuario autenticado (`require_user`) porque la propia
app (menú de dimensiones, cálculo de capacidad, panel económico) consume estos
datos reales — no solo el panel de admin. Guard dual (BFF interno con
`X-User-Roles` o JWT de Keycloak).

Paths y shapes según `docs/api/admin-catalog.md`.
"""
from __future__ import annotations
import os
import tempfile

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from application.services import (
    catalog_service, config_service, metadata_ingest, economic_ingest,
    calibration_service,
)
from infrastructure.auth.keycloak_guard import CurrentUser, require_admin, require_user
from infrastructure.db.session import get_db

router = APIRouter(prefix="/admin/catalog", tags=["admin-catalog"])


# ── Variables y datasets (US08-01) ───────────────────────────────────────────

@router.get("/variables")
def list_variables(
    tipo: str | None = Query(default=None),
    _user: CurrentUser = Depends(require_user),  # lectura: la app la consume
    db: Session = Depends(get_db),
) -> list[dict]:
    return catalog_service.list_variables(db, tipo)


@router.get("/master-codes")
def master_codes(
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[str]:
    """Códigos reales de la máster (claves de hexagon.variables) para el combobox
    de vinculación del admin. Vacío si aún no se ha ingerido ninguna máster."""
    return catalog_service.master_codes(db)


@router.post("/variables", status_code=status.HTTP_201_CREATED)
def create_variable(
    body: dict = Body(...),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    return catalog_service.create_variable(db, body)


@router.patch("/variables/{var_id}")
def update_variable(
    var_id: str,
    body: dict = Body(...),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    updated = catalog_service.update_variable(db, var_id, body)
    if updated is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Variable no encontrada")
    return updated


_ICON_MAX_BYTES = 200 * 1024  # 200 KB — íconos chicos (PNG/SVG/WEBP)
_ICON_TYPES = {"image/png", "image/jpeg", "image/svg+xml", "image/webp", "image/gif"}


@router.post("/variables/{var_id}/icon")
async def upload_variable_icon(
    var_id: str,
    file: UploadFile = File(...),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    """Sube una IMAGEN como ícono de la variable (opción B: se guarda en la BD y se
    sirve por GET /catalog/icons/{id}). Valida tipo y tamaño (≤200 KB)."""
    ctype = (file.content_type or "").split(";")[0].strip().lower()
    if ctype not in _ICON_TYPES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            detail="Formato no soportado. Usa PNG, JPG, SVG, WEBP o GIF.")
    data = await file.read()
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Archivo vacío.")
    if len(data) > _ICON_MAX_BYTES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Imagen muy grande (máx. 200 KB).")
    icon_key = catalog_service.set_variable_icon(db, var_id, ctype, data)
    if icon_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Variable no encontrada")
    return {"iconKey": icon_key}


@router.delete("/variables/{var_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_variable(
    var_id: str,
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    """Elimina una variable del catálogo (informativa o del modelo). Borrar una del
    modelo la quita del catálogo pero NO toca la máster ni los scores precomputados."""
    res = catalog_service.delete_variable(db, var_id)
    if not res.get("ok"):
        raise HTTPException(res.get("code", 400), detail=res.get("error", "No se pudo eliminar"))


@router.patch("/datasets/{var_id}")
def update_dataset(
    var_id: str,
    body: dict = Body(...),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    version = str(body.get("version") or "").strip()
    if not version:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Falta 'version'")
    updated = catalog_service.update_dataset(db, var_id, version)
    if updated is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Variable no encontrada")
    return updated


# ── Actualizador de METADATOS (CSV/XLSX) + jerarquía (Fase 1 rediseño) ───────

@router.get("/hierarchy")  # lectura: la app (menú de dimensiones) la consume
def get_hierarchy(
    emplazamiento: str | None = Query(default=None),
    _user: CurrentUser = Depends(require_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Catálogo anidado dimensión→criterio→subcriterio→variable. `emplazamiento`
    (onshore|offshore) filtra las variables (incluye siempre `both`)."""
    return metadata_ingest.hierarchy(db, emplazamiento)


@router.post("/metadata/upload")
async def metadata_upload(
    file: UploadFile = File(...),
    _admin: CurrentUser = Depends(require_admin),
) -> dict:
    """Sube UN archivo de metadatos (CSV/XLSX) del PC del admin a una ruta temporal
    del servidor y devuelve `path` para /metadata/plan y /metadata/apply."""
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in (".csv", ".xlsx", ".xlsm"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Usa un archivo .csv o .xlsx")
    fd, path = tempfile.mkstemp(prefix="vento_meta_", suffix=ext)
    with os.fdopen(fd, "wb") as out:
        while True:
            chunk = await file.read(1024 * 1024)  # 1 MB streaming
            if not chunk:
                break
            out.write(chunk)
    return {"path": path, "filename": file.filename}


@router.post("/metadata/plan")
def metadata_plan(
    body: dict = Body(...),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    """Clasifica las columnas de un CSV/XLSX de metadatos (qué se mapea / qué se
    omite). `body`: {path, perfil?, sheet?}."""
    path = str(body.get("path") or "").strip()
    if not path:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Falta 'path'")
    result = metadata_ingest.plan(db, path, body.get("perfil") or "infovariables",
                                  body.get("sheet"), body.get("name"))
    if "error" in result:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=result["error"])
    return result


@router.get("/metadata/mappings")
def metadata_mappings(
    perfil: str | None = Query(default=None),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    return metadata_ingest.list_mappings(db, perfil)


@router.post("/metadata/mappings")
def metadata_upsert_mapping(
    body: dict = Body(...),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    """Concilia un encabezado desconocido → campo destino. `body`: {perfil,
    encabezado, destino, transform?, estado?}."""
    perfil = str(body.get("perfil") or "").strip()
    encabezado = str(body.get("encabezado") or "").strip()
    if not perfil or not encabezado:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Falta 'perfil' o 'encabezado'")
    return metadata_ingest.upsert_mapping(db, perfil, encabezado, body)


@router.post("/metadata/apply")
def metadata_apply(
    body: dict = Body(...),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    """Aplica el doc: upsert de la jerarquía + variables (concilia por master_id).
    `body`: {path, perfil?, sheet?}."""
    path = str(body.get("path") or "").strip()
    if not path:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Falta 'path'")
    try:
        result = metadata_ingest.apply(db, path, body.get("perfil") or "infovariables",
                                       body.get("sheet"), body.get("name"))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=f"Ingesta falló: {exc}")
    if "error" in result:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=result["error"])
    return result


# ── Bundle ECONÓMICO macro (Fase 3) ──────────────────────────────────────────

@router.post("/economic/plan")
def economic_plan(
    body: dict = Body(...),
    _admin: CurrentUser = Depends(require_admin),
) -> dict:
    """Lista las hojas del xlsx económico (curadas / solo-bd / meta). `body.path`
    = ruta subida vía /metadata/upload."""
    path = str(body.get("path") or "").strip()
    if not path:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Falta 'path'")
    result = economic_ingest.plan(path)
    if "error" in result:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=result["error"])
    return result


@router.post("/economic/apply")
def economic_apply(
    body: dict = Body(...),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    """Ingiere el xlsx económico → economic_series/economic_panel. Por defecto solo
    las hojas curadas; `onlyCurated=false` ingiere todas (incluye RESULTADOSPOT)."""
    path = str(body.get("path") or "").strip()
    if not path:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Falta 'path'")
    try:
        result = economic_ingest.apply(
            db, path, body.get("sheets"),
            only_curated=bool(body.get("onlyCurated", True)),
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=f"Ingesta falló: {exc}")
    if "error" in result:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=result["error"])
    return result


@router.get("/economic/panels")  # lectura: el panel económico de la app la consume
def economic_panels(
    curado: bool = Query(default=False),
    _user: CurrentUser = Depends(require_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    return economic_ingest.list_panels(db, only_curated=curado)


@router.get("/economic/series")
def economic_series(
    panel: str = Query(...),
    escenario_mw: int | None = Query(default=None),
    _user: CurrentUser = Depends(require_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    return economic_ingest.series(db, panel, escenario_mw)


@router.get("/economic/scenarios")
def economic_scenarios(
    panel: str = Query(...),
    _user: CurrentUser = Depends(require_user),
    db: Session = Depends(get_db),
) -> list[int]:
    return economic_ingest.scenarios(db, panel)


# ── Normas (US08-02) ──────────────────────────────────────────────────────────

@router.get("/normas")  # lectura: la app (informe regulatorio) la consume
def list_normas(
    _user: CurrentUser = Depends(require_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    return catalog_service.list_normas(db)


@router.post("/normas", status_code=status.HTTP_201_CREATED)
def create_norma(
    body: dict = Body(...),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    return catalog_service.create_norma(db, body)


@router.patch("/normas/{norma_id}")
def update_norma(
    norma_id: str,
    body: dict = Body(...),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    updated = catalog_service.update_norma(db, norma_id, body)
    if updated is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Norma no encontrada")
    return updated


@router.delete("/normas/{norma_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_norma(
    norma_id: str,
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    if not catalog_service.delete_norma(db, norma_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Norma no encontrada")


# ── Escenarios (US08-03) ──────────────────────────────────────────────────────

@router.get("/escenarios")  # lectura: la app (panel económico) la consume
def list_escenarios(
    _user: CurrentUser = Depends(require_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    return catalog_service.list_escenarios(db)


@router.post("/escenarios", status_code=status.HTTP_201_CREATED)
def create_escenario(
    body: dict = Body(...),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    return catalog_service.create_escenario(db, body)


@router.patch("/escenarios/{esc_id}")
def update_escenario(
    esc_id: str,
    body: dict = Body(...),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    updated = catalog_service.update_escenario(db, esc_id, body)
    if updated is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Escenario no encontrado")
    return updated


@router.delete("/escenarios/{esc_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_escenario(
    esc_id: str,
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    if not catalog_service.delete_escenario(db, esc_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Escenario no encontrado")


# ── Turbinas / aerogeneradores (item 4) ───────────────────────────────────────

@router.get("/turbines")  # lectura: la app (cálculo de capacidad) la consume
def list_turbines(
    _user: CurrentUser = Depends(require_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    return catalog_service.list_turbines(db)


@router.patch("/turbines/{turbine_id}")
def update_turbine(
    turbine_id: str,
    body: dict = Body(...),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    updated = catalog_service.update_turbine(db, turbine_id, body)
    if updated is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Turbina no encontrada")
    return updated


@router.post("/turbines")  # crear (specs de ingeniería, editables en admin)
def create_turbine(
    body: dict = Body(...),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    created = catalog_service.create_turbine(db, body)
    if created is None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Ya existe una turbina con ese id")
    return created


@router.delete("/turbines/{turbine_id}")
def delete_turbine(
    turbine_id: str,
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    if not catalog_service.delete_turbine(db, turbine_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Turbina no encontrada")
    return {"ok": True}


# ── Fuentes de datos e ingesta de docs ────────────────────────────────────────
# Las rutas HTTP GET /sources y POST /ingest/{source} se ELIMINARON (#3): re-ingerían
# los SEEDS (*_seed.csv) por un clic de admin y pisaban los datos curados en BD
# (peso/polaridad/masterId editados) → corrupción silenciosa.
# El CATÁLOGO DE VARIABLES ya NO tiene seed json: su única fuente de verdad es la BD,
# poblada por la ingesta de InfoVariables (`metadata_ingest`). Real o vacío, sin proxy.
# La re-ingesta controlada de los otros docs sigue disponible SOLO por consola:
#   python -m tools.ingest_docs <source> [--destructive]
# El service `catalog_ingest` (ingest/list_sources/sync_sources) se conserva porque
# lo usan ese tool y el sync de arranque (main.py).


# ── Config editable clave→valor (US08 · Resumen del cálculo) ──────────────────
@router.get("/config/{key}")  # lectura: el informe consume p.ej. report_calc_text
def get_config(
    key: str,
    _user: CurrentUser = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict:
    """Valor JSON de `key`. `{}` si no está fijado (el front usa sus defaults)."""
    return config_service.get_config(db, key) or {}


@router.patch("/config/{key}")
def patch_config(
    key: str,
    body: dict = Body(...),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    return config_service.set_config(db, key, body)


# ── Calibración: intervalos de normalización (hexagon_meta) + parámetros globales ─
@router.get("/intervals")
def list_intervals(
    _user: CurrentUser = Depends(require_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Intervalos min–max por variable + contexto (dimensión, cómo se dibuja/usa)."""
    return calibration_service.list_intervals(db)


@router.patch("/intervals/{variable:path}")
def patch_interval(
    variable: str,
    body: dict = Body(...),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    """Edición manual del intervalo (valida vmin < vmax)."""
    res = calibration_service.update_interval(db, variable, body.get("vmin"), body.get("vmax"))
    if not res.get("ok"):
        raise HTTPException(res.get("code", 400), detail=res.get("error", "No se pudo actualizar"))
    return res


@router.post("/intervals/{variable:path}/recompute")
def recompute_interval(
    variable: str,
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    """Fija el intervalo al rango REAL de los datos (min/max actuales)."""
    res = calibration_service.recompute_interval(db, variable)
    if not res.get("ok"):
        raise HTTPException(res.get("code", 400), detail=res.get("error", "No se pudo recalcular"))
    return res


@router.post("/intervals/{variable:path}/restore-anchor")
def restore_interval_anchor(
    variable: str,
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    """Restaura el ancla OFICIAL (snapshot de la última ingesta de minmax_anchors)."""
    res = calibration_service.restore_anchor(db, variable)
    if not res.get("ok"):
        raise HTTPException(res.get("code", 404), detail=res.get("error", "No se pudo restaurar"))
    return res


@router.get("/calibration")
def get_calibration(
    _user: CurrentUser = Depends(require_user),  # lectura: el informe consume las bandas
    db: Session = Depends(get_db),
) -> dict:
    """Parámetros globales: bandas de idoneidad (media/alta) y umbral del heatmap."""
    return calibration_service.get_calibration(db)


@router.patch("/calibration")
def patch_calibration(
    body: dict = Body(...),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    res = calibration_service.set_calibration(db, body)
    if not res.get("ok"):
        raise HTTPException(res.get("code", 400), detail=res.get("error", "Valores inválidos"))
    return res
