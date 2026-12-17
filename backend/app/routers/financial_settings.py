"""Configuración financiera de la empresa + códigos de invitación (Fase 24).

Solo el rol ``company_admin`` accede a estas rutas: las condiciones
financieras por defecto (método de amortización, redondeo, periodicidad,
tasa fija, mora/gracia) viven EXCLUSIVAMENTE en el panel proveedor. El
cliente nunca las ve ni las configura; el simulador del portal y la
pre-carga de términos las consumen como valores por defecto.

Los códigos de invitación habilitan el auto-registro de clientes en el
portal (:3001): se generan aquí con ``secrets.token_urlsafe`` (inalterables
por enumeración) con usos máximos y caducidad opcionales.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timezone

from fastapi import (APIRouter, Depends, HTTPException, Query, Request,
                     Response, status)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import deps, models, schemas
from app.db import get_db
from app.deps import get_current_user
from app.models import UserRole, utcnow

router = APIRouter(prefix="/api", tags=["financial-settings"])


def _require_company_admin(
        user: models.User = Depends(get_current_user)) -> models.User:
    """Guard de rol directo: solo company_admin (no hay Permission dedicado).

    El superadmin global (company_id NULL) tampoco entra: no tiene empresa
    propia cuyas condiciones financieras pueda configurar.
    """
    if user.role != UserRole.company_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Solo el administrador de la empresa")
    return user


def get_or_create_settings(db: Session, company_id: str) -> models.CompanyFinancialSettings:
    """Devuelve la configuración financiera de la empresa, creándola con los
    defaults del modelo si aún no existe (idempotente).

    Lo usan tanto este router (GET/PUT) como el simulador del portal: la
    primera consulta crea la fila con defaults (french, half_up, monthly,
    tasa 0), de modo que el portal funciona sin configuración explícita.
    """
    settings_ = db.scalar(
        select(models.CompanyFinancialSettings).where(
            models.CompanyFinancialSettings.company_id == company_id))
    if settings_ is None:
        settings_ = models.CompanyFinancialSettings(company_id=company_id)
        db.add(settings_)
        db.flush()
    return settings_


def _as_naive_utc(dt: datetime) -> datetime:
    """Normaliza a naive UTC (SQLite no conserva tzinfo al leer)."""
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


# ---------------------------------------------------------------------------
# Configuración financiera (solo company_admin)
# ---------------------------------------------------------------------------


@router.get("/settings/financial", response_model=schemas.FinancialSettingsOut)
def get_financial_settings(db: Session = Depends(get_db),
                           user: models.User = Depends(_require_company_admin)):
    cid = deps.ensure_company(user)
    return schemas.FinancialSettingsOut.model_validate(
        get_or_create_settings(db, cid))


@router.put("/settings/financial", response_model=schemas.FinancialSettingsOut)
def put_financial_settings(body: schemas.FinancialSettingsIn,
                           request: Request,
                           db: Session = Depends(get_db),
                           user: models.User = Depends(_require_company_admin)):
    cid = deps.ensure_company(user)
    settings_ = get_or_create_settings(db, cid)
    settings_.default_method = body.default_method
    settings_.default_round_strategy = body.default_round_strategy
    settings_.default_periodicity = body.default_periodicity
    settings_.fixed_rate_pct = body.fixed_rate_pct
    settings_.late_fee_daily_rate_pct = body.late_fee_daily_rate_pct
    settings_.grace_days = body.grace_days
    settings_.updated_at = utcnow()
    db.flush()
    deps.audit(db, user, "settings.financial_updated", entity="company",
               entity_id=cid,
               detail=(f"method={body.default_method} "
                      f"rate={body.fixed_rate_pct}"),
               ip_address=request.client.host if request.client else None)
    return schemas.FinancialSettingsOut.model_validate(settings_)


# ---------------------------------------------------------------------------
# Códigos de invitación del portal cliente (solo company_admin)
# ---------------------------------------------------------------------------


@router.post("/invite-codes", response_model=schemas.InviteCodeOut,
             status_code=status.HTTP_201_CREATED)
def create_invite_code(body: schemas.InviteCodeCreate,
                       request: Request,
                       db: Session = Depends(get_db),
                       user: models.User = Depends(_require_company_admin)):
    """Genera un código de invitación aleatorio (secrets.token_urlsafe).

    El código viaja tal cual a quien deb registrarse; no es derivable ni
    enumerable. ``expires_at`` (si se envía) debe ser futuro.
    """
    cid = deps.ensure_company(user)
    if body.expires_at is not None:
        if _as_naive_utc(body.expires_at) <= _as_naive_utc(utcnow()):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                "expires_at debe ser una fecha futura")
    code = models.InviteCode(
        company_id=cid,
        code=secrets.token_urlsafe(24),
        max_uses=body.max_uses,
        created_by=user.id,
    )
    if body.expires_at is not None:
        code.expires_at = _as_naive_utc(body.expires_at)
    db.add(code)
    db.flush()
    deps.audit(db, user, "invite_code.created", entity="invite_code",
               entity_id=code.id,
               detail=f"max_uses={body.max_uses}",
               ip_address=request.client.host if request.client else None)
    return schemas.InviteCodeOut.model_validate(code)


@router.get("/invite-codes", response_model=list[schemas.InviteCodeOut])
def list_invite_codes(response: Response,
                      db: Session = Depends(get_db),
                      user: models.User = Depends(_require_company_admin),
                      limit: int = Query(default=50, ge=1, le=200),
                      offset: int = Query(default=0, ge=0)):
    cid = deps.ensure_company(user)
    stmt = (select(models.InviteCode)
            .where(models.InviteCode.company_id == cid)
            .order_by(models.InviteCode.created_at.desc())
            .offset(offset).limit(limit))
    deps.set_total_count(response, db, stmt)
    return [schemas.InviteCodeOut.model_validate(c)
            for c in db.scalars(stmt)]


@router.post("/invite-codes/{code_id}/revoke",
             response_model=schemas.InviteCodeOut)
def revoke_invite_code(code_id: str, request: Request,
                       db: Session = Depends(get_db),
                       user: models.User = Depends(_require_company_admin)):
    """Desactiva un código: los registros posteriores con él fallan 403."""
    cid = deps.ensure_company(user)
    code = db.scalar(select(models.InviteCode).where(
        models.InviteCode.id == code_id,
        models.InviteCode.company_id == cid))
    if code is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Código de invitación no encontrado")
    if code.is_active:
        code.is_active = False
        db.flush()
        deps.audit(db, user, "invite_code.revoked", entity="invite_code",
                   entity_id=code.id,
                   ip_address=request.client.host if request.client else None)
    return schemas.InviteCodeOut.model_validate(code)