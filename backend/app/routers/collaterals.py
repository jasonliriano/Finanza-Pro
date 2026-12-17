"""Garantías (Fase 9): colaterales ligados a un préstamo.

El valor estimado es informativo (no altera el motor financiero). El ciclo
de vida es active → released|executed|deleted; una vez liberada, ejecutada
o eliminada la garantía no se edita (queda como trazabilidad). RBAC:
lectura con loan_read, gestión con loan_write.

Fase 23: el borrado es lógico (status="deleted") para preservar
trazabilidad; las consultas de listado lo excluyen.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import deps, models, schemas
from app.db import get_db
from app.models import utcnow
from app.rbac import Permission

router = APIRouter(prefix="/api", tags=["collaterals"])


def _get_loan(db: Session, user: models.User, loan_id: str) -> models.Loan:
    loan = db.scalar(
        select(models.Loan).where(
            models.Loan.id == loan_id,
            models.Loan.company_id == user.company_id,
        )
    )
    if loan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Préstamo no encontrado")
    return loan


def _get_collateral(db: Session, user: models.User,
                    collateral_id: str) -> models.Collateral:
    col = db.scalar(
        select(models.Collateral).where(
            models.Collateral.id == collateral_id,
            models.Collateral.company_id == user.company_id,
            models.Collateral.status != "deleted",
        )
    )
    if col is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Garantía no encontrada")
    return col


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("/loans/{loan_id}/collaterals", response_model=list[schemas.CollateralOut],
            dependencies=[Depends(deps.require_permission(Permission.loan_read))])
def list_collaterals(loan_id: str, request: Request,
                     db: Session = Depends(get_db),
                     user: models.User = Depends(deps.get_current_user)):
    _get_loan(db, user, loan_id)
    rows = db.scalars(
        select(models.Collateral)
        .where(models.Collateral.loan_id == loan_id,
               models.Collateral.company_id == user.company_id,
               models.Collateral.status != "deleted")
        .order_by(models.Collateral.created_at)
    ).all()
    return list(rows)


@router.post("/loans/{loan_id}/collaterals", response_model=schemas.CollateralOut,
             status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(deps.require_permission(Permission.loan_write))])
def create_collateral(loan_id: str, payload: schemas.CollateralCreate,
                      request: Request,
                      db: Session = Depends(get_db),
                      user: models.User = Depends(deps.get_current_user)):
    loan = _get_loan(db, user, loan_id)
    col = models.Collateral(
        company_id=loan.company_id,
        loan_id=loan.id,
        type=payload.type,
        description=payload.description,
        estimated_value=payload.estimated_value,
        currency=payload.currency or "DOP",
        reference=payload.reference,
        notes=payload.notes,
    )
    db.add(col)
    db.flush()
    deps.audit(db, user, "collateral.created", entity="collateral",
               entity_id=col.id, detail=payload.type,
               ip_address=_ip(request))
    db.commit()
    db.refresh(col)
    return col


@router.get("/collaterals/{collateral_id}", response_model=schemas.CollateralOut,
            dependencies=[Depends(deps.require_permission(Permission.loan_read))])
def get_collateral(collateral_id: str,
                   db: Session = Depends(get_db),
                   user: models.User = Depends(deps.get_current_user)):
    return _get_collateral(db, user, collateral_id)


@router.patch("/collaterals/{collateral_id}", response_model=schemas.CollateralOut,
              dependencies=[Depends(deps.require_permission(Permission.loan_write))])
def update_collateral(collateral_id: str, payload: schemas.CollateralUpdate,
                      request: Request,
                      db: Session = Depends(get_db),
                      user: models.User = Depends(deps.get_current_user)):
    col = _get_collateral(db, user, collateral_id)
    if col.status != "active":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Solo se editan garantías activas")
    if payload.description is not None:
        col.description = payload.description
    if payload.estimated_value is not None:
        col.estimated_value = payload.estimated_value
    if payload.reference is not None:
        col.reference = payload.reference
    if payload.notes is not None:
        col.notes = payload.notes
    col.updated_at = utcnow()
    db.flush()
    deps.audit(db, user, "collateral.updated", entity="collateral",
               entity_id=col.id, ip_address=_ip(request))
    db.commit()
    db.refresh(col)
    return col


@router.delete("/collaterals/{collateral_id}", status_code=status.HTTP_204_NO_CONTENT,
               dependencies=[Depends(deps.require_permission(Permission.loan_write))])
def delete_collateral(collateral_id: str, request: Request,
                      db: Session = Depends(get_db),
                      user: models.User = Depends(deps.get_current_user)):
    col = _get_collateral(db, user, collateral_id)
    if col.status != "active":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Solo se eliminan garantías activas")
    deps.audit(db, user, "collateral.deleted", entity="collateral",
               entity_id=col.id, detail=col.type, ip_address=_ip(request))
    # Fase 23: borrado lógico (trazabilidad); no se elimina la fila.
    col.status = "deleted"
    col.updated_at = utcnow()
    db.flush()
    db.commit()


@router.post("/collaterals/{collateral_id}/release",
             response_model=schemas.CollateralOut,
             dependencies=[Depends(deps.require_permission(Permission.loan_write))])
def release_collateral(collateral_id: str, request: Request,
                       db: Session = Depends(get_db),
                       user: models.User = Depends(deps.get_current_user)):
    col = _get_collateral(db, user, collateral_id)
    if col.status != "active":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Solo se liberan garantías activas")
    col.status = "released"
    col.released_at = utcnow()
    col.released_by = user.id
    col.updated_at = utcnow()
    db.flush()
    deps.audit(db, user, "collateral.released", entity="collateral",
               entity_id=col.id, ip_address=_ip(request))
    db.commit()
    db.refresh(col)
    return col


@router.post("/collaterals/{collateral_id}/execute",
             response_model=schemas.CollateralOut,
             dependencies=[Depends(deps.require_permission(Permission.loan_write))])
def execute_collateral(collateral_id: str, request: Request,
                       db: Session = Depends(get_db),
                       user: models.User = Depends(deps.get_current_user)):
    col = _get_collateral(db, user, collateral_id)
    if col.status != "active":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Solo se ejecutan garantías activas")
    col.status = "executed"
    col.released_at = utcnow()
    col.released_by = user.id
    col.updated_at = utcnow()
    db.flush()
    deps.audit(db, user, "collateral.executed", entity="collateral",
               entity_id=col.id, ip_address=_ip(request))
    db.commit()
    db.refresh(col)
    return col