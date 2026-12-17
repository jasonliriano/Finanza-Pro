"""Router de contabilidad de doble partida (Fase 11).

RBAC: lectura con ``accounting_read``; asientos manuales con
``accounting_write`` (accountant, company_admin). Los asientos automáticos
(se desembolso/cobro) los publica el propio flujo de préstamos.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import deps, models, schemas
from app.db import get_db
from app.rbac import Permission
from app.services import ledger

router = APIRouter(prefix="/api/accounting", tags=["accounting"])


def _entry_to_out(entry: models.JournalEntry, db: Session,
                   accounts: dict[str, models.Account] | None = None
                   ) -> schemas.JournalEntryOut:
    """Convierte un asiento a su salida; ``accounts`` precargado evita N+1."""
    lines = []
    for ln in entry.lines:
        acc = accounts.get(ln.account_id) if accounts else None
        if acc is None:
            acc = db.get(models.Account, ln.account_id)
        lines.append(schemas.JournalLineOut(
            account_code=acc.code, account_name=acc.name,
            account_type=acc.type, debit=str(ln.debit), credit=str(ln.credit),
            memo=ln.memo))
    return schemas.JournalEntryOut(
        id=entry.id, company_id=entry.company_id, loan_id=entry.loan_id,
        entry_date=entry.entry_date, source=entry.source,
        description=entry.description, created_by=entry.created_by,
        created_at=entry.created_at, lines=lines)


@router.get("/accounts", response_model=list[schemas.AccountOut])
def list_accounts(request: Request, db: Session = Depends(get_db),
                  user: models.User = Depends(deps.require_permission(
                      Permission.accounting_read))):
    """Plan contable de la empresa.

    Fase 23: el chart se siembra al crear la empresa (ya no bajo demanda
    en GET); los GET contables quedan de solo lectura.
    """
    cid = deps.ensure_company(user)
    rows = db.scalars(select(models.Account).where(
        models.Account.company_id == cid,
        models.Account.is_active.is_(True)).order_by(models.Account.code)).all()
    return [schemas.AccountOut.model_validate(a) for a in rows]


@router.post("/accounts", response_model=schemas.AccountOut,
             status_code=status.HTTP_201_CREATED)
def create_account(body: schemas.AccountCreate, request: Request,
                   db: Session = Depends(get_db),
                   user: models.User = Depends(deps.require_permission(
                       Permission.accounting_write))):
    """Crea una cuenta del plan contable. Duplicado de código → 409."""
    cid = deps.ensure_company(user)
    ledger.ensure_chart(db, cid)
    exists = db.scalar(select(models.Account).where(
        models.Account.company_id == cid,
        models.Account.code == body.code))
    if exists is not None:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Ya existe la cuenta con código {body.code}")
    acc = models.Account(company_id=cid, code=body.code,
                         name=body.name, type=body.type)
    db.add(acc)
    db.flush()
    deps.audit(db, user, "account.created", entity="account",
               entity_id=acc.id, detail=f"{acc.code} {acc.name}",
               ip_address=request.client.host if request.client else None)
    db.commit()
    return schemas.AccountOut.model_validate(acc)


@router.get("/entries", response_model=list[schemas.JournalEntryOut])
def list_entries(response: Response, request: Request,
                 db: Session = Depends(get_db),
                 user: models.User = Depends(deps.require_permission(
                     Permission.accounting_read)),
                 loan_id: str | None = Query(default=None),
                 source: str | None = Query(default=None),
                 limit: int = Query(default=100, ge=1, le=500),
                 offset: int = Query(default=0, ge=0)):
    """Lista asientos de la empresa, opcionales filtro loan/source."""
    stmt = select(models.JournalEntry).where(
        models.JournalEntry.company_id == user.company_id)
    if loan_id:
        stmt = stmt.where(models.JournalEntry.loan_id == loan_id)
    if source:
        stmt = stmt.where(models.JournalEntry.source == source)
    stmt = stmt.order_by(models.JournalEntry.entry_date.desc(),
                         models.JournalEntry.created_at.desc())
    stmt = stmt.limit(limit).offset(offset)
    deps.set_total_count(response, db, stmt)
    entries = db.scalars(stmt).all()
    # Precarga de cuentas en un dict (evita N+1 de db.get por línea).
    accounts = {a.id: a for a in db.scalars(
        select(models.Account).where(
            models.Account.company_id == user.company_id))}
    return [_entry_to_out(e, db, accounts) for e in entries]


@router.get("/entries/{entry_id}", response_model=schemas.JournalEntryOut)
def get_entry(entry_id: str, request: Request, db: Session = Depends(get_db),
              user: models.User = Depends(deps.require_permission(
                  Permission.accounting_read))):
    entry = db.get(models.JournalEntry, entry_id)
    if entry is None or entry.company_id != user.company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Asiento no encontrado")
    return _entry_to_out(entry, db)


@router.post("/entries", response_model=schemas.JournalEntryOut,
             status_code=status.HTTP_201_CREATED)
def create_manual_entry(body: schemas.ManualEntryIn, request: Request,
                        db: Session = Depends(get_db),
                        user: models.User = Depends(deps.require_permission(
                            Permission.accounting_write))):
    """Asiento manual cuadrado. Debe==Haber o 422; cuenta inexistente → 422."""
    from decimal import Decimal

    cid = deps.ensure_company(user)
    lines = [(ln.account_code, Decimal(ln.debit or "0"),
              Decimal(ln.credit or "0")) for ln in body.lines]
    try:
        entry = ledger.post_entry(
            db, company_id=cid, source="manual",
            description=body.description, lines=lines,
            created_by=user.id, entry_date=body.entry_date)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    db.flush()
    deps.audit(db, user, "accounting.entry_created", entity="journal_entry",
               entity_id=entry.id, detail=body.description,
               ip_address=request.client.host if request.client else None)
    db.commit()
    return _entry_to_out(entry, db)


@router.get("/trial-balance", response_model=list[schemas.TrialBalanceRowOut])
def trial_balance(request: Request, db: Session = Depends(get_db),
                  user: models.User = Depends(deps.require_permission(
                      Permission.accounting_read))):
    """Sumas por cuenta: debe, haber y saldo neto.

    Fase 23: GET de solo lectura (el chart se siembra al crear la empresa).
    """
    cid = deps.ensure_company(user)
    rows = ledger.trial_balance(db, cid)
    return [schemas.TrialBalanceRowOut(
        code=r["code"], name=r["name"], type=r["type"],
        debit=str(r["debit"]), credit=str(r["credit"]),
        balance=str(r["balance"])) for r in rows]