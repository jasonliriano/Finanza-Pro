"""Inversionistas (Fase 12): aportes de capital y rendimiento estimado.

Un Investment liga capital a un inversionista: vía usuario de la empresa
(investor_user_id) o vía nombre externo (investor_name); el router exige
exactamente una vía. Ciclo de vida: active → withdrawn (unidireccional).

El rendimiento estimado NO se persiste: se deriva en lectura como prorrata
del ingreso neto por intereses (cuenta contable 4100) sobre el capital
activo de cada inversionista. RBAC: lectura investor_read, gestión
investor_manage (solo company_admin). El rol investor solo ve sus propios
aportes.
"""
from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import deps, models, schemas
from app.db import get_db
from app.engine.decimal_utils import money
from app.rbac import Permission, UserRole
from app.services import notify

router = APIRouter(prefix="/api", tags=["investments"])


def _get_investment(db: Session, user: models.User,
                    investment_id: str) -> models.Investment:
    inv = db.scalar(
        select(models.Investment).where(
            models.Investment.id == investment_id,
            models.Investment.company_id == user.company_id,
        )
    )
    if inv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Inversión no encontrada")
    # El rol investor solo puede ver sus propios aportes (no filtrar
    # existencia ajena: 404 uniforme).
    if user.role == UserRole.investor and inv.investor_user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Inversión no encontrada")
    return inv


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _net_interest_income(db: Session, company_id: str) -> Decimal:
    """Ingreso neto por intereses: Σ(haber) − Σ(debe) de la cuenta 4100."""
    row = db.execute(
        select(
            func.coalesce(func.sum(models.JournalLine.credit), 0)
            - func.coalesce(func.sum(models.JournalLine.debit), 0),
        ).join(
            models.Account,
            models.Account.id == models.JournalLine.account_id,
        ).where(
            models.JournalEntry.id == models.JournalLine.entry_id,
            models.Account.company_id == company_id,
            models.Account.code == "4100",
        )
    ).one()
    return Decimal(str(row[0]))


@router.post("/investments", response_model=schemas.InvestmentOut,
             status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(deps.require_permission(
                 Permission.investor_manage))])
def create_investment(payload: schemas.InvestmentCreate, request: Request,
                      db: Session = Depends(get_db),
                      user: models.User = Depends(deps.get_current_user)):
    cid = deps.ensure_company(user)
    amount = Decimal(payload.amount)
    if amount <= 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "El aporte debe ser mayor que cero")

    investor_name = payload.investor_name
    if payload.investor_user_id:
        target = db.scalar(
            select(models.User).where(
                models.User.id == payload.investor_user_id,
                models.User.company_id == user.company_id,
            )
        )
        if target is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND,
                                "Inversionista no encontrado en la empresa")
        investor_name = investor_name or target.full_name
    elif not investor_name or not investor_name.strip():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Indique investor_user_id o investor_name")

    inv = models.Investment(
        company_id=cid,
        investor_user_id=payload.investor_user_id,
        investor_name=investor_name.strip() if investor_name else None,
        amount=amount,
        date=payload.date,
        notes=payload.notes,
    )
    db.add(inv)
    db.flush()
    deps.audit(db, user, "investment.created", entity="investment",
               entity_id=inv.id, detail=str(amount), ip_address=_ip(request))
    db.commit()
    db.refresh(inv)
    return inv


@router.get("/investments", response_model=list[schemas.InvestmentOut],
            dependencies=[Depends(deps.require_permission(
                Permission.investor_read))])
def list_investments(response: Response,
                     status_filter: str | None = None,
                     limit: int = Query(default=50, ge=1, le=200),
                     offset: int = Query(default=0, ge=0),
                     db: Session = Depends(get_db),
                     user: models.User = Depends(deps.get_current_user)):
    stmt = select(models.Investment).where(
        models.Investment.company_id == user.company_id)
    if user.role == UserRole.investor:
        stmt = stmt.where(models.Investment.investor_user_id == user.id)
    if status_filter:
        stmt = stmt.where(models.Investment.status == status_filter)
    stmt = stmt.order_by(models.Investment.date,
                         models.Investment.created_at)
    stmt = stmt.limit(limit).offset(offset)
    deps.set_total_count(response, db, stmt)
    return list(db.scalars(stmt).all())


@router.get("/investments/summary", response_model=schemas.InvestmentSummaryOut,
            dependencies=[Depends(deps.require_permission(
                Permission.investor_read))])
def investment_summary(db: Session = Depends(get_db),
                       user: models.User = Depends(deps.get_current_user)):
    stmt = select(models.Investment).where(
        models.Investment.company_id == user.company_id)
    if user.role == UserRole.investor:
        stmt = stmt.where(models.Investment.investor_user_id == user.id)
    invs = list(db.scalars(stmt).all())

    total_active = Decimal("0")
    total_withdrawn = Decimal("0")
    active_count = 0
    per_investor: dict[tuple, Decimal] = {}
    for inv in invs:
        if inv.status == "active":
            total_active += inv.amount
            active_count += 1
            key = (inv.investor_user_id, inv.investor_name or "")
            per_investor[key] = per_investor.get(key, Decimal("0")) + inv.amount
        elif inv.status == "withdrawn":
            total_withdrawn += inv.amount

    net_interest = _net_interest_income(db, user.company_id)
    rows = []
    for (uid, name), active in sorted(per_investor.items(),
                                      key=lambda kv: kv[1], reverse=True):
        share = (active / total_active * net_interest) if total_active > 0 \
            else Decimal("0")
        rows.append(schemas.InvestmentSummaryRowOut(
            investor_user_id=uid,
            investor_name=name,
            active_amount=str(money(active)),
            estimated_return=str(money(share)),
        ))
    return schemas.InvestmentSummaryOut(
        total_active=str(money(total_active)),
        total_withdrawn=str(money(total_withdrawn)),
        active_count=active_count,
        net_interest_income=str(money(net_interest)),
        rows=rows,
    )


@router.get("/investments/{investment_id}",
            response_model=schemas.InvestmentOut,
            dependencies=[Depends(deps.require_permission(
                Permission.investor_read))])
def get_investment(investment_id: str,
                   db: Session = Depends(get_db),
                   user: models.User = Depends(deps.get_current_user)):
    return _get_investment(db, user, investment_id)


@router.post("/investments/{investment_id}/withdraw",
             response_model=schemas.InvestmentOut,
             dependencies=[Depends(deps.require_permission(
                 Permission.investor_manage))])
def withdraw_investment(investment_id: str, request: Request,
                        db: Session = Depends(get_db),
                        user: models.User = Depends(deps.get_current_user)):
    inv = _get_investment(db, user, investment_id)
    if inv.status != "active":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Solo se retiran inversiones activas")
    inv.status = "withdrawn"
    inv.withdrawn_at = models.utcnow()
    inv.withdrawn_by = user.id
    db.flush()
    deps.audit(db, user, "investment.withdrawn", entity="investment",
               entity_id=inv.id, detail=str(inv.amount), ip_address=_ip(request))
    # Fase 14: notificar a los gestores de inversión (investor_manage).
    notify.notify_roles(db, user.company_id, [UserRole.company_admin],
                        "investment.withdrawn", "Inversión retirada",
                        f"La inversión {inv.id} por {inv.amount} fue retirada.")
    db.commit()
    db.refresh(inv)
    return inv