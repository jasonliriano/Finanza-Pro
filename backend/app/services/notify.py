"""Notificaciones de negocio (Fase 14).

Diseño:
- `notify_roles` resuelve los usuarios ACTIVOS de la empresa con uno de los
  roles dados y crea para cada uno una notificación in-app (`Notification`) +
  una fila de outbox de correo (`EmailMessage`, status="pending").
- El servicio NO hace commit: el router que dispara el evento es dueño de la
  transacción (patrón igual que `deps.audit`).
- El canal de email es un outbox persistido, nunca SMTP inline: en producción
  un worker consume `email_messages` pendiente; en tests el outbox ES el canal
  funcional y su contenido se verifica directamente.
- Las notificaciones son direccionales (user_id): cada destinatario gestiona
  solo las suyas vía `/api/notifications`. No hay broadcast global.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models

# Roles que forman el grupo de cobranza (collection_manage en rbac.py).
COLLECTION_ROLES = [models.UserRole.company_admin, models.UserRole.manager,
                    models.UserRole.collector]

# Roles que aprueban crédito (loan_approve en rbac.py).
CREDIT_ROLES = [models.UserRole.company_admin, models.UserRole.manager]


def notify_roles(db: Session, company_id: str, roles: list[models.UserRole],
                 kind: str, title: str, body: str,
                 entity: str | None = None,
                 entity_id: str | None = None) -> int:
    """Crea notificación + outbox de email para cada usuario activo con uno de
    los roles indicados dentro de la empresa. Devuelve cuántas filas de
    notificación se crearon.

    Si no hay destinatarios (p. ej. la empresa aún no tiene usuarios de ese
    rol) no se crea nada: el evento queda registrado en auditoría, que es la
    fuente de verdad inmutable.
    """
    if not roles:
        return 0
    recipients = db.scalars(
        select(models.User).where(
            models.User.company_id == company_id,
            models.User.is_active.is_(True),
            models.User.role.in_(roles),
        )
    ).all()
    count = 0
    for user in recipients:
        db.add(models.Notification(
            company_id=company_id, user_id=user.id, kind=kind,
            title=title, body=body, entity=entity, entity_id=entity_id,
        ))
        db.add(models.EmailMessage(
            company_id=company_id, to_email=user.email,
            subject=title, body=body, status="pending",
        ))
        count += 1
    return count


def client_email_for_loan(db: Session, loan: models.Loan) -> str | None:
    """Email de la solicitud que dio origen al préstamo (Fase 26).

    La propiedad del préstamo en el portal es derivada por email (no hay FK
    User→Loan): ``loan_applications.email`` es el mismo email con el que el
    cliente se registra en el portal. Los préstamos creados por el equipo no
    tienen solicitud → None.
    """
    return db.scalars(
        select(models.LoanApplication.email).where(
            models.LoanApplication.loan_id == loan.id,
            models.LoanApplication.company_id == loan.company_id,
        ).limit(1)
    ).first()


def notify_client(db: Session, company_id: str, email: str | None, kind: str,
                  title: str, body: str, entity: str | None = None,
                  entity_id: str | None = None) -> int:
    """Notifica al cliente de portal dueño del préstamo (Fase 26).

    Resuelve el ``User`` del cliente con el mismo join por email que usa el
    portal para propiedad (``application.email == user.email`` + empresa).
    Si el cliente no tiene cuenta activa de portal no se crea nada: el evento
    queda en auditoría. Mismas garantías transaccionales que ``notify_roles``
    (el router dueño hace el commit).
    """
    if not email:
        return 0
    user = db.scalar(
        select(models.User).where(
            models.User.email == email,
            models.User.company_id == company_id,
            models.User.is_active.is_(True),
            models.User.role == models.UserRole.client,
        ).limit(1)
    )
    if user is None:
        return 0
    return notify_user(db, user, kind, title, body, entity=entity,
                       entity_id=entity_id)


def notify_user(db: Session, user: models.User, kind: str, title: str,
                body: str, entity: str | None = None,
                entity_id: str | None = None) -> int:
    """Variante direccional: notifica a un único usuario (p. ej. el actor de
    una acción sensible). Mismas garantías transaccionales que notify_roles.
    Los superadmins globales (company_id NULL) no reciben notificaciones de
    empresa."""
    if user.company_id is None:
        return 0
    db.add(models.Notification(
        company_id=user.company_id, user_id=user.id, kind=kind,
        title=title, body=body, entity=entity, entity_id=entity_id,
    ))
    db.add(models.EmailMessage(
        company_id=user.company_id, to_email=user.email,
        subject=title, body=body, status="pending",
    ))
    return 1