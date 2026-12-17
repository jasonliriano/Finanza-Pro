"""Consulta de auditoría (Fase 17): solo lectura sobre append-only.

La tabla ``audit_logs`` es inmutable (guard ORM en ``models.py``:
UPDATE/DELETE lanzan RuntimeError). Este router únicamente ofrece
consulta filtrada y paginada:

- Los no-superadmin quedan forzados a su propia ``company_id``
  (aislamiento multiempresa estricto).
- El superadmin global (``company_id`` NULL) puede filtrar por
  ``company_id``; sin filtro ve todo, incluidos eventos globales
  (login fallido con email desconocido, actor NULL).

Leer auditoría NO genera nuevas entradas de auditoría: evitaría
recursión y ruido sin valor de seguridad.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import deps, models, schemas
from app.db import get_db
from app.models import UserRole
from app.rbac import Permission

router = APIRouter(prefix="/api", tags=["audit"])


def _naive_start(day: date) -> datetime:
    """Inicio del día en UTC, naive (SQLite no preserva tzinfo)."""
    return datetime.combine(day, time.min)


@router.get("/audit/logs", response_model=list[schemas.AuditLogOut])
def list_audit_logs(
    response: Response,
    db: Session = Depends(get_db),
    user: models.User = Depends(deps.require_permission(Permission.audit_read)),
    company_id: str | None = Query(default=None,
                                    description="Solo superadmin"),
    actor_id: str | None = Query(default=None),
    entity: str | None = Query(default=None),
    entity_id: str | None = Query(default=None),
    action: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200,
                          description="Búsqueda libre (acción/entidad/detalle)"),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    """Lista entradas de auditoría con filtros y paginación.

    Orden: ``created_at`` descendente (más reciente primero).
    """
    stmt = select(models.AuditLog)
    if user.role == UserRole.superadmin:
        # Superadmin atraviesa empresas; el filtro es optativo.
        if company_id is not None:
            stmt = stmt.where(models.AuditLog.company_id == company_id)
    else:
        # Aislamiento estricto: siempre la company del usuario.
        stmt = stmt.where(models.AuditLog.company_id == user.company_id)

    if actor_id is not None:
        stmt = stmt.where(models.AuditLog.actor_id == actor_id)
    if entity is not None:
        stmt = stmt.where(models.AuditLog.entity == entity)
    if entity_id is not None:
        stmt = stmt.where(models.AuditLog.entity_id == entity_id)
    if action is not None:
        stmt = stmt.where(models.AuditLog.action == action)
    if q and q.strip():
        # Búsqueda libre case-insensitive sobre los campos de texto.
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(
            models.AuditLog.action.ilike(like),
            models.AuditLog.entity.ilike(like),
            models.AuditLog.entity_id.ilike(like),
            models.AuditLog.detail.ilike(like),
        ))
    if date_from is not None:
        stmt = stmt.where(models.AuditLog.created_at >= _naive_start(date_from))
    if date_to is not None:
        # date_to es inclusivo: hasta el fin de ese día.
        stmt = stmt.where(
            models.AuditLog.created_at < _naive_start(date_to + timedelta(days=1)))

    stmt = stmt.order_by(models.AuditLog.created_at.desc()).offset(offset).limit(limit)
    deps.set_total_count(response, db, stmt)
    rows = db.scalars(stmt).all()
    out = [schemas.AuditLogOut.model_validate(a) for a in rows]

    # Enriquece actor_email con una sola consulta (los actor NULL se quedan en None).
    actor_ids = {a.actor_id for a in rows if a.actor_id}
    if actor_ids:
        email_by_id = dict(db.execute(
            select(models.User.id, models.User.email)
            .where(models.User.id.in_(actor_ids))
        ).all())
        for row in out:
            if row.actor_id is not None and row.actor_id in email_by_id:
                row.actor_email = email_by_id[row.actor_id]
    return out