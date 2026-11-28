"""
Router admin de USUARIOS — borrado del espejo local sincronizado con Keycloak.

El alta/baja/edición de usuarios vive en Keycloak (Admin API, vía el BFF de Next).
Aquí solo exponemos el borrado del ESPEJO LOCAL (`app_user`): cuando el admin
elimina DEFINITIVAMENTE un usuario en Keycloak, el BFF llama aquí para limpiar su
fila local y, en cascada, sus informes guardados. Así no quedan huérfanos. Solo admin.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from infrastructure.auth.keycloak_guard import CurrentUser, require_admin
from infrastructure.db.session import get_db
from infrastructure.db import repository

router = APIRouter(prefix="/admin/users", tags=["admin-users"])


@router.delete("/{sub}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user_mirror(
    sub: str,
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    """Borra el espejo local del usuario `sub` (y en cascada sus informes). No se
    puede eliminar la propia cuenta. Idempotente (204 aunque ya no exista)."""
    if sub == admin.sub:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="No puedes eliminar tu propia cuenta.")
    repository.delete_user(db, sub)
