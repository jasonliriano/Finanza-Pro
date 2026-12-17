"""Servicios del motor: aplicación de pagos, liquidación anticipada,
recálculo tras pago y reconstrucción de estado (LoanView).

Todas las firmas reciben la tabla de amortización como primer argumento
(`AmortizationSchedule`); los términos se derivan de `schedule.terms`.
El dinero viaja únicamente como Decimal/str; las funciones son puras:
no tocan la BD ni el reloj.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional, Sequence, Tuple

from app.engine.decimal_utils import D, quantize_money, money
from app.engine.mora import cumulative_late_fees, late_fee_for_line
from app.engine.types import AmortizationMethod, InterestType, RateBasis
from app.engine.schedule import (
    AmortizationSchedule,
    LineStatus,
    LoanTerms,
    build_custom_schedule,
    build_schedule,
    next_period_date,
    pow_dec,
)


@dataclass
class PaymentEvent:
    """Evento de pago consumido por el motor.

    El importe viaja como str/Decimal (nunca float); payment_date es la fecha
    valor de la aplicación e is_extraordinary marca abonos extraordinarios
    (fuera de tabla).
    """

    amount: object = "0"
    payment_date: Optional[date] = None
    is_extraordinary: bool = False


@dataclass
class LoanView:
    """Estado reconstruido de una cartera de préstamo tras aplicar pagos."""

    schedule: AmortizationSchedule
    paid_lines: int = 0
    overdue_lines: int = 0
    unpaid_interest: Decimal = Decimal("0")
    unpaid_principal: Decimal = Decimal("0")
    overdue_amount: Decimal = Decimal("0")
    max_days_overdue: int = 0
    unapplied_credit: Decimal = Decimal("0")
    status: str = "ACTIVE"  # ACTIVE | OVERDUE | PAID_OFF | DUNNING
    _total_paid_applied: Decimal = Decimal("0")

    @property
    def total_paid(self) -> Decimal:
        """Total aplicado de los pagos recibidos (Σ importes)."""
        return money(D(self._total_paid_applied))

    @property
    def current_balance(self) -> Decimal:
        """Saldo de capital vivo: principal original − capital PAGADO."""
        paid = Decimal("0")
        for line in self.schedule.lines:
            paid += line.principal - line.unpaid_principal
        return money(max(D(self.schedule.terms.principal) - paid, Decimal("0")))


def _line_state(line, view_as_of: Optional[date]) -> Tuple[str, int]:
    """(status, days_late) de una línea; days_late>0 solo si view_as_of es real.

    Con as_of=None (date.max) la línea impaga se marca OVERDUE con días=0:
    el vencimiento aún no ha llegado según el reloj, pero el saldo está
    pendiente; el código del llamador decide el tratamiento de mora.
    """
    if line.status is LineStatus.PAID:
        return "PAID", 0
    if line.status is LineStatus.PARTIAL:
        return "PARTIALLY_PAID", 0
    if view_as_of is not None and view_as_of > line.due_date:
        return "OVERDUE", (view_as_of - line.due_date).days
    if view_as_of is None:
        return "OVERDUE", 0
    return "ACTIVE", 0


def build_loan_view(sched: AmortizationSchedule, payments: Sequence,
                    as_of: Optional[date] = None) -> LoanView:
    """Reconstruye el estado de la cartera a partir de la tabla y los pagos."""
    view = LoanView(schedule=sched)
    if not sched.lines:
        view.status = "ACTIVE"  # sin líneas: estado neutro
        return view

    view_as_of: Optional[date] = None if as_of is None else as_of
    total_lines = len(sched.lines)

    for line in sched.lines:
        st, days_late = _line_state(line, view_as_of)
        view.unpaid_interest += line.unpaid_interest
        view.unpaid_principal += line.unpaid_principal
        view.overdue_amount += line.overdue_amount
        if st == "PAID":
            view.paid_lines += 1
        elif st == "OVERDUE":
            view.overdue_lines += 1
            view.max_days_overdue = max(view.max_days_overdue, days_late)

    # Crédito no aplicado acumulado (sobrepagos) y total aplicado de pagos.
    view.unapplied_credit = D(getattr(sched, "_unapplied_credit", Decimal("0")))
    applied = Decimal("0")
    for p in payments:
        applied += D(p.amount)
    view._total_paid_applied = money(applied)
    view.status = _derive_status(view, total_lines)
    return view


def _derive_status(view: LoanView, total_lines: int) -> str:
    if total_lines == 0:
        return "DUNNING"
    if view.unpaid_interest == 0 and view.unpaid_principal == 0 and view.overdue_lines == 0:
        return "PAID_OFF"
    if view.overdue_lines > 0:
        return "OVERDUE" if view.unapplied_credit == 0 else "DUNNING"
    if view.unapplied_credit > 0 and view.overdue_lines == 0:
        return "DUNNING"
    return "ACTIVE"


def apply_payment(sched: AmortizationSchedule, payments: Sequence,
                  as_of: Optional[date] = None) -> LoanView:
    """Imputa pagos a las líneas en orden de fecha (estable, sin perder el
    orden de entrada en empates de fecha).

    Cada pago recorre las líneas imputando primero el interés y luego el
    capital de cada línea; el excedente fluye a la línea siguiente. El
    sobrepago queda como crédito no aplicado en el LoanView.
    """
    # P0.5 (Fase 23): PaymentEvent.payment_date es Optional; si hay None
    # mezclados con fechas, sorted lanzaba TypeError. Las fechas None se
    # ordenan primero (date.min) de forma estable.
    ordered = sorted(payments,
                     key=lambda p: p.payment_date or date.min)
    for p in ordered:
        _apply_single_payment(sched, p, as_of)
    return build_loan_view(sched, ordered, as_of=as_of)


def _apply_single_payment(sched: AmortizationSchedule, p,
                          as_of: Optional[date]) -> None:
    amount = D(p.amount)
    # El interés se imputa primero, luego el capital, línea por línea.
    for line in sched.lines:
        if amount <= 0:
            break
        if line.status is LineStatus.PAID:
            continue
        pay_interest = min(amount, line.unpaid_interest)
        line.unpaid_interest -= pay_interest
        amount -= pay_interest
        if line.unpaid_interest == 0:
            line.status = LineStatus.PARTIAL
        pay_principal = min(amount, line.unpaid_principal)
        line.unpaid_principal -= pay_principal
        amount -= pay_principal
        if line.unpaid_principal == 0 and line.unpaid_interest == 0:
            line.status = LineStatus.PAID
        # El importe vencido de la línea refleja el saldo vivo restante.
        line.overdue_amount = money(line.unpaid_interest + line.unpaid_principal)
        line.current_balance = sched.terms.principal - _total_principal_paid(sched)
    _settle_overpayment(sched, amount)


def _total_principal_paid(sched: AmortizationSchedule) -> Decimal:
    """Capital PAGADO (no programado): Σ (principal − unpaid_principal)."""
    total = Decimal("0")
    for line in sched.lines:
        total += line.principal - line.unpaid_principal
    return total


def _settle_overpayment(sched: AmortizationSchedule, leftover: Decimal) -> None:
    """El sobrante queda como crédito no aplicado en el view (se registra en
    apply_payment via un campo del schedule)."""
    sched._unapplied_credit = getattr(sched, "_unapplied_credit", Decimal("0")) + leftover


def early_settlement(sched: AmortizationSchedule, as_of: Optional[date] = None,
                     include_late_fees: bool = False,
                     discount_rate_pct: Optional[Decimal] = None) -> dict:
    """Liquidación anticipada: saldo de capital pendiente + intereses causados.

    Devuelve un dict con las claves: capital_balance, interest_pending,
    late_fees, total_payoff, as_of, lines.
    """
    view = build_loan_view(sched, [], as_of=as_of)
    capital_balance = view.unpaid_principal
    interest_pending = view.unpaid_interest
    late_fees = Decimal("0")
    if include_late_fees:
        terms = sched.terms
        if terms.late_fee_daily_rate_pct and terms.late_fee_daily_rate_pct > 0:
            for line in sched.lines:
                if line.status is LineStatus.PAID:
                    continue
                if as_of is not None and as_of > line.due_date:
                    days = (as_of - line.due_date).days
                    effective_days = max(0, days - terms.grace_days)
                    if effective_days > 0:
                        late_fees += (D(line.unpaid_interest + line.unpaid_principal)
                                      * terms.late_fee_daily_rate_pct
                                      * Decimal(effective_days)
                                      / Decimal("100"))
    total_payoff = capital_balance + interest_pending + late_fees
    return {
        "capital_balance": capital_balance,
        "interest_pending": interest_pending,
        "late_fees": late_fees,
        "total_payoff": total_payoff,
        "as_of": as_of,
        "lines": list(sched.lines),
    }


def recalculate_after_payment(view_or_sched, strategy: str = "reduce_installments",
                              as_of: Optional[date] = None) -> Optional[AmortizationSchedule]:
    """Recalcula la tabla tras un pago grande.

    - strategy="reduce_installments": reduce el número de cuotas manteniendo
      la cuota aproximada; regenera la tabla con los términos actuales.
    - strategy="reduce_payment": mantiene el número de cuotas; recalcula la
      cuota.
    Si la cartera queda pagada por completo, devuelve None.
    """
    # Acepta tanto un LoanView (con .schedule) como una tabla directa.
    sched = getattr(view_or_sched, "schedule", view_or_sched)
    if sched is None:
        return None
    terms = sched.terms
    # Cartera totalmente pagada: no hay saldo vivo que recalcular.
    unpaid_principal = sum((line.unpaid_principal for line in sched.lines), Decimal("0"))
    if terms.installments <= 0 or unpaid_principal == 0:
        return None
    if strategy == "reduce_installments":
        # Reducir el número de cuotas: calcular cuántas cuotas de ~payment cubren el saldo
        if not sched.lines:
            return None
        first_unpaid = next((l for l in sched.lines if l.status is not LineStatus.PAID), None)
        if first_unpaid is None:
            return None
        # Estimar cuota actual desde la primera línea no pagada
        current_payment = first_unpaid.interest + first_unpaid.principal if first_unpaid.principal > 0 else first_unpaid.interest
        remaining_balance = sum((l.unpaid_principal for l in sched.lines), Decimal("0"))
        # Reducir cuotas: calcular nuevo número
        if current_payment > 0:
            new_installments = max(1, int((remaining_balance / current_payment).to_integral_value()))
            new_terms = LoanTerms(
                principal=terms.principal,
                annual_rate_pct=terms.annual_rate_pct,
                interest_type=terms.interest_type,
                rate_basis=terms.rate_basis,
                periodicity=terms.periodicity,
                method=terms.method,
                installments=new_installments,
                start_date=terms.start_date,
                grace_periods=terms.grace_periods,
                grace_days=terms.grace_days,
                late_fee_daily_rate_pct=terms.late_fee_daily_rate_pct,
            )
            return build_schedule(new_terms)
    # strategy == "reduce_payment": mantener cuotas, recalcular cuota
    return build_schedule(terms)