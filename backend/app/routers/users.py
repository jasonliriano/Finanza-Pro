"""Gestión de usuarios por empresa (company_admin) y panel superadmin."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models, schemas
from app.db import get_db
from app.deps import (audit, bearer_scheme, get_current_user,
                      require_permission, set_total_count)
from app.rbac import Permission
from app.security import (create_access_token, create_refresh_token,
                          decode_access_token, hash_password,
                          refresh_token_hash)
from app.services import ledger

router = APIRouter(prefix="/api", tags=["users"])


@router.get("/users", response_model=list[schemas.UserOut])
def list_users(response: Response,
               db: Session = Depends(get_db),
               limit: int = Query(default=50, ge=1, le=200),
               offset: int = Query(default=0, ge=0),
               user: models.User = Depends(require_permission(Permission.user_manage))):
    cid = user.company_id
    stmt = select(models.User).where(models.User.company_id == cid)
    stmt = stmt.limit(limit).offset(offset)
    set_total_count(response, db, stmt)
    return [schemas.UserOut.model_validate(u) for u in db.scalars(stmt)]


@router.post("/users", response_model=schemas.UserOut, status_code=status.HTTP_201_CREATED)
def create_user(body: schemas.UserCreate, request: Request,
                db: Session = Depends(get_db),
                user: models.User = Depends(require_permission(Permission.user_manage))):
    cid = user.company_id
    email = str(body.email).lower()
    if db.scalar(select(models.User).where(models.User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email ya registrado")
    new = models.User(company_id=cid, email=email,
                      password_hash=hash_password(body.password),
                      full_name=body.full_name.strip(),
                      role=models.UserRole(body.role))
    db.add(new)
    db.flush()
    audit(db, user, "user.created", entity="user", entity_id=new.id,
          detail=body.role, ip_address=request.client.host if request.client else None)
    return schemas.UserOut.model_validate(new)


@router.patch("/users/{user_id}", response_model=schemas.UserOut)
def update_user(user_id: str, active: bool | None = None, role: str | None = None,
                db: Session = Depends(get_db),
                user: models.User = Depends(require_permission(Permission.user_manage))):
    target = db.get(models.User, user_id)
    if target is None or target.company_id != user.company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Usuario no encontrado")
    if active is not None:
        target.is_active = active
    if role is not None:
        try:
            new_role = models.UserRole(role)
        except ValueError:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Rol inválido")
        # No se puede degradar el último company_admin activo.
        if new_role != models.UserRole.company_admin:
            admins = db.scalars(select(models.User).where(
                models.User.company_id == user.company_id,
                models.User.role == models.UserRole.company_admin,
                models.User.is_active.is_(True),
                models.User.id != user_id)).all()
            if not admins:
                raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                    "Debe existir al menos un company_admin activo")
        target.role = new_role
    audit(db, user, "user.updated", entity="user", entity_id=user_id,
          detail=f"active={active} role={role}")
    return schemas.UserOut.model_validate(target)


# ---------------------------------------------------------------- superadmin

super_router = APIRouter(prefix="/api/superadmin", tags=["superadmin"])


def _require_superadmin(user: models.User = Depends(get_current_user)) -> models.User:
    if user.role != models.UserRole.superadmin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo superadmin")
    return user


@super_router.get("/companies", response_model=list[schemas.CompanyOut])
def list_companies(db: Session = Depends(get_db),
                   _=Depends(_require_superadmin)):
    return [schemas.CompanyOut.model_validate(c) for c in db.scalars(select(models.Company))]


@super_router.post("/companies", response_model=schemas.CompanyOut,
                   status_code=status.HTTP_201_CREATED)
def create_company(body: schemas.CompanyCreate, request: Request,
                   db: Session = Depends(get_db),
                   _=Depends(_require_superadmin)):
    """El superadmin crea empresas con su admin inicial."""
    email = str(body.admin_email).lower()
    if db.scalar(select(models.User).where(models.User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email ya registrado")
    company = models.Company(name=body.name.strip(), rnc=body.rnc, currency=body.currency)
    db.add(company)
    db.flush()
    # Fase 23: el plan contable se siembra aquí (no bajo demanda en GET).
    ledger.ensure_chart(db, company.id)
    admin = models.User(company_id=company.id, email=email,
                        password_hash=hash_password(body.admin_password),
                        full_name=body.admin_full_name.strip(),
                        role=models.UserRole.company_admin)
    db.add(admin)
    db.flush()
    audit(db, None, "superadmin.company_created", entity="company",
          entity_id=company.id, detail=body.name,
          ip_address=request.client.host if request.client else None)
    return schemas.CompanyOut.model_validate(company)


@super_router.patch("/companies/{company_id}/status",
                    response_model=schemas.CompanyOut)
def set_company_status(company_id: str, body: schemas.CompanyStatusUpdate,
                       request: Request,
                       db: Session = Depends(get_db),
                       _=Depends(_require_superadmin)):
    """Suspende/reactiva/cierra una empresa.

    La suspensión es reversible (active↔suspended); ``closed`` es el estado
    definitivo del tenant. El bloqueo efectivo de los usuarios de la empresa
    se aplica en ``get_current_user`` (403), no aquí.
    """
    company = db.get(models.Company, company_id)
    if company is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Empresa no encontrada")
    new_status = models.CompanyStatus(body.status)
    old = company.status
    company.status = new_status
    audit(db, None, "superadmin.company_status_changed", entity="company",
          entity_id=company.id, detail=f"{old.value}→{new_status.value}",
          ip_address=request.client.host if request.client else None)
    return schemas.CompanyOut.model_validate(company)


@super_router.get("/users", response_model=list[schemas.SuperUserOut])
def list_all_users(company_id: str | None = None,
                    db: Session = Depends(get_db),
                    _=Depends(_require_superadmin)):
    """Visión global de usuarios; opcionalmente filtrado por empresa."""
    stmt = select(models.User)
    if company_id is not None:
        stmt = stmt.where(models.User.company_id == company_id)
    users = db.scalars(stmt).all()
    companies = {c.id: c.name for c in db.scalars(select(models.Company))}
    return [schemas.SuperUserOut(
        id=u.id, company_id=u.company_id,
        company_name=companies.get(u.company_id) if u.company_id else None,
        email=u.email, full_name=u.full_name, role=u.role.value,
        is_active=u.is_active, totp_enabled=u.totp_enabled,
    ) for u in users]


@super_router.get("/metrics", response_model=schemas.PlatformMetrics)
def platform_metrics(db: Session = Depends(get_db),
                     _=Depends(_require_superadmin)):
    """Métricas agregadas de la plataforma (conteos, sin datos de negocio)."""
    from sqlalchemy import func

    companies_by_status: dict = {}
    for st, n in db.execute(select(models.Company.status, func.count())
                             .group_by(models.Company.status)):
        companies_by_status[st.value] = n
    loans_by_status: dict = {}
    for st, n in db.execute(select(models.Loan.status, func.count())
                             .group_by(models.Loan.status)):
        loans_by_status[st] = n
    users_total = db.scalar(select(func.count()).select_from(models.User)) or 0
    users_active = db.scalar(select(func.count()).select_from(models.User)
                             .where(models.User.is_active.is_(True))) or 0
    return schemas.PlatformMetrics(
        companies_total=sum(companies_by_status.values()),
        companies_by_status=companies_by_status,
        users_total=users_total,
        users_active=users_active,
        loans_total=sum(loans_by_status.values()),
        loans_by_status=loans_by_status,
    )


# ---------------------------------------------------------------- suplantación

@super_router.post("/impersonate", response_model=schemas.TokenPair)
def impersonate_company(body: schemas.ImpersonateRequest, request: Request,
                        db: Session = Depends(get_db),
                        user: models.User = Depends(_require_superadmin)):
    """Fase 28: el superadmin supplanta una empresa y recibe tokens con
    alcance de company_admin de ESA empresa.

    El access token lleva la claim ``imp`` con la empresa objetivo;
    ``get_current_user`` la valida contra BD en cada request (el sub debe
    seguir siendo un superadmin activo y la empresa objetivo debe existir y
    estar activa) y devuelve una vista transitoria company_admin. Así todos
    los routers existentes aplican scoping y RBAC sin ningún cambio.

    El refresh token de la sesión de suplantación se marca con
    ``impersonated_company_id`` para que el endpoint /refresh rote SOLO ese
    token y no toque los refresh tokens propios del superadmin.
    """
    company = db.get(models.Company, body.company_id)
    if company is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Empresa no encontrada")
    if company.status != models.CompanyStatus.active:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Empresa suspendida o cerrada")
    # Higiene: solo una sesión de suplantación activa por superadmin.
    stale = db.scalars(select(models.RefreshToken).where(
        models.RefreshToken.user_id == user.id,
        models.RefreshToken.impersonated_company_id.isnot(None),
        models.RefreshToken.revoked.is_(False))).all()
    for tok in stale:
        tok.revoked = True
    raw = create_refresh_token()
    db.add(models.RefreshToken(
        user_id=user.id, token_hash=refresh_token_hash(raw),
        expires_at=datetime.now(timezone.utc) + timedelta(days=14),
        impersonated_company_id=company.id))
    audit(db, None, "superadmin.impersonation_started", entity="company",
          entity_id=company.id, detail=company.name,
          ip_address=request.client.host if request.client else None)
    return schemas.TokenPair(
        access_token=create_access_token(
            user.id, company.id, models.UserRole.company_admin.value,
            imp_company_id=company.id),
        refresh_token=raw)


@super_router.post("/exit", status_code=status.HTTP_204_NO_CONTENT)
def impersonation_exit(request: Request,
                       credentials=Depends(bearer_scheme),
                       db: Session = Depends(get_db)):
    """Fase 28: termina la sesión de suplantación activa.

    NO usa ``_require_superadmin``: durante la suplantación el rol efectivo
    es company_admin (vista transitoria), así que ese guard daría 403. La
    autenticidad se verifica vía la claim ``imp`` del JWT: el sub debe ser un
    superadmin activo en BD y la empresa objetivo debe existir y estar activa.
    Revoca los refresh tokens de suplantación del superadmin; el access token
    vigente caduca solo (comportamiento estándar JWT en toda la app).
    """
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No autenticado")
    try:
        payload = decode_access_token(credentials.credentials)
    except Exception:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            "Token inválido o expirado")
    if payload.get("typ") != "access":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            "Token de tipo incorrecto")
    imp_company_id = payload.get("imp")
    if not imp_company_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "No hay sesión de suplantación activa")
    user = db.get(models.User, payload.get("sub", ""))
    if user is None or not user.is_active or user.role != models.UserRole.superadmin:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            "Usuario inactivo o inexistente")
    company = db.get(models.Company, imp_company_id)
    if company is None or company.status != models.CompanyStatus.active:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Empresa suspendida o cerrada")
    toks = db.scalars(select(models.RefreshToken).where(
        models.RefreshToken.user_id == user.id,
        models.RefreshToken.impersonated_company_id.isnot(None),
        models.RefreshToken.revoked.is_(False))).all()
    for tok in toks:
        tok.revoked = True
    audit(db, None, "superadmin.impersonation_ended", entity="company",
          entity_id=imp_company_id, detail=company.name,
          ip_address=request.client.host if request.client else None)