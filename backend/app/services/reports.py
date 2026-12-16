"""Servicio de reportes (Fase 13): solo lectura, estado derivado del motor.

Reglas:
- El estado vivo (saldo, mora, pagado) NUNCA se persiste: se reconstruye
  con el motor financiero a partir de terms_snapshot + loan_payments.
- Los importes se calculan con Decimal (motor) y se devuelven como Decimal;
  la capa de esquemas los serializa a string en el contrato JSON.
- Las lecturas NO mutan la BD ni generan auditoría (patrón Fase 17).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.engine import (D, LineStatus, PaymentEvent, apply_payment,
                        build_schedule, money, terms_from_dict)
from app.services import ledger

# Buckets de antigüedad de mora (días corridos desde el vencimiento).
AGING_BUCKETS: tuple[str, ...] = ("1-30", "31-60", "61-90", "90+")


def rebuild_view(db: Session, loan: models.Loan,
                 as_of: Optional[date] = None):
    """Reconstruye la tabla de amortización y aplica los pagos registrados.

    Fuente única de verdad: terms_snapshot (condiciones firmadas) + filas
    loan_payments. Devuelve el LoanView del motor. Con ``as_of`` real, las
    líneas vencidas se marcan con días de mora reales (view_as_of > due_date).
    """
    terms = terms_from_dict(loan.terms_snapshot)
    sched = build_schedule(terms)
    payments = db.scalars(
        select(models.LoanPayment)
        .where(models.LoanPayment.loan_id == loan.id)
        .order_by(models.LoanPayment.payment_date, models.LoanPayment.id)
    ).all()
    events = [
        PaymentEvent(
            amount=p.amount,
            payment_date=p.payment_date,
            is_extraordinary=bool(p.is_extraordinary),
        )
        for p in payments
    ]
    return apply_payment(sched, events, as_of=as_of)


def active_loan_views(db: Session, company_id: str,
                      as_of: Optional[date] = None) -> list[tuple]:
    """[(loan, LoanView)] de cada préstamo activo, en orden de creación."""
    loans = db.scalars(
        select(models.Loan)
        .where(models.Loan.company_id == company_id,
               models.Loan.status == "active")
        .order_by(models.Loan.created_at, models.Loan.id)
    ).all()
    return [(loan, rebuild_view(db, loan, as_of=as_of)) for loan in loans]


def _month_key(value) -> str:
    """Clave 'YYYY-MM' a partir de un date/datetime (naive o aware)."""
    return f"{value.year:04d}-{value.month:02d}"


def portfolio_report(db: Session, company_id: str,
                     as_of: Optional[date] = None) -> dict:
    """Cartera viva: una fila por préstamo activo + totales agregados."""
    rows: list[dict] = []
    tot = {"loans": 0, "principal": Decimal("0"), "total_paid": Decimal("0"),
           "current_balance": Decimal("0"), "overdue_lines": 0,
           "max_days_overdue": 0}
    for loan, view in active_loan_views(db, company_id, as_of=as_of):
        principal = money(D(view.schedule.terms.principal))
        rows.append({
            "loan_id": loan.id,
            "client_id": loan.client_id,
            "client_name": loan.client.full_name if loan.client else "",
            "product_name": loan.product_name,
            "principal": principal,
            "total_paid": money(view.total_paid),
            "current_balance": money(view.current_balance),
            "unpaid_interest": money(view.unpaid_interest),
            "unpaid_principal": money(view.unpaid_principal),
            "overdue_lines": view.overdue_lines,
            "max_days_overdue": view.max_days_overdue,
            "status": view.status,
        })
        tot["loans"] += 1
        tot["principal"] += principal
        tot["total_paid"] += view.total_paid
        tot["current_balance"] += view.current_balance
        tot["overdue_lines"] += view.overdue_lines
        tot["max_days_overdue"] = max(tot["max_days_overdue"],
                                      view.max_days_overdue)
    return {
        "rows": rows,
        "totals": {k: money(v) if k != "loans" and k != "overdue_lines"
                   and k != "max_days_overdue" else v
                   for k, v in tot.items()},
    }


def _bucket_of(days: int) -> str:
    if days <= 30:
        return "1-30"
    if days <= 60:
        return "31-60"
    if days <= 90:
        return "61-90"
    return "90+"


def aging_report(db: Session, company_id: str,
                 as_of: Optional[date] = None) -> dict:
    """Antigüedad de mora con días REALES (as_of hoy por defecto).

    Solo cuenta líneas impagas con vencimiento pasado
    (as_of > line.due_date); el importe vivo de cada línea es
    unpaid_interest + unpaid_principal.
    """
    if as_of is None:
        as_of = date.today()
    buckets = {b: {"amount": Decimal("0"), "lines": 0, "loans": set()}
               for b in AGING_BUCKETS}
    loan_rows: list[dict] = []
    total = Decimal("0")
    for loan, view in active_loan_views(db, company_id, as_of=as_of):
        loan_overdue = Decimal("0")
        loan_max_days = 0
        for line in view.schedule.lines:
            if line.status is LineStatus.PAID:
                continue
            amount = money(line.unpaid_interest + line.unpaid_principal)
            if amount <= 0:
                continue
            days = (as_of - line.due_date).days
            if days <= 0:
                continue  # aún no vence: no es mora vencida
            slot = buckets[_bucket_of(days)]
            slot["amount"] += amount
            slot["lines"] += 1
            slot["loans"].add(loan.id)
            loan_overdue += amount
            loan_max_days = max(loan_max_days, days)
        if loan_overdue > 0:
            loan_rows.append({
                "loan_id": loan.id,
                "client_name": loan.client.full_name if loan.client else "",
                "overdue_amount": money(loan_overdue),
                "max_days_overdue": loan_max_days,
            })
            total += loan_overdue
    return {
        "as_of": as_of,
        "buckets": [{"bucket": b,
                     "amount": money(buckets[b]["amount"]),
                     "lines": buckets[b]["lines"],
                     "loans": len(buckets[b]["loans"])}
                    for b in AGING_BUCKETS],
        "total_overdue": money(total),
        "loans_overdue": len(loan_rows),
        "rows": loan_rows,
    }


def monthly_flow_report(db: Session, company_id: str) -> dict:
    """Flujo mensual: desembolsos por mes de approved_at vs cobros por
    mes de payment_date. Clave 'YYYY-MM', orden cronológico."""
    disbursed: dict[str, Decimal] = {}
    loans = db.scalars(
        select(models.Loan).where(
            models.Loan.company_id == company_id,
            models.Loan.approved_at.is_not(None),
        )
    ).all()
    for loan in loans:
        key = _month_key(loan.approved_at)
        disbursed[key] = disbursed.get(key, Decimal("0")) + money(
            D(str(loan.terms_snapshot.get("principal", "0"))))
    collected: dict[str, Decimal] = {}
    pays = db.scalars(
        select(models.LoanPayment).where(
            models.LoanPayment.company_id == company_id)
    ).all()
    for p in pays:
        key = _month_key(p.payment_date)
        collected[key] = collected.get(key, Decimal("0")) + money(D(p.amount))
    months = sorted(set(disbursed) | set(collected))
    rows = [{"month": m,
             "disbursed": money(disbursed.get(m, Decimal("0"))),
             "collected": money(collected.get(m, Decimal("0")))}
            for m in months]
    return {
        "rows": rows,
        "total_disbursed": money(sum(disbursed.values(), Decimal("0"))),
        "total_collected": money(sum(collected.values(), Decimal("0"))),
    }


def income_statement_report(db: Session, company_id: str) -> dict:
    """Estado de resultados desde el libro (Fase 11): ingresos vs gastos.

    Reutiliza trial_balance: el saldo neto de cuentas income es el ingreso
    y el de expense es el gasto (ver convención de ledger.trial_balance).
    """
    tb = ledger.trial_balance(db, company_id)
    rows: list[dict] = []
    total_income = Decimal("0")
    total_expense = Decimal("0")
    for r in tb:
        if r["type"] == "income":
            total_income += r["balance"]
            rows.append({"code": r["code"], "name": r["name"],
                         "type": "income", "amount": r["balance"]})
        elif r["type"] == "expense":
            total_expense += r["balance"]
            rows.append({"code": r["code"], "name": r["name"],
                         "type": "expense", "amount": r["balance"]})
    return {
        "rows": rows,
        "total_income": money(total_income),
        "total_expense": money(total_expense),
        "net_income": money(total_income - total_expense),
    }


def cash_position_report(db: Session, company_id: str,
                         as_of: Optional[date] = None) -> dict:
    """Posición de tesorería: saldos del libro (caja/CxC/mora/sobrepagos)
    cruzados con el estado vivo de la cartera derivado del motor."""
    tb = {r["code"]: r["balance"]
          for r in ledger.trial_balance(db, company_id)}
    aging = aging_report(db, company_id, as_of=as_of)
    outstanding = Decimal("0")
    for _loan, view in active_loan_views(db, company_id, as_of=as_of):
        outstanding += view.current_balance
    cash = tb.get("1100", Decimal("0"))
    receivables = tb.get("1200", Decimal("0"))
    late_fees = tb.get("1300", Decimal("0"))
    overpay = tb.get("2100", Decimal("0"))
    return {
        "cash": money(cash),
        "receivables": money(receivables),
        "late_fees_receivable": money(late_fees),
        "overpayments_liability": money(overpay),
        "outstanding_balance": money(outstanding),
        "overdue_amount": aging["total_overdue"],
        "net_position": money(cash + receivables - overpay),
    }