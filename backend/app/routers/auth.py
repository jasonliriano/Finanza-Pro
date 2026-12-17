"""Routers de autenticación: registro de empresa, login, 2FA, refresh, logout."""
from __future__ import annotations

import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models, schemas
from app.db import get_db
from app.deps import _assert_company_active, audit, get_current_user
from app.security import (create_access_token, create_refresh_token,
                          generate_totp_secret, hash_password, refresh_token_hash,
                          totp_provisioning_uri, verify_password, verify_totp)
from app.services import ledger

router = APIRouter(prefix="/api/auth", tags=["auth"])

MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15

# --- P0.4 (Fase 23): lockout de intentos TOTP, en memoria por (usuario, IP) --
# SIN cambio de esquema: la tabla User no tiene columnas de fallos TOTP y
# añadirlas rompería la BD existente del NAS (create_all no hace ALTER sobre
# tablas ya creadas). El estado vive en el proceso: se pierde al reiniciar,
# igual que el rate limiter de main.py. Clave: (user_id, ip) → [fallos,
# bloqueado_hasta_monotonic]. OrderedDict da orden de acceso para evicción.
_TOTP_MAX_TRACKED = 10_000
_totp_failures: "OrderedDict[tuple[str, str], list]" = OrderedDict()


def _totp_evict(now: float) -> None:
    """Borra entradas inútiles (sin fallos pendientes ni bloqueo vigente)."""
    stale = [k for k, e in _totp_failures.items()
             if e[0] == 0 and e[1] <= now]
    for k in stale:
        del _totp_failures[k]
    excess = len(_totp_failures) - _TOTP_MAX_TRACKED
    if excess > 0:
        for k, _ in list(_totp_failures.items())[:excess]:
            del _totp_failures[k]


def _totp_record_failure(user_id: str, ip: str | None) -> None:
    """Cuenta un fallo TOTP; al llegar al máximo fija el lockout."""
    key = (user_id, ip or "-")
    entry = _totp_failures.get(key)
    now = time.monotonic()
    if entry is None:
        entry = [0, 0.0]
        _totp_failures[key] = entry
    entry[0] += 1
    _totp_failures.move_to_end(key)
    if entry[0] >= MAX_FAILED_LOGINS:
        entry[0] = 0
        entry[1] = now + LOCKOUT_MINUTES * 60
    if len(_totp_failures) > _TOTP_MAX_TRACKED:
        _totp_evict(now)


def _totp_is_locked(user_id: str, ip: str | None) -> bool:
    entry = _totp_failures.get((user_id, ip or "-"))
    return entry is not None and entry[1] > time.monotonic()


def _totp_clear(user_id: str, ip: str | None) -> None:
    _totp_failures.pop((user_id, ip or "-"), None)


def _as_naive_utc(dt: datetime) -> datetime:
    """Normaliza a naive UTC.

    SQLite no conserva tzinfo en columnas DateTime(timezone=True), así que
    los valores leídos de la BD llegan naive; compararlos con datetime aware
    lanza TypeError. Se estandariza todo a naive UTC antes de comparar.
    """
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _user_out(u: models.User) -> schemas.UserOut:
    return schemas.UserOut.model_validate(u)


def _issue_tokens(db: Session, user: models.User) -> schemas.TokenPair:
    """Rota el refresh token: revoca los activos y crea uno nuevo."""
    now = datetime.now(timezone.utc)
    existing = db.scalars(select(models.RefreshToken).where(
        models.RefreshToken.user_id == user.id,
        models.RefreshToken.revoked.is_(False))).all()
    for tok in existing:
        tok.revoked = True
    raw = create_refresh_token()
    db.add(models.RefreshToken(
        user_id=user.id, token_hash=refresh_token_hash(raw),
        expires_at=now + timedelta(days=14)))
    user.last_login_at = now
    user.failed_logins = 0
    return schemas.TokenPair(access_token=create_access_token(user.id, user.company_id, user.role.value),
                              refresh_token=raw)


def _check_credentials(db: Session, email: str, password: str,
                       ip: str | None) -> models.User:
    user = db.scalar(select(models.User).where(models.User.email == email.lower()))
    now = datetime.now(timezone.utc)
    if user is None:
        # Tiempo constante: hash dummy para evitar enumeración por timing.
        verify_password(password, hash_password("dummy-timing-equalizer"))
        audit(db, None, "auth.login_failed", detail=f"email desconocido: {email}", ip_address=ip)
        db.commit()  # persistir auditoría antes del rollback de get_db
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Credenciales inválidas")
    # SQLite no preserva tzinfo (lee naive); normalizar antes de comparar.
    if user.locked_until and _as_naive_utc(user.locked_until) > _as_naive_utc(now):
        raise HTTPException(status.HTTP_423_LOCKED, "Cuenta bloqueada temporalmente")
    if not verify_password(password, user.password_hash):
        user.failed_logins += 1
        if user.failed_logins >= MAX_FAILED_LOGINS:
            user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
            user.failed_logins = 0
        audit(db, user, "auth.login_failed", ip_address=ip)
        # get_db hace rollback al propagarse la excepción: sin commit previo,
        # el contador de fallos nunca acumularía y el lockout jamás se aplicaría.
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Credenciales inválidas")
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Usuario inactivo")
    _assert_company_active(db, user)
    return user


@router.post("/register-company", response_model=schemas.TokenPair,
             status_code=status.HTTP_201_CREATED)
def register_company(body: schemas.CompanyCreate, request: Request,
                     db: Session = Depends(get_db)):
    """Self-service: crea empresa + usuario company_admin y devuelve tokens."""
    ip = request.client.host if request.client else None
    email = str(body.admin_email).lower()
    if db.scalar(select(models.User).where(models.User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Ya existe un usuario con ese email")
    company = models.Company(name=body.name.strip(), rnc=body.rnc,
                             currency=body.currency)
    db.add(company)
    db.flush()
    # Fase 23: el plan contable se siembra aquí (no bajo demanda en GET).
    ledger.ensure_chart(db, company.id)
    admin = models.User(
        company_id=company.id, email=email,
        password_hash=hash_password(body.admin_password),
        full_name=body.admin_full_name.strip(),
        role=models.UserRole.company_admin,
    )
    db.add(admin)
    db.flush()
    audit(db, admin, "company.created", entity="company", entity_id=company.id,
          detail=body.name, ip_address=ip)
    audit(db, admin, "user.created", entity="user", entity_id=admin.id,
          detail=models.UserRole.company_admin.value, ip_address=ip)
    return _issue_tokens(db, admin)


@router.post("/login", response_model=schemas.LoginResponse)
def login(body: schemas.LoginRequest, request: Request,
          db: Session = Depends(get_db)):
    ip = request.client.host if request.client else None
    user = _check_credentials(db, str(body.email), body.password, ip)
    if user.totp_enabled:
        audit(db, user, "auth.login_2fa_required", ip_address=ip)
        return schemas.LoginResponse(access_token="", requires_2fa=True,
                                      user=_user_out(user))
    pair = _issue_tokens(db, user)
    audit(db, user, "auth.login", ip_address=ip)
    return schemas.LoginResponse(access_token=pair.access_token,
                                 refresh_token=pair.refresh_token,
                                 user=_user_out(user))


@router.post("/2fa/login", response_model=schemas.LoginResponse)
def login_2fa(body: schemas.TwoFactorRequest, request: Request,
              db: Session = Depends(get_db)):
    ip = request.client.host if request.client else None
    user = _check_credentials(db, str(body.email), body.password, ip)
    if not user.totp_enabled or not user.totp_secret:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "2FA no habilitado")
    # P0.4 (Fase 23): lockout de intentos TOTP (in-memory, usuario+IP),
    # análogo al lockout de contraseña de _check_credentials.
    if _totp_is_locked(user.id, ip):
        audit(db, user, "auth.2fa_locked", ip_address=ip)
        db.commit()  # persistir auditoría antes del rollback de get_db
        raise HTTPException(status.HTTP_423_LOCKED,
                            "Demasiados intentos; cuenta bloqueada temporalmente")
    if not verify_totp(user.totp_secret, body.totp_code):
        _totp_record_failure(user.id, ip)
        audit(db, user, "auth.2fa_failed", ip_address=ip)
        db.commit()  # persistir auditoría antes del rollback de get_db
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Código 2FA inválido")
    _totp_clear(user.id, ip)
    pair = _issue_tokens(db, user)
    audit(db, user, "auth.login_2fa_ok", ip_address=ip)
    return schemas.LoginResponse(access_token=pair.access_token,
                                 refresh_token=pair.refresh_token,
                                 user=_user_out(user))


@router.post("/refresh", response_model=schemas.TokenPair)
def refresh(body: schemas.RefreshRequest, db: Session = Depends(get_db)):
    tok = db.scalar(select(models.RefreshToken).where(
        models.RefreshToken.token_hash == refresh_token_hash(body.refresh_token)))
    now = datetime.now(timezone.utc)
    if tok is None or tok.revoked or _as_naive_utc(tok.expires_at) < _as_naive_utc(now):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token inválido")
    user = db.get(models.User, tok.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuario inválido")
    if tok.impersonated_company_id is not None:
        # Fase 28: refresh de una sesión de suplantación. Se rota SOLO este
        # token (mismo alcance) sin tocar los refresh tokens propios del
        # superadmin — su sesión original sobrevive intacta para el restore.
        if user.role != models.UserRole.superadmin:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuario inválido")
        company = db.get(models.Company, tok.impersonated_company_id)
        if company is None or company.status != models.CompanyStatus.active:
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                "Empresa suspendida o cerrada")
        tok.revoked = True
        raw = create_refresh_token()
        db.add(models.RefreshToken(
            user_id=user.id, token_hash=refresh_token_hash(raw),
            expires_at=now + timedelta(days=14),
            impersonated_company_id=tok.impersonated_company_id))
        return schemas.TokenPair(
            access_token=create_access_token(
                user.id, company.id, models.UserRole.company_admin.value,
                imp_company_id=company.id),
            refresh_token=raw)
    _assert_company_active(db, user)
    return _issue_tokens(db, user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(body: schemas.RefreshRequest, user: models.User = Depends(get_current_user),
           db: Session = Depends(get_db)):
    tok = db.scalar(select(models.RefreshToken).where(
        models.RefreshToken.token_hash == refresh_token_hash(body.refresh_token),
        models.RefreshToken.user_id == user.id,
        models.RefreshToken.revoked.is_(False)))
    if tok:
        tok.revoked = True
    audit(db, user, "auth.logout")


@router.get("/me", response_model=schemas.UserOut)
def me(user: models.User = Depends(get_current_user)):
    return _user_out(user)


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(body: schemas.PasswordChange, user: models.User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """Cambia la propia contraseña. Revoca todos los refresh tokens activos."""
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Contraseña actual incorrecta")
    user.password_hash = hash_password(body.new_password)
    tokens = db.scalars(select(models.RefreshToken).where(
        models.RefreshToken.user_id == user.id,
        models.RefreshToken.revoked.is_(False))).all()
    for tok in tokens:
        tok.revoked = True
    audit(db, user, "auth.password_changed")


@router.post("/2fa/enable/start", response_model=schemas.TwoFactorSetup)
def twofa_enable_start(body: schemas.TwoFactorEnableStart,
                       user: models.User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    """Paso 1 del alta de 2FA: exige la contraseña del usuario y genera el secreto.

    El secreto se persiste como pendiente (totp_enabled=False); solo se activa
    con el código TOTP correcto en /2fa/enable/confirm.
    """
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Contraseña incorrecta")
    secret = generate_totp_secret()
    user.totp_secret = secret
    audit(db, user, "auth.2fa_setup_started")
    return schemas.TwoFactorSetup(secret=secret,
                                  provisioning_uri=totp_provisioning_uri(secret, user.email))


@router.post("/2fa/enable/confirm", status_code=status.HTTP_204_NO_CONTENT)
def twofa_enable_confirm(body: schemas.TwoFactorEnableConfirm,
                         user: models.User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    """Paso 2: confirma el alta de 2FA verificando un código TOTP."""
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Contraseña incorrecta")
    if not user.totp_secret:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Primero inicie el alta de 2FA")
    if not verify_totp(user.totp_secret, body.totp_code):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Código TOTP inválido")
    user.totp_enabled = True
    audit(db, user, "auth.2fa_enabled")