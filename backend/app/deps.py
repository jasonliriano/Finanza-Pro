"""Dependencias FastAPI: autenticación JWT, aislamiento multiempresa, RBAC."""
from __future__ import annotations

import ipaddress

from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.config import settings
from app.db import get_db
from app.models import UserRole
from app.rbac import Permission, has_permission
from app.security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


def client_ip(request: Request) -> str:
    """IP del cliente (rate limiting / auditoría).

    Solo se confía en X-Forwarded-For si FP_TRUST_X_FORWARDED_FOR está activo
    (detrás de un proxy inverso de confianza que la sobrescribe). Se toma la
    PRIMERA IP de la cadena (la del cliente real) y se valida como dirección
    IP; si es inválida se cae a request.client.host. Sin el flag, siempre se
    usa la IP del peer: un cliente no puede falsificar su origen para evadir
    el rate limiting.
    """
    host = request.client.host if request.client else "unknown"
    if not settings.trust_x_forwarded_for:
        return host
    xff = request.headers.get("x-forwarded-for")
    if not xff:
        return host
    candidate = xff.split(",")[0].strip()
    try:
        ipaddress.ip_address(candidate)
    except ValueError:
        return host
    return candidate


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> models.User:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="No autenticado")
    try:
        payload = decode_access_token(credentials.credentials)
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Token inválido o expirado")
    if payload.get("typ") != "access":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Token de tipo incorrecto")
    user = db.get(models.User, payload.get("sub", ""))
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Usuario inactivo o inexistente")
    imp_company_id = payload.get("imp")
    if imp_company_id is not None:
        return _impersonation_view(db, user, imp_company_id)
    _assert_company_active(db, user)
    return user


def _impersonation_view(db: Session, superadmin: models.User,
                        imp_company_id: str) -> models.User:
    """Fase 28: vista transitoria company-admin durante la suplantación.

    La claim ``imp`` solo la emite el endpoint de suplantación (y la rama de
    refresh con alcance). Aquí se valida contra BD —no se confía en las
    claims—: el ``sub`` debe seguir siendo un superadmin activo y la empresa
    objetivo debe existir y estar activa. Se devuelve una instancia
    TRANSITORIA (no pertenece a la sesión: cualquier mutación sobre ella se
    descarta) con ``company_id``=objetivo y ``role``=company_admin, de modo
    que TODOS los routers existentes aplican scoping y RBAC sin cambios.
    """
    if superadmin.role != UserRole.superadmin:
        # El rol del sub cambió tras emitirse el token: la suplantación ya
        # no es válida. Mismo mensaje que un usuario inactivo (sin pista).
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Usuario inactivo o inexistente")
    company = db.get(models.Company, imp_company_id)
    if company is None or company.status != models.CompanyStatus.active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Empresa suspendida o cerrada")
    return models.User(
        id=superadmin.id,
        company_id=company.id,
        email=superadmin.email,
        password_hash=superadmin.password_hash,
        full_name=superadmin.full_name,
        role=UserRole.company_admin,
        is_active=True,
        totp_enabled=False,
    )


def _assert_company_active(db: Session, user: models.User) -> None:
    """Fase 16: bloquea el acceso si la empresa del usuario no está activa.

    Se aplica en cada request autenticado (no solo en login) para que una
    suspensión del superadmin revoque el acceso de inmediato aunque el JWT
    del usuario siga vigente. Los superadmin globales (company_id NULL) no
    tienen empresa y nunca se bloquean por esta vía.
    """
    if user.company_id is None:
        return
    company = db.get(models.Company, user.company_id)
    if company is None or company.status != models.CompanyStatus.active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Empresa suspendida o cerrada")


def require_permission(permission: Permission):
    """Dependencia que exige un permiso concreto al usuario actual."""

    def _dep(user: models.User = Depends(get_current_user)) -> models.User:
        if not has_permission(user, permission):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail="Sin permiso para esta operación")
        return user

    return _dep


def ensure_company(user: models.User) -> str:
    """Devuelve el company_id obligatorio; los superadmin pueden elegir."""
    if user.company_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Esta operación requiere una empresa asignada")
    return user.company_id


def audit(db: Session, user: models.User | None, action: str,
          entity: str | None = None, entity_id: str | None = None,
          detail: str | None = None, ip_address: str | None = None) -> None:
    """Escribe un registro de auditoría (append-only)."""
    entry = models.AuditLog(
        company_id=user.company_id if user else None,
        actor_id=user.id if user else None,
        action=action, entity=entity, entity_id=entity_id,
        detail=detail, ip_address=ip_address,
    )
    db.add(entry)


def set_total_count(response: Response, db: Session, stmt) -> None:
    """Fase 23 (P3): header ``X-Total-Count`` para los conteos "N de M".

    ``stmt`` es la consulta filtrada YA paginada (con limit/offset); el helper
    neutraliza orden/paginación antes de contar, así cada router puede llamarlo
    justo antes de retornar sin reordenar su flujo.
    """
    count_stmt = stmt.order_by(None).limit(None).offset(None)
    total = db.scalar(select(func.count()).select_from(count_stmt.subquery()))
    response.headers["X-Total-Count"] = str(total or 0)