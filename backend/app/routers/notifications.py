"""Notificaciones in-app (Fase 14): gestión personal del buzón.

Toda operación es sobre las notificaciones DEL USUARIO AUTENTICADO
(`user_id = current_user.id`): no existe endpoint para leer el buzón ajeno,
así que el aislamiento no depende de filtros sino de diseño.

- GET  /api/notifications             → listar (filtro unread, paginado).
- GET  /api/notifications/unread-count → contador para el badge de UI.
- POST /api/notifications/{id}/read   → marcar leída (idempotente; 404 si no
  es propia — no se filtra si existe en otra cuenta).
- POST /api/notifications/read-all    → marcar todo como leído.

Decisión: leer/marcar notificaciones NO genera auditoría. La auditoría
registra eventos de NEGOCIO (quién hizo qué sobre entidades); el estado de
lectura de un buzón personal es estado de UX, no evento auditable.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app import deps, models, schemas
from app.db import get_db
from app.models import utcnow

router = APIRouter(prefix="/api", tags=["notifications"])


@router.get("/notifications", response_model=list[schemas.NotificationOut])
def list_notifications(
    response: Response,
    unread: bool | None = Query(default=None,
                                 description="true solo no leídas"),
    db: Session = Depends(get_db),
    user: models.User = Depends(deps.get_current_user),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    """Buzón personal: más reciente primero."""
    stmt = select(models.Notification).where(
        models.Notification.user_id == user.id)
    if unread is True:
        stmt = stmt.where(models.Notification.read_at.is_(None))
    elif unread is False:
        stmt = stmt.where(models.Notification.read_at.is_not(None))
    stmt = stmt.order_by(models.Notification.created_at.desc(),
                         models.Notification.id).offset(offset).limit(limit)
    deps.set_total_count(response, db, stmt)
    return list(db.scalars(stmt).all())


@router.get("/notifications/unread-count",
            response_model=schemas.UnreadCountOut)
def unread_count(
    db: Session = Depends(get_db),
    user: models.User = Depends(deps.get_current_user),
):
    n = db.scalar(
        select(func.count()).select_from(models.Notification).where(
            models.Notification.user_id == user.id,
            models.Notification.read_at.is_(None),
        ))
    return schemas.UnreadCountOut(unread=int(n or 0))


@router.post("/notifications/{notification_id}/read",
             response_model=schemas.NotificationOut)
def mark_read(notification_id: str,
               db: Session = Depends(get_db),
               user: models.User = Depends(deps.get_current_user)):
    """Marca una notificación como leída. Idempotente: conserva el primer
    read_at. 404 uniforme si no existe o no es del usuario."""
    row = db.get(models.Notification, notification_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Notificación no encontrada")
    if row.read_at is None:
        row.read_at = utcnow()
        db.flush()
    return row


@router.post("/notifications/read-all", response_model=schemas.MarkAllOut)
def mark_all_read(
    db: Session = Depends(get_db),
    user: models.User = Depends(deps.get_current_user),
):
    """Marca como leídas todas las notificaciones no leídas del usuario."""
    result = db.execute(
        update(models.Notification)
        .where(models.Notification.user_id == user.id,
               models.Notification.read_at.is_(None))
        .values(read_at=utcnow())
    )
    marked = int(result.rowcount or 0)
    db.flush()
    return schemas.MarkAllOut(marked=marked)