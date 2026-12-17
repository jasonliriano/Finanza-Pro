"""Servicio autenticado de archivos adjuntos (Fase 25).

``GET /api/files/{asset_id}`` sirve el binario desde disco SOLO a usuarios
autenticados de la MISMA empresa que el asset (aislamiento estricto
multi-tenant: otro tenant recibe 404, nunca 403, para no revelar existencia).
El superadmin global (company_id NULL) tampoco ve assets de empresa: su
modelo de acceso cross-tenant es la impersonación, que emite un JWT con
company_id — ahí sí funciona con normalidad.

La ruta del disco jamás se expone; el cliente sólo conoce el asset id.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app import models
from app.db import get_db
from app.deps import get_current_user
from app.services import files as files_svc

router = APIRouter(prefix="/api", tags=["files"])


@router.get("/files/{asset_id}")
def get_file(asset_id: str, db: Session = Depends(get_db),
             user: models.User = Depends(get_current_user)):
    """Sirve el binario del asset con aislamiento por empresa."""
    asset = db.get(models.CompanyFile, asset_id)
    if asset is None or asset.company_id != user.company_id:
        # 404 (no 403): no revelamos que el recurso existe en otro tenant.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Archivo no encontrado")
    path = files_svc.asset_path(asset)
    return FileResponse(
        path,
        media_type=asset.content_type,
        headers={"Cache-Control": "private, max-age=300"},
    )