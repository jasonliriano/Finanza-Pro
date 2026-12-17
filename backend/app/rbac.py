"""RBAC granular: matriz rol→permisos y dependencias FastAPI.

Los permisos se definen en código (inmutables por deploy); los roles se
asignan por usuario en BD. Un superadmin global (company_id NULL) tiene
'*' y atraviesa cualquier empresa; los demás roles quedan aislados por
company_id (ver deps.py ensure_company).
"""
from __future__ import annotations

from enum import Enum

from app.models import User, UserRole


class Permission(str, Enum):
    # Empresas / suscripción
    company_manage = "company:manage"
    # Usuarios
    user_manage = "user:manage"
    # Clientes
    client_read = "client:read"
    client_write = "client:write"
    # Préstamos
    loan_read = "loan:read"
    loan_write = "loan:write"
    loan_approve = "loan:approve"
    loan_restructure = "loan:restructure"
    # Pagos / cobranzas
    payment_register = "payment:register"
    collection_manage = "collection:manage"
    # Contabilidad
    accounting_read = "accounting:read"
    accounting_write = "accounting:write"
    # Inversionistas
    investor_read = "investor:read"
    investor_manage = "investor:manage"
    # Reportes
    report_read = "report:read"
    # Auditoría
    audit_read = "audit:read"
    # Portal cliente (Fase 24): solo datos propios
    portal_read = "portal:read"
    portal_write = "portal:write"
    # Panel superadmin
    superadmin = "superadmin"


# Matriz: rol → conjunto de permisos. El superadmin global se resuelve
# aparte (permiso '*').
ROLE_PERMISSIONS: dict[UserRole, set[Permission]] = {
    UserRole.company_admin: {
        Permission.company_manage, Permission.user_manage,
        Permission.client_read, Permission.client_write,
        Permission.loan_read, Permission.loan_write, Permission.loan_approve,
        Permission.loan_restructure, Permission.payment_register,
        Permission.collection_manage, Permission.accounting_read,
        Permission.accounting_write, Permission.investor_read,
        Permission.investor_manage, Permission.report_read, Permission.audit_read,
    },
    UserRole.manager: {
        Permission.client_read, Permission.client_write,
        Permission.loan_read, Permission.loan_write, Permission.loan_approve,
        Permission.loan_restructure, Permission.payment_register,
        Permission.collection_manage, Permission.accounting_read,
        Permission.investor_read, Permission.report_read,
    },
    UserRole.credit_officer: {
        Permission.client_read, Permission.client_write,
        Permission.loan_read, Permission.loan_write,
        Permission.payment_register, Permission.report_read,
    },
    UserRole.cashier: {
        Permission.client_read, Permission.loan_read,
        Permission.payment_register,
    },
    UserRole.collector: {
        Permission.client_read, Permission.loan_read,
        Permission.payment_register, Permission.collection_manage,
    },
    UserRole.accountant: {
        Permission.client_read, Permission.loan_read,
        Permission.accounting_read, Permission.accounting_write,
        Permission.report_read,
    },
    UserRole.auditor: {
        Permission.client_read, Permission.loan_read,
        Permission.accounting_read, Permission.report_read,
        Permission.audit_read,
    },
    # Fase 24: portal cliente — permisos mínimos de "solo datos propios".
    # Los endpoints del portal filtran SIEMPRE por el usuario autenticado
    # (email único global + aislamiento de company_id): un cliente nunca ve
    # datos de otro cliente.
    UserRole.client: {Permission.portal_read, Permission.portal_write},
    UserRole.investor: {Permission.investor_read},
}


def permissions_for_role(role: UserRole) -> set[Permission]:
    if role == UserRole.superadmin:
        return {"*"}  # type: ignore[return-value]
    return ROLE_PERMISSIONS.get(role, set())


def has_permission(user: User, permission: Permission) -> bool:
    perms = permissions_for_role(user.role)
    return "*" in perms or permission in perms