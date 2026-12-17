"""Perfil de la empresa (Fase 25): contacto/marca + logo.

Solo el rol ``company_admin`` accede: el perfil de empresa (teléfono,
dirección, email, website) y el logo son datos de marca que vive EXCLU-
SIVAMENTE en el panel proveedor y se consumen después en los PDFs
informativos y el portal. El superadmin global (company_id NULL) tampoco
entra: no tiene empresa propia que editar (para eso está la impersonación).

El logo se guarda como ``CompanyFile`` (kind=company_logo) vía
``services.files``; reemplazar el logo borra el anterior del disco.
"""
from __future__ import annotations

from fastapi import (APIRouter, Depends, File, HTTPException, Request,
                     UploadFile, status)
from sqlalchemy.orm import Session

from app import deps, models, schemas, services
from app.db import get_db
from app.deps import get_current_user
from app.models import FileKind, UserRole
from app.routers.financial_settings import _require_company_admin
from app.services import files as files_svc

router = APIRouter(prefix="/api", tags=["company"])


def _get_company(db: Session, user: models.User) -> models.Company:
    """Empresa del company_admin autenticado (400 si no tiene, aunque el
    guard de rol ya lo exige; doble salvaguarda por si cambian los roles)."""
    company = db.get(models.Company, user.company_id or "")
    if company is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Empresa no encontrada")
    return company


@router.get("/company/profile", response_model=schemas.CompanyProfileOut)
def get_profile(db: Session = Depends(get_db),
                user: models.User = Depends(_require_company_admin)):
    company = _get_company(db, user)
    return schemas.CompanyProfileOut.model_validate(company)


@router.put("/company/profile", response_model=schemas.CompanyProfileOut)
def update_profile(body: schemas.CompanyProfileIn,
                   request: Request,
                   db: Session = Depends(get_db),
                   user: models.User = Depends(_require_company_admin)):
    company = _get_company(db, user)
    ip = request.client.host if request.client else None
    changed: list[str] = []
    for field in ("phone", "address", "email", "website"):
        value = getattr(body, field)
        if getattr(company, field) != value:
            changed.append(field)
            setattr(company, field, value)
    if changed:
        deps.audit(db, user, "company.profile_update", entity="company",
                   entity_id=company.id, detail=",".join(changed),
                   ip_address=ip)
    db.flush()
    return schemas.CompanyProfileOut.model_validate(company)


@router.post("/company/logo", response_model=schemas.CompanyProfileOut)
async def upload_logo(request: Request, file: UploadFile = File(...),
                      db: Session = Depends(get_db),
                      user: models.User = Depends(_require_company_admin)):
    """Sube/reemplaza el logo. Valida MIME + magic bytes + tamaño (413/415)."""
    company = _get_company(db, user)
    ip = request.client.host if request.client else None
    content = await file.read()
    asset = files_svc.save_image(
        db, company_id=company.id, kind=FileKind.company_logo,
        filename=file.filename, content=content,
        content_type=file.content_type)
    old_id = company.logo_asset_id
    company.logo_asset_id = asset.id
    if old_id and old_id != asset.id:
        old = db.get(models.CompanyFile, old_id)
        if old is not None:
            files_svc.delete_asset(db, old)
    deps.audit(db, user, "company.logo_upload", entity="company",
               entity_id=company.id, detail=asset.content_type, ip_address=ip)
    db.flush()
    return schemas.CompanyProfileOut.model_validate(company)


@router.delete("/company/logo", response_model=schemas.CompanyProfileOut)
def delete_logo(request: Request,
                db: Session = Depends(get_db),
                user: models.User = Depends(_require_company_admin)):
    """Elimina el logo actual (binario + metadato) y deja logo_asset_id NULL."""
    company = _get_company(db, user)
    ip = request.client.host if request.client else None
    old_id = company.logo_asset_id
    if old_id:
        old = db.get(models.CompanyFile, old_id)
        company.logo_asset_id = None
        if old is not None:
            files_svc.delete_asset(db, old)
        deps.audit(db, user, "company.logo_delete", entity="company",
                   entity_id=company.id, ip_address=ip)
    db.flush()
    return schemas.CompanyProfileOut.model_validate(company)