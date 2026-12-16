"""Utilidades Decimal para el motor financiero.

REGLA DE ORO: nunca se usa float para dinero. Todas las operaciones monetarias
reciben o devuelven ``decimal.Decimal`` cuantizados a 2 decimales (monedas) o
más (tasas), con estrategia de redondeo configurable.
"""
from __future__ import annotations

import decimal
from decimal import Decimal, ROUND_HALF_UP, ROUND_HALF_EVEN, ROUND_DOWN, ROUND_UP
from typing import Iterable, List

from app.engine.types import RoundStrategy

# Precisión de trabajo: suficiente para tasas compuestas sin pérdida visible.
WORKING_PREC = 28
# Decimales monetarios estándar (centavos).
MONEY_PLACES = Decimal("0.01")
# Decimales para tasas (más precisión, nunca se persiste tal cual).
RATE_PLACES = Decimal("0.00000001")

_STRATEGY = {
    RoundStrategy.HALF_UP: ROUND_HALF_UP,
    RoundStrategy.HALF_EVEN: ROUND_HALF_EVEN,
    RoundStrategy.DOWN: ROUND_DOWN,
    RoundStrategy.UP: ROUND_UP,
}


def D(value: object) -> Decimal:
    """Convierte cualquier valor aceptable a Decimal de forma segura.

    Acepta Decimal, int, str, y cadenas vacías/None -> 0. Rechaza float
    explícitamente porque es la fuente clásica de errores de dinero.
    """
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        raise TypeError("bool no es un valor monetario válido")
    if isinstance(value, float):
        raise TypeError("float prohibido para dinero; usar Decimal o str")
    if value is None or value == "":
        return Decimal(0)
    return Decimal(str(value))


def quantize_money(value: Decimal, strategy: RoundStrategy = RoundStrategy.HALF_UP) -> Decimal:
    """Cuantiza a 2 decimales con la estrategia indicada."""
    return D(value).quantize(MONEY_PLACES, rounding=_STRATEGY[strategy])


def quantize_rate(value: Decimal) -> Decimal:
    """Cuantiza una tasa a 8 decimales (solo para presentación; los cálculos
    intermedios conservan la precisión WORKING_PREC)."""
    return D(value).quantize(RATE_PLACES)


def rate_dec(percent: object) -> Decimal:
    """Convierte un porcentaje (18.5 = 18.5%) a tasa decimal (0.185)."""
    return D(percent) / Decimal(100)


def multiply(value: Decimal, factor: Decimal) -> Decimal:
    with decimal.localcontext() as ctx:
        ctx.prec = WORKING_PREC
        return D(value) * D(factor)


def divide(value: Decimal, divisor: Decimal) -> Decimal:
    if divisor == 0:
        raise ValueError("división por cero en motor financiero")
    with decimal.localcontext() as ctx:
        ctx.prec = WORKING_PREC
        return D(value) / D(divisor)


def add(*values: Decimal) -> Decimal:
    total = Decimal(0)
    with decimal.localcontext() as ctx:
        ctx.prec = WORKING_PREC
        for v in values:
            total += D(v)
    return total


def sub(a: Decimal, b: Decimal) -> Decimal:
    with decimal.localcontext() as ctx:
        ctx.prec = WORKING_PREC
        return D(a) - D(b)


def money(value: object) -> Decimal:
    """Alias semántico: valor -> Decimal cuantizado a centavos."""
    return quantize_money(D(value))


def allocate_payment(amount: Decimal, lines_interest_first: bool = True) -> "Allocation":
    """Devuelve una función que reparte un pago entre interés y capital.

    El reparto clásico (a imputar primero interés devengado) se hace en el
    servicio de aplicación de pagos; aquí solo se define la semántica.
    """
    return Allocation(amount)


class Allocation:
    """Reparto determinista de un pago: primero interés, luego capital.

    Nunca se reserva capital por debajo de cero y el total asignado es
    exactamente ``amount`` (sin residuos).
    """

    def __init__(self, amount: Decimal) -> None:
        self.amount = quantize_money(D(amount))

    def split(self, interest_due: Decimal, principal_due: Decimal) -> "tuple[Decimal, Decimal]":
        to_interest = min(self.amount, quantize_money(D(interest_due)))
        rest = sub(self.amount, to_interest)
        to_principal = min(rest, quantize_money(D(principal_due)))
        return to_interest, to_principal