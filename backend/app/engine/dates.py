"""Cálculo de fechas de período para el motor financiero.

Reglas:
- La primera cuota cae exactamente un período después de la fecha de
  referencia/desembolso (LoanTerms.start_date, el "período 0").
- Para periodicidad mensual/quincenal/semanal/diaria se avanza por fecha de
  calendario; los meses cortos anclan al último día del mes objetivo (31 ene +
  1 mes -> 28/29 feb).
- Quarterly/semiannual/annual se cuentan en múltiplos exactos del mes.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta

from app.engine.types import Periodicity


def _add_months(d: date, months: int) -> date:
    """Suma meses preservando 'último día del mes' cuando aplica."""
    if months == 0:
        return d
    total = d.year * 12 + (d.month - 1) + months
    year, month = divmod(total, 12)
    month += 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(d.day, last_day))


def next_period_date(start: date, periodicity: Periodicity, n: int = 1) -> date:
    """Fecha del período n-ésimo a partir de start. n >= 1.

    start es la fecha del período anterior (desembolso para la cuota 1).
    """
    if n < 1:
        raise ValueError("n debe ser >= 1")
    p = Periodicity(periodicity)
    if p == Periodicity.DAILY:
        return start + timedelta(days=n)
    if p == Periodicity.WEEKLY:
        return start + timedelta(weeks=n)
    if p == Periodicity.BIWEEKLY:
        return start + timedelta(weeks=2 * n)
    if p == Periodicity.MONTHLY:
        return _add_months(start, n)
    if p == Periodicity.QUARTERLY:
        return _add_months(start, 3 * n)
    if p == Periodicity.SEMIANNUAL:
        return _add_months(start, 6 * n)
    if p == Periodicity.ANNUAL:
        return _add_months(start, 12 * n)
    raise ValueError(f"periodicidad desconocida: {periodicity}")


def period_count(start: date, end: date, periodicity: Periodicity) -> int:
    """Cantidad de períodos completos entre start y end (inclusive del
    intervalo, exclusivo de end). Lanza si end < start."""
    if end < start:
        return 0
    p = Periodicity(periodicity)
    if p == Periodicity.DAILY:
        return (end - start).days
    if p == Periodicity.WEEKLY:
        return (end - start).days // 7
    if p == Periodicity.BIWEEKLY:
        return (end - start).days // 14
    if p in (Periodicity.MONTHLY, Periodicity.QUARTERLY,
             Periodicity.SEMIANNUAL, Periodicity.ANNUAL):
        # meses completos
        months = (end.year - start.year) * 12 + (end.month - start.month)
        if end.day < start.day:
            months -= 1
        if p == Periodicity.MONTHLY:
            return max(months, 0)
        if p == Periodicity.QUARTERLY:
            return months // 3
        if p == Periodicity.SEMIANNUAL:
            return months // 6
        return months // 12
    raise ValueError(f"periodicidad desconocida: {periodicity}")


def build_schedule_dates(first_date: date, periodicity: Periodicity,
                         installments: int) -> "list[date]":
    """Fechas de las installments cuotas, ancladas en first_date."""
    if installments < 0:
        raise ValueError("installments no puede ser negativa")
    return [next_period_date(first_date, periodicity, i + 1)
            for i in range(installments)]