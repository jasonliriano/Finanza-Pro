"""Cálculo de mora (intereses moratorios y cargos fijos).

La mora NUNCA se mezcla con el interés ordinario: se calcula por línea
vencida y se acumula aparte. Reglas:
- Cargo fijo por línea vencida (configurable por empresa/producto).
- Morosidad proporcional: saldo vencido * tasa_diaria * días.
- Período de gracia en días antes de aplicar cargos.
"""
from __future__ import annotations

from decimal import Decimal

from app.engine.decimal_utils import D, quantize_money
from app.engine.types import RoundStrategy


def default_late_fee(overdue_amount: object, days_late: int,
                     daily_rate_pct: object = 0) -> Decimal:
    """Cargo moroso proporcional por defecto (sin gracia ni fijo)."""
    amount = D(overdue_amount)
    if amount <= 0 or days_late <= 0 or D(daily_rate_pct) <= 0:
        return Decimal("0.00")
    daily = D(daily_rate_pct) / Decimal(100)
    return quantize_money(amount * daily * Decimal(days_late),
                          RoundStrategy.HALF_UP)


def late_fee_for_line(
    overdue_amount: object,
    days_late: int,
    daily_rate_pct: object = 0,
    flat_fee: object = 0,
    grace_days: int = 0,
) -> Decimal:
    """Cargo moroso de una línea vencida.

    Combina cargo fijo (una vez por línea, tras la gracia) y proporcional
    sobre los días efectivamente morosos (excluye días de gracia).
    """
    amount = D(overdue_amount)
    effective_days = max(0, int(days_late) - max(0, int(grace_days)))
    fee = Decimal("0.00")
    if amount > 0 and effective_days > 0:
        fee += default_late_fee(amount, effective_days, daily_rate_pct)
    if int(days_late) > max(0, int(grace_days)) and D(flat_fee) > 0:
        fee += quantize_money(D(flat_fee))
    return fee


def cumulative_late_fees(fees: list) -> Decimal:
    total = Decimal("0.00")
    for f in fees:
        total += D(f)
    return quantize_money(total)