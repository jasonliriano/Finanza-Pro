"""Dependencias FastAPI: autenticación JWT, aislamiento multiempresa, RBAC."""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app import models
from app.db import get_db
from app.rbac import Permission, has_permission
from app.security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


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
    _assert_company_active(db, user)
    return user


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