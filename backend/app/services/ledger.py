"""Servicio de contabilidad de doble partida (Fase 11).

Reglas del libro:
- Todo asiento cuadra: Σ(debe) == Σ(haber). Validado en ``post_entry``.
- Los asientos son inmutables: correcciones vía asientos de reverso.
- El plan contable se siembra por empresa (``ensure_chart``) con códigos
  estándar del negocio de préstamo; el accountant puede añadir cuentas.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.engine.decimal_utils import D, money

# Plan contable estándar sembrado por empresa. (code, name, type)
STANDARD_CHART: tuple[tuple[str, str, str], ...] = (
    ("1100", "Caja y bancos", "asset"),
    ("1200", "Cuentas por cobrar aprestatarios", "asset"),
    ("1300", "Cargos morosos por cobrar", "asset"),
    ("2100", "Sobrepagos de clientes (crédito)", "liability"),
    ("4100", "Ingresos por intereses", "income"),
    ("4200", "Ingresos por mora", "income"),
    ("5100", "Gastos de operación", "expense"),
)


def ensure_chart(db: Session, company_id: str) -> None:
    """Siembra el plan contable estándar si la empresa no lo tiene."""
    existing = db.scalar(
        select(models.Account).where(models.Account.company_id == company_id).limit(1))
    if existing is not None:
        return
    for code, name, atype in STANDARD_CHART:
        db.add(models.Account(company_id=company_id, code=code, name=name,
                               type=atype))
    db.flush()


def get_account(db: Session, company_id: str, code: str) -> models.Account:
    acc = db.scalar(select(models.Account).where(
        models.Account.company_id == company_id,
        models.Account.code == code,
        models.Account.is_active.is_(True)))
    if acc is None:
        raise ValueError(f"Cuenta contable inactiva o inexistente: {code}")
    return acc


def post_entry(db: Session, *, company_id: str, source: str,
               description: str, lines: Sequence[tuple[str, Decimal, Decimal]],
               loan_id: str | None = None,
               created_by: str | None = None,
               entry_date=None) -> models.JournalEntry:
    """Crea un asiento cuadrado. ``lines`` = [(code, debe, haber), ...].

    Lanza ValueError si el asiento no cuadra, hay cuenta inexistente o
    alguna línea tiene debe y haber ambos positivos.
    """
    ensure_chart(db, company_id)
    total_debit = Decimal("0")
    total_credit = Decimal("0")
    resolved: list[tuple[models.Account, Decimal, Decimal]] = []
    for code, debit, credit in lines:
        debit = money(D(debit)) if debit not in (None, "") else Decimal("0")
        credit = money(D(credit)) if credit not in (None, "") else Decimal("0")
        if debit < 0 or credit < 0:
            raise ValueError("Los importes del asiento no pueden ser negativos")
        if debit > 0 and credit > 0:
            raise ValueError(f"Línea con debe y haber a la vez: {code}")
        acc = get_account(db, company_id, code)
        resolved.append((acc, debit, credit))
        total_debit += debit
        total_credit += credit
    if total_debit != total_credit:
        raise ValueError(
            f"El asiento no cuadra: debe={total_debit} haber={total_credit}")

    entry = models.JournalEntry(
        company_id=company_id, loan_id=loan_id, source=source,
        description=description, created_by=created_by)
    if entry_date is not None:
        entry.entry_date = entry_date
    db.add(entry)
    db.flush()  # materializa entry.id
    for acc, debit, credit in resolved:
        db.add(models.JournalLine(entry_id=entry.id, account_id=acc.id,
                                   debit=debit, credit=credit))
    db.flush()
    return entry


def post_disbursement(db: Session, *, company_id: str, loan_id: str,
                      principal: object, created_by: str | None = None) -> models.JournalEntry:
    """Desembolso: debe CxC préstamo / haber Caja por el principal."""
    p = money(D(str(principal)))
    return post_entry(
        db, company_id=company_id, source="loan_disbursement",
        description=f"Desembolso de préstamo {loan_id}",
        lines=[("1200", p, Decimal("0")), ("1100", Decimal("0"), p)],
        loan_id=loan_id, created_by=created_by)


def post_payment(db: Session, *, company_id: str, loan_id: str,
                 amount: object, interest_part: object = "0",
                 principal_part: object = "0",
                 late_fee_part: object = "0",
                 created_by: str | None = None) -> models.JournalEntry:
    """Cobro de cuota: debe Caja el total; se imputa a intereses, mora y
    capital (CxC). El sobrante (sobrepago) va a pasivo 2100."""
    amt = money(D(str(amount)))
    interest = money(D(str(interest_part)))
    principal = money(D(str(principal_part)))
    late_fee = money(D(str(late_fee_part)))
    applied = interest + principal + late_fee
    overpay = amt - applied
    lines: list[tuple[str, Decimal, Decimal]] = [
        ("1100", amt, Decimal("0")),
    ]
    if interest > 0:
        lines.append(("4100", Decimal("0"), interest))
    if late_fee > 0:
        lines.append(("4200", Decimal("0"), late_fee))
    if principal > 0:
        lines.append(("1200", Decimal("0"), principal))
    if overpay != 0:
        lines.append(("2100", Decimal("0"), overpay))
    return post_entry(
        db, company_id=company_id, source="payment",
        description=f"Cobro de préstamo {loan_id}",
        lines=lines, loan_id=loan_id, created_by=created_by)


def trial_balance(db: Session, company_id: str) -> list[dict]:
    """Sumas por cuenta: (code, name, type, debit, credit, balance)."""
    rows = db.execute(select(
        models.Account,
        models.JournalLine.debit,
        models.JournalLine.credit,
    ).join(models.JournalLine,
            models.JournalLine.account_id == models.Account.id
    ).where(models.Account.company_id == company_id)).all()
    agg: dict[str, dict] = {}
    for acc, debit, credit in rows:
        slot = agg.setdefault(acc.code, {
            "code": acc.code, "name": acc.name, "type": acc.type,
            "debit": Decimal("0"), "credit": Decimal("0")})
        slot["debit"] += debit or Decimal("0")
        slot["credit"] += credit or Decimal("0")
    out = []
    for code in sorted(agg):
        s = agg[code]
        net = s["debit"] - s["credit"]
        if s["type"] in ("asset", "expense"):
            balance = net
        else:
            balance = -net
        out.append({**s, "balance": money(balance)})
    return out