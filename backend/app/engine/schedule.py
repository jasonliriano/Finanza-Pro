"""Generación de tablas de amortización.

Soporta: sistema francés (cuota constante), alemán (capital constante),
bullet (intereses periódicos + capital al vencimiento), pago único al
vencimiento (flat_interest_at_maturity) y períodos de gracia.

La tasa periódica se deriva de las condiciones del préstamo según:
- RateBasis.ANNUAL  -> conversión NOMINAL simple: r_período = r_anual / ppy
  (el producto financiero opera con tasas nominales; no se usa
  capitalización efectiva para evitar mezclar bases).
- RateBasis.PERIODIC -> la tasa ya es por período.
- RateBasis.FLAT_ANNUAL -> tasa plana: interés = capital_inicial * tasa.

El interés de cada línea se calcula EXCLUSIVAMENTE según InterestType:
- FLAT_INIT/SIMPLE_INIT: interés = capital inicial * tasa (constante).
- OUTSTANDING/COMPOUND: interés = saldo insoluto * tasa.
Nunca se mezclan ambas bases dentro de un mismo préstamo.
"""
from __future__ import annotations

import decimal
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import List, Optional

from app.engine.decimal_utils import D, WORKING_PREC, quantize_money, money
from app.engine.dates import next_period_date
from app.engine.types import (
    AmortizationMethod,
    InterestType,
    LineStatus,
    Periodicity,
    RateBasis,
    RoundStrategy,
)


def pow_dec(base: Decimal, exp: Decimal) -> Decimal:
    """Potencia Decimal de precisión arbitraria (base > 0)."""
    base = D(base)
    if base <= 0:
        raise ValueError("pow_dec requiere base positiva")
    if base == 1:
        return Decimal(1)
    with decimal.localcontext() as ctx:
        ctx.prec = WORKING_PREC + 6
        return (base.ln() * D(exp)).exp()


@dataclass
class LoanTerms:
    """Condiciones financieras de un préstamo (snapshot inmutable una vez
    emitidas). Los campos se aceptan en tipos laxos y se coercean aquí."""

    principal: object = "0"
    annual_rate_pct: object = "0"
    interest_type: InterestType = InterestType.OUTSTANDING
    rate_basis: RateBasis = RateBasis.ANNUAL
    periodicity: Periodicity = Periodicity.MONTHLY
    method: AmortizationMethod = AmortizationMethod.FRENCH
    installments: int = 1
    # Fecha de referencia (desembolso, "período 0"). La cuota 1 vence
    # start_date + 1 período. NO es la fecha de vencimiento de la cuota 1.
    start_date: Optional[date] = None
    grace_periods: int = 0
    # Gracia en DÍAS para cargos morosos (independiente de grace_periods).
    grace_days: int = 0
    # Tasa diaria de mora en % (0 = sin mora proporcional).
    late_fee_daily_rate_pct: object = "0"
    round_strategy: RoundStrategy = RoundStrategy.HALF_UP

    def __post_init__(self) -> None:
        self.principal = money(D(self.principal))
        self.annual_rate_pct = D(self.annual_rate_pct)
        self.interest_type = InterestType(self.interest_type)
        self.rate_basis = RateBasis(self.rate_basis)
        self.periodicity = Periodicity(self.periodicity)
        self.method = AmortizationMethod(self.method)
        self.round_strategy = RoundStrategy(self.round_strategy)
        self.installments = int(self.installments)
        self.grace_days = max(0, int(self.grace_days))
        self.late_fee_daily_rate_pct = D(self.late_fee_daily_rate_pct)
        if self.late_fee_daily_rate_pct < 0:
            raise ValueError("late_fee_daily_rate_pct no puede ser negativa")
        if self.installments < 1:
            raise ValueError("installments debe ser >= 1")
        if self.grace_periods < 0:
            raise ValueError("grace_periods no puede ser negativa")
        if self.grace_periods >= self.installments:
            raise ValueError("grace_periods debe ser menor que installments")
        if self.principal < 0:
            raise ValueError("principal no puede ser negativo")
        if self.annual_rate_pct < 0:
            raise ValueError("tasa no puede ser negativa")
        if self.start_date is None:
            raise ValueError("start_date es obligatorio")

    # -- cálculo de tasa periódica -------------------------------------
    @property
    def periods_per_year(self) -> int:
        return self.periodicity.periods_per_year

    def periodic_rate(self) -> Decimal:
        """Tasa decimal por período según base de tasa."""
        r_annual = D(self.annual_rate_pct) / Decimal(100)
        if self.rate_basis == RateBasis.PERIODIC:
            return r_annual
        if self.rate_basis == RateBasis.FLAT_ANNUAL:
            # Tasa plana anual: interés total = capital * tasa * años.
            return r_annual / Decimal(self.periods_per_year)
        # RateBasis.ANNUAL: conversión NOMINAL simple r / ppy. La conversión
        # efectiva ((1+r)^(1/ppy) - 1) NO se usa: el producto opera con tasas
        # nominales y así se evita mezclar bases de cálculo.
        if r_annual == 0:
            return Decimal(0)
        return r_annual / Decimal(self.periods_per_year)

    def interest_of_line(self, balance: Decimal) -> Decimal:
        """Interés de una línea según InterestType (nunca mezcla bases)."""
        r = self.periodic_rate()
        if self.interest_type in (InterestType.FLAT_INIT, InterestType.SIMPLE_INIT):
            base = self.principal
        else:
            base = D(balance)
        if r == 0:
            return money(0)
        return quantize_money(base * r, self.round_strategy)

    @property
    def amortizing_installments(self) -> int:
        """Períodos que amortizan capital (excluye gracia)."""
        return self.installments - self.grace_periods


@dataclass
class ScheduleLine:
    number: int
    due_date: date
    beginning_balance: Decimal
    interest: Decimal
    principal: Decimal
    total_payment: Decimal
    ending_balance: Decimal
    # Estado de pago y saldos vivos (mutados por service._apply_single_payment).
    # Los campos de pago aceptan None como centinela y se inicializan en
    # __post_init__ con sus valores programados equivalentes.
    status: LineStatus = LineStatus.PENDING
    unpaid_interest: Optional[Decimal] = None
    unpaid_principal: Optional[Decimal] = None
    overdue_amount: Optional[Decimal] = None
    current_balance: Optional[Decimal] = None

    def __post_init__(self) -> None:
        self.status = LineStatus(self.status)
        if self.unpaid_interest is None:
            self.unpaid_interest = D(self.interest)
        if self.unpaid_principal is None:
            self.unpaid_principal = D(self.principal)
        if self.overdue_amount is None:
            self.overdue_amount = D(self.total_payment)
        if self.current_balance is None:
            self.current_balance = D(self.ending_balance)


@dataclass
class AmortizationSchedule:
    terms: LoanTerms
    lines: List[ScheduleLine] = field(default_factory=list)

    @property
    def principal(self) -> Decimal:
        """Capital original del préstamo (atajo a terms.principal)."""
        return self.terms.principal

    @property
    def total_principal(self) -> Decimal:
        return sum((l.principal for l in self.lines), Decimal(0))

    @property
    def total_interest(self) -> Decimal:
        return sum((l.interest for l in self.lines), Decimal(0))

    @property
    def total_paid(self) -> Decimal:
        return sum((l.total_payment for l in self.lines), Decimal(0))


def _french_payment(principal: Decimal, r: Decimal, n: int,
                     strategy: RoundStrategy) -> Decimal:
    """Cuota constante del sistema francés sobre n períodos."""
    if n <= 0:
        raise ValueError("n debe ser >= 1")
    if principal == 0:
        return money(0)
    if r == 0:
        return quantize_money(principal / Decimal(n), strategy)
    f = pow_dec(Decimal(1) + r, Decimal(n))
    pmt = principal * (r * f) / (f - Decimal(1))
    return quantize_money(pmt, strategy)


def build_schedule(terms: LoanTerms) -> AmortizationSchedule:
    """Genera la tabla de amortización completa según las condiciones."""
    P = terms.principal
    n = terms.installments
    g = terms.grace_periods
    r = terms.periodic_rate()
    strategy = terms.round_strategy
    interest_type = terms.interest_type
    method = terms.method

    lines: List[ScheduleLine] = []

    if method == AmortizationMethod.CUSTOM:
        raise ValueError(
            "CUSTOM requiere un plan explícito de cuotas; use "
            "build_custom_schedule con la lista de importes"
        )

    if method == AmortizationMethod.FRENCH:
        n_amort = terms.amortizing_installments
        pmt = _french_payment(P, r, n_amort, strategy)
        balance = P
        for i in range(1, n + 1):
            due = next_period_date(terms.start_date,
                                   terms.periodicity, i)
            beginning = balance
            interest = terms.interest_of_line(beginning)
            if i <= g:
                # Período de gracia: solo interés, no amortiza.
                principal_part = money(0)
            else:
                principal_part = quantize_money(pmt - interest, strategy)
                if principal_part > beginning:
                    principal_part = beginning
            if i == n:
                # Última cuota ajusta para cerrar el saldo en cero exacto.
                principal_part = beginning
            payment = quantize_money(interest + principal_part, strategy)
            ending = beginning - principal_part
            lines.append(ScheduleLine(
                number=i, due_date=due, beginning_balance=quantize_money(beginning, strategy),
                interest=interest, principal=principal_part,
                total_payment=payment, ending_balance=quantize_money(ending, strategy),
            ))
            balance = ending
        return AmortizationSchedule(terms=terms, lines=lines)

    if method == AmortizationMethod.GERMAN:
        n_amort = terms.amortizing_installments
        # Capital "constante" repartido por resto mayoritario: todos los
        # capitales difieren como máximo 0.01 y su suma es P exacto.
        if n_amort > 0:
            total_cents = int((P * Decimal(100)).to_integral_value(
                decimal.ROUND_HALF_UP))
            base_cents, extra_cents = divmod(total_cents, n_amort)
        else:
            base_cents, extra_cents = 0, 0
        balance = P
        amort_seen = 0
        for i in range(1, n + 1):
            due = next_period_date(terms.start_date,
                                   terms.periodicity, i)
            beginning = balance
            interest = terms.interest_of_line(beginning)
            if i <= g:
                principal_part = money(0)
            else:
                amort_seen += 1
                cents = base_cents + (1 if amort_seen <= extra_cents else 0)
                principal_part = min(D(cents) / Decimal(100), beginning)
            payment = quantize_money(interest + principal_part, strategy)
            ending = beginning - principal_part
            lines.append(ScheduleLine(
                number=i, due_date=due, beginning_balance=quantize_money(beginning, strategy),
                interest=interest, principal=principal_part,
                total_payment=payment, ending_balance=quantize_money(ending, strategy),
            ))
            balance = ending
        return AmortizationSchedule(terms=terms, lines=lines)

    if method in (AmortizationMethod.BULLET,
                  AmortizationMethod.FLAT_INTEREST_AT_MATURITY):
        # Intereses periódicos; capital íntegro al vencimiento.
        balance = P
        for i in range(1, n + 1):
            due = next_period_date(terms.start_date,
                                   terms.periodicity, i)
            beginning = balance
            interest = terms.interest_of_line(beginning)
            if i == n:
                principal_part = beginning
            else:
                principal_part = money(0)
            payment = quantize_money(interest + principal_part, strategy)
            ending = beginning - principal_part
            lines.append(ScheduleLine(
                number=i, due_date=due, beginning_balance=quantize_money(beginning, strategy),
                interest=interest, principal=principal_part,
                total_payment=payment, ending_balance=quantize_money(ending, strategy),
            ))
            balance = ending
        return AmortizationSchedule(terms=terms, lines=lines)

    raise ValueError(f"método desconocido: {method}")


def build_custom_schedule(terms: LoanTerms, payments: List[Decimal]) -> AmortizationSchedule:
    """Plan personalizado: lista explícita de importes de cuota.

    El último importe debe cubrir el saldo remanente; se ajusta la última
    línea para cerrar en cero. El interés de cada línea se deriva de la
    InterestType configurada (no de un importe arbitrario).
    """
    if len(payments) != terms.installments:
        raise ValueError("el plan personalizado debe tener exactamente `installments` cuotas")
    balance = terms.principal
    lines: List[ScheduleLine] = []
    last = len(payments) - 1
    for i, raw in enumerate(payments):
        due = next_period_date(terms.start_date, terms.periodicity, i + 1)
        beginning = balance
        interest = terms.interest_of_line(beginning)
        if i == last:
            principal_part = beginning
        else:
            principal_part = min(max(quantize_money(D(raw) - interest,
                                                    terms.round_strategy), money(0)), beginning)
        payment = quantize_money(interest + principal_part, terms.round_strategy)
        ending = beginning - principal_part
        lines.append(ScheduleLine(
            number=i + 1, due_date=due, beginning_balance=quantize_money(beginning, terms.round_strategy),
            interest=interest, principal=principal_part,
            total_payment=payment, ending_balance=quantize_money(ending, terms.round_strategy),
        ))
        balance = ending
    return AmortizationSchedule(terms=terms, lines=lines)


def terms_to_dict(terms: LoanTerms) -> dict:
    """Serializa condiciones para snapshot en base de datos (JSON-safe)."""
    return {
        "principal": str(terms.principal),
        "annual_rate_pct": str(terms.annual_rate_pct),
        "interest_type": terms.interest_type.value,
        "rate_basis": terms.rate_basis.value,
        "periodicity": terms.periodicity.value,
        "method": terms.method.value,
        "installments": terms.installments,
        "start_date": terms.start_date.isoformat(),
        "grace_periods": terms.grace_periods,
        "grace_days": terms.grace_days,
        "late_fee_daily_rate_pct": str(terms.late_fee_daily_rate_pct),
        "round_strategy": terms.round_strategy.value,
    }


def terms_from_dict(data: dict) -> LoanTerms:
    """Rehidrata un LoanTerms desde su snapshot JSON."""
    return LoanTerms(
        principal=Decimal(data["principal"]),
        annual_rate_pct=Decimal(data["annual_rate_pct"]),
        interest_type=InterestType(data["interest_type"]),
        rate_basis=RateBasis(data["rate_basis"]),
        periodicity=Periodicity(data["periodicity"]),
        method=AmortizationMethod(data["method"]),
        installments=int(data["installments"]),
        start_date=date.fromisoformat(
            data.get("start_date") or data["first_payment_date"]),
        grace_periods=int(data.get("grace_periods", 0)),
        grace_days=int(data.get("grace_days", 0)),
        late_fee_daily_rate_pct=D(data.get("late_fee_daily_rate_pct", "0")),
        round_strategy=RoundStrategy(data.get("round_strategy", "half_up")),
    )