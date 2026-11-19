"""
Assets públicos del catálogo (autenticados) — sirve los ÍCONOS en imagen subidos por
el admin (opción B). GET lo usan TODOS los usuarios (el ícono se ve en mapa/menú), por
eso va fuera de `/admin` y solo exige sesión, no rol admin. La SUBIDA (admin) vive en
`admin_catalog`.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from infrastructure.auth.keycloak_guard import CurrentUser, require_user
from infrastructure.db.session import get_db
from infrastructure.db import catalog_repository as repo

router = APIRouter(prefix="/catalog", tags=["catalog-assets"])


@router.get("/icons/{var_id}")
def serve_variable_icon(
    var_id: str,
    _user: CurrentUser = Depends(require_user),
    db: Session = Depends(get_db),
) -> Response:
    """Devuelve la imagen del ícono de la variable (la referencia `iconKey=img:…`)."""
    icon = repo.get_variable_icon(db, var_id)
    if icon is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Ícono no encontrado")
    return Response(
        content=icon.data,
        media_type=icon.content_type or "image/png",
        headers={"Cache-Control": "public, max-age=3600"},
    )
