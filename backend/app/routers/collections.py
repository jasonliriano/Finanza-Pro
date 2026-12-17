"""Cobranzas (Fase 7): mora derivada del motor + casos de cobranza.

La mora NO se persiste: se deriva en tiempo de lectura reconstruyendo la
tabla de amortización de cada préstamo activo y aplicando sus pagos
(mismo patrón que el router de préstamos). Un caso de cobranza es la
unidad de trabajo del cobrador; un préstamo puede tener como máximo un
caso abierto.
"""
from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import deps, models, schemas
from app.db import get_db
from app.models import utcnow
from app.rbac import Permission
from app.services import notify
from app.services.reports import rebuild_view

router = APIRouter(prefix="/api", tags=["collections"])


def _rebuild_view(db: Session, loan: models.Loan):
    """Reconstruye la tabla de amortización y aplica los pagos registrados.

    Delega en el helper compartido ``app.services.reports.rebuild_view``.
    """
    return rebuild_view(db, loan)


def _delinquent_rows(db: Session, user: models.User) -> list[dict]:
    """Filas de préstamos en mora (derivadas del motor).

    Un préstamo cuenta como en mora si el motor marca líneas impagas con
    vencimiento pasado (overdue_lines > 0). Solo se evalúan préstamos
    activos; los pendientes y liquidados no generan mora.
    """
    loans = db.scalars(
        select(models.Loan).where(
            models.Loan.company_id == user.company_id,
            models.Loan.status == "active",
        )
    ).all()
    rows: list[dict] = []
    for loan in loans:
        view = _rebuild_view(db, loan)
        if view.overdue_lines <= 0:
            continue
        open_case = db.scalar(
            select(models.CollectionCase).where(
                models.CollectionCase.loan_id == loan.id,
                models.CollectionCase.status == "open",
            )
        )
        rows.append({
            "loan_id": loan.id,
            "client_id": loan.client_id,
            "client_name": loan.client.full_name if loan.client else "",
            "product_name": loan.product_name,
            "overdue_amount": str(view.overdue_amount),
            "max_days_overdue": view.max_days_overdue,
            "overdue_lines": view.overdue_lines,
            "current_balance": str(view.current_balance),
            "open_case_id": open_case.id if open_case else None,
        })
    # Más días de mora primero (prioridad de cobro).
    rows.sort(key=lambda r: (-r["max_days_overdue"], r["loan_id"]))
    return rows


@router.get("/collections/delinquent", response_model=list[schemas.DelinquentLoanOut])
def list_delinquent(
    response: Response,
    request: Request,
    db: Session = Depends(get_db),
    user: models.User = Depends(deps.require_permission(Permission.loan_read)),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    """Préstamos en mora de la empresa, ordenados por días de mora."""
    rows = _delinquent_rows(db, user)
    # El orden (más días de mora primero) se hace en Python; paginar tras ordenar.
    response.headers["X-Total-Count"] = str(len(rows))
    rows = rows[offset:offset + limit]
    return [schemas.DelinquentLoanOut(**r) for r in rows]


@router.get("/collections/summary", response_model=schemas.CollectionsSummaryOut)
def collections_summary(
    request: Request,
    db: Session = Depends(get_db),
    user: models.User = Depends(deps.require_permission(Permission.loan_read)),
):
    """Resumen de mora: cuántos préstamos, monto total y casos abiertos."""
    rows = _delinquent_rows(db, user)
    total = sum((Decimal(r["overdue_amount"]) for r in rows), Decimal(0))
    max_days = max((r["max_days_overdue"] for r in rows), default=0)
    open_count = len(db.scalars(
        select(models.CollectionCase).where(
            models.CollectionCase.company_id == user.company_id,
            models.CollectionCase.status == "open",
        )
    ).all())
    return schemas.CollectionsSummaryOut(
        delinquent_loans=len(rows),
        total_overdue_amount=str(total),
        max_days_overdue=max_days,
        open_cases=open_count,
    )


def _validate_assignee(db: Session, company_id: str,
                       assigned_to: str | None) -> None:
    """Fase 23: el cobrador asignado debe ser usuario activo de la empresa.

    Levanta 422 si no existe, pertenece a otra empresa o está inactivo.
    """
    if assigned_to is None:
        return
    assignee = db.scalar(select(models.User).where(
        models.User.id == assigned_to,
        models.User.company_id == company_id,
    ))
    if assignee is None or not assignee.is_active:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Cobrador asignado inválido: debe ser un usuario activo de la empresa")


def _get_case(db: Session, user: models.User, case_id: str) -> models.CollectionCase:
    case = db.scalar(
        select(models.CollectionCase).where(
            models.CollectionCase.id == case_id,
            models.CollectionCase.company_id == user.company_id,
        )
    )
    if case is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Caso no encontrado")
    return case


@router.post("/collections/cases", response_model=schemas.CollectionCaseOut,
             status_code=status.HTTP_201_CREATED)
def create_case(body: schemas.CollectionCaseCreate, request: Request,
                db: Session = Depends(get_db),
                user: models.User = Depends(deps.require_permission(
                    Permission.collection_manage))):
    """Abre un caso de cobranza sobre un préstamo en mora.

    409 si el préstamo no está en mora o ya tiene un caso abierto.
    """
    loan = db.scalar(
        select(models.Loan).where(
            models.Loan.id == body.loan_id,
            models.Loan.company_id == user.company_id,
        )
    )
    if loan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Préstamo no encontrado")
    if loan.status != "active":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Solo se abren casos sobre préstamos activos")
    view = _rebuild_view(db, loan)
    if view.overdue_lines <= 0:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "El préstamo no está en mora")
    existing = db.scalar(
        select(models.CollectionCase).where(
            models.CollectionCase.loan_id == loan.id,
            models.CollectionCase.status == "open",
        )
    )
    if existing is not None:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "El préstamo ya tiene un caso de cobranza abierto")
    _validate_assignee(db, user.company_id, body.assigned_to)
    case = models.CollectionCase(
        company_id=user.company_id,
        loan_id=loan.id,
        client_id=loan.client_id,
        assigned_to=body.assigned_to,
        status="open",
        priority=body.priority,
        notes=body.notes,
        promise_to_pay_date=body.promise_to_pay_date,
    )
    db.add(case)
    db.flush()
    deps.audit(db, user, "collection.case_opened", entity="collection_case",
               entity_id=case.id, detail=f"loan={loan.id}",
               ip_address=request.client.host if request.client else None)
    # Fase 14: notificar al grupo de cobranza y, si hay cobrador asignado,
    # notificación direccional adicional al cobrador.
    notify.notify_roles(db, user.company_id, notify.COLLECTION_ROLES,
                        "collection.case_opened", "Caso de cobranza abierto",
                        f"Se abrió el caso {case.id} sobre el préstamo "
                        f"{loan.id}.")
    if case.assigned_to is not None:
        assignee = db.get(models.User, case.assigned_to)
        if (assignee is not None and assignee.company_id == user.company_id
                and assignee.is_active):
            notify.notify_user(db, assignee, "collection.case_opened",
                               "Caso de cobranza asignado",
                               f"Se te asignó el caso {case.id} sobre el "
                               f"préstamo {loan.id}.",
                               entity="collection_case", entity_id=case.id)
    return schemas.CollectionCaseOut.model_validate(case)


@router.get("/collections/cases", response_model=list[schemas.CollectionCaseOut])
def list_cases(
    response: Response,
    request: Request,
    db: Session = Depends(get_db),
    user: models.User = Depends(deps.require_permission(
        Permission.collection_manage)),
    status_filter: str | None = Query(default=None, alias="status"),
    assigned_to: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    stmt = select(models.CollectionCase).where(
        models.CollectionCase.company_id == user.company_id)
    if status_filter:
        stmt = stmt.where(models.CollectionCase.status == status_filter)
    if assigned_to:
        stmt = stmt.where(models.CollectionCase.assigned_to == assigned_to)
    stmt = stmt.order_by(models.CollectionCase.created_at.desc()).offset(offset).limit(limit)
    deps.set_total_count(response, db, stmt)
    return [schemas.CollectionCaseOut.model_validate(c) for c in db.scalars(stmt)]


@router.patch("/collections/cases/{case_id}", response_model=schemas.CollectionCaseOut)
def update_case(case_id: str, body: schemas.CollectionCaseUpdate,
                request: Request, db: Session = Depends(get_db),
                user: models.User = Depends(deps.require_permission(
                    Permission.collection_manage))):
    """Actualiza asignación, prioridad, notas o estado del caso."""
    case = _get_case(db, user, case_id)
    if body.assigned_to is not None:
        _validate_assignee(db, user.company_id, body.assigned_to)
        case.assigned_to = body.assigned_to
    if body.priority is not None:
        case.priority = body.priority
    if body.notes is not None:
        case.notes = body.notes
    if body.promise_to_pay_date is not None:
        case.promise_to_pay_date = body.promise_to_pay_date
    if body.status is not None:
        if body.status == "resolved" and case.status == "open":
            case.resolved_at = utcnow()
            case.resolved_by = user.id
        case.status = body.status
    db.flush()
    deps.audit(db, user, "collection.case_updated", entity="collection_case",
               entity_id=case.id, detail=body.status,
               ip_address=request.client.host if request.client else None)
    return schemas.CollectionCaseOut.model_validate(case)


@router.post("/collections/cases/{case_id}/resolve",
             response_model=schemas.CollectionCaseOut)
def resolve_case(case_id: str, request: Request, db: Session = Depends(get_db),
                 user: models.User = Depends(deps.require_permission(
                     Permission.collection_manage))):
    """Resuelve un caso abierto (marcado resuelto por el usuario actual)."""
    case = _get_case(db, user, case_id)
    if case.status != "open":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Caso en estado '{case.status}'; solo se resuelven abiertos")
    case.status = "resolved"
    case.resolved_at = utcnow()
    case.resolved_by = user.id
    db.flush()
    deps.audit(db, user, "collection.case_resolved", entity="collection_case",
               entity_id=case.id,
               ip_address=request.client.host if request.client else None)
    return schemas.CollectionCaseOut.model_validate(case)
