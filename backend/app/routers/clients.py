"""CRUD de clientes: identidad fiscal RD (cédula/RNC), búsqueda y soft-delete."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import deps, models, schemas
from app.db import get_db
from app.rbac import Permission

router = APIRouter(prefix="/api", tags=["clients"])


def _get_client(db: Session, user: models.User, client_id: str) -> models.Client:
    """Cliente del empresa del usuario; cross-company → 404 (no filtrar existencia)."""
    client = db.scalar(
        select(models.Client).where(
            models.Client.id == client_id,
            models.Client.company_id == user.company_id,
        )
    )
    if client is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Cliente no encontrado")
    return client


@router.post("/clients", response_model=schemas.ClientOut,
             status_code=status.HTTP_201_CREATED)
def create_client(body: schemas.ClientCreate, request: Request,
                  db: Session = Depends(get_db),
                  user: models.User = Depends(deps.require_permission(
                      Permission.client_write))):
    cid = deps.ensure_company(user)
    # Documento único por empresa (duplicado → 409).
    dup = db.scalar(
        select(models.Client).where(
            models.Client.company_id == cid,
            models.Client.document_type == body.document_type,
            models.Client.document_number == body.document_number,
        )
    )
    if dup is not None:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Documento ya registrado en esta empresa")
    if body.document_type == "cedula" and not (body.first_name and body.last_name):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "Cédula requiere first_name y last_name")
    if body.document_type == "rnc" and not body.name:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "RNC requiere name")
    new = models.Client(
        company_id=cid,
        document_type=body.document_type,
        document_number=body.document_number,
        first_name=body.first_name,
        last_name=body.last_name,
        name=body.name,
        phone=body.phone,
    )
    db.add(new)
    db.flush()
    deps.audit(db, user, "client.created", entity="client", entity_id=new.id,
               detail=f"{body.document_type}:{body.document_number}",
               ip_address=request.client.host if request.client else None)
    return schemas.ClientOut.model_validate(new)


@router.get("/clients", response_model=list[schemas.ClientOut])
def list_clients(response: Response,
                 q: str | None = Query(default=None, max_length=100),
                 include_inactive: bool = Query(default=False),
                 limit: int = Query(default=50, ge=1, le=200),
                 offset: int = Query(default=0, ge=0),
                 db: Session = Depends(get_db),
                 user: models.User = Depends(deps.require_permission(
                     Permission.client_read))):
    stmt = select(models.Client).where(
        models.Client.company_id == user.company_id)
    if not include_inactive:
        stmt = stmt.where(models.Client.is_active.is_(True))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(
            models.Client.first_name.ilike(like),
            models.Client.last_name.ilike(like),
            models.Client.name.ilike(like),
            models.Client.document_number.ilike(like),
        ))
    stmt = stmt.order_by(models.Client.created_at.desc())
    stmt = stmt.limit(limit).offset(offset)
    deps.set_total_count(response, db, stmt)
    return [schemas.ClientOut.model_validate(c) for c in db.scalars(stmt)]


@router.get("/clients/{client_id}", response_model=schemas.ClientOut)
def get_client(client_id: str, db: Session = Depends(get_db),
               user: models.User = Depends(deps.require_permission(
                   Permission.client_read))):
    client = _get_client(db, user, client_id)
    return schemas.ClientOut.model_validate(client)


@router.patch("/clients/{client_id}", response_model=schemas.ClientOut)
def update_client(client_id: str, body: schemas.ClientUpdate, request: Request,
                  db: Session = Depends(get_db),
                  user: models.User = Depends(deps.require_permission(
                      Permission.client_write))):
    client = _get_client(db, user, client_id)
    changes = []
    for field in ("first_name", "last_name", "name", "phone"):
        value = getattr(body, field)
        if value is not None:
            setattr(client, field, value.strip() if isinstance(value, str)
                    else value)
            changes.append(field)
    db.flush()
    deps.audit(db, user, "client.updated", entity="client", entity_id=client.id,
               detail=",".join(changes) or None,
               ip_address=request.client.host if request.client else None)
    return schemas.ClientOut.model_validate(client)


@router.delete("/clients/{client_id}", response_model=schemas.ClientOut)
def deactivate_client(client_id: str, request: Request,
                      db: Session = Depends(get_db),
                      user: models.User = Depends(deps.require_permission(
                          Permission.client_write))):
    """Soft-delete: el cliente queda inactivo; la fila no se elimina."""
    client = _get_client(db, user, client_id)
    client.is_active = False
    db.flush()
    deps.audit(db, user, "client.deactivated", entity="client",
               entity_id=client.id, detail=None,
               ip_address=request.client.host if request.client else None)
    return schemas.ClientOut.model_validate(client)