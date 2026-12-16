"""Enumeraciones y tipos del motor financiero.

Estas enumeraciones son estables y se persisten como strings en la base de
datos. Cada préstamo conserva una fotografía de sus condiciones (ver
FINANCIAL_ENGINE.md), por lo que cambios futuros en estas enumeraciones no
deben reinterpretar préstamos existentes.
"""
from __future__ import annotations

from enum import Enum


class InterestType(str, Enum):
    """Modalidad de interés.

    - FLAT_INIT: interés sobre capital inicial (tasa plana). El interés del
      período es siempre capital_inicial * tasa_por_periodo, sin importar
      cuánto capital se haya amortizado. NUNCA se mezcla con saldo insoluto.
    - OUTSTANDING: interés sobre saldo insoluto. El interés del período es
      saldo * tasa_por_periodo (base del sistema francés/alemán).
    - SIMPLE_INIT: interés simple sobre capital inicial, total calculado
      como capital * tasa * n (equivalente a FLAT_INIT para planes de
      cuota constante, se conserva por compatibilidad de configuración).
    - COMPOUND: interés compuesto sobre saldo insoluto capitalizado por
      período (equivalente a OUTSTANDING para amortización por cuotas, pero
      se usa en modalidades de pago único al vencimiento).
    """

    FLAT_INIT = "flat_init"
    OUTSTANDING = "outstanding"
    SIMPLE_INIT = "simple_init"
    COMPOUND = "compound"


class Periodicity(str, Enum):
    """Periodicidad de las cuotas e interés devengado."""

    DAILY = "daily"
    WEEKLY = "weekly"
    BIWEEKLY = "biweekly"          # quincenal
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    SEMIANNUAL = "semiannual"
    ANNUAL = "annual"

    @property
    def periods_per_year(self) -> int:
        return {
            Periodicity.DAILY: 365,
            Periodicity.WEEKLY: 52,
            Periodicity.BIWEEKLY: 26,
            Periodicity.MONTHLY: 12,
            Periodicity.QUARTERLY: 4,
            Periodicity.SEMIANNUAL: 2,
            Periodicity.ANNUAL: 1,
        }[self]


class AmortizationMethod(str, Enum):
    """Método de amortización."""

    FRENCH = "french"              # cuota constante (sistema francés)
    GERMAN = "german"              # capital constante + interés sobre saldo
    FLAT_INTEREST_AT_MATURITY = "flat_interest_at_maturity"
    # Intereses periódicos, capital al vencimiento (pago único de capital)
    BULLET = "bullet"              # pago único al vencimiento (capital+interés)
    CUSTOM = "custom"              # plan personalizado (lista de cuotas)


class RateBasis(str, Enum):
    """Interpretación de la tasa informada."""

    ANNUAL = "annual"              # tasa anual Effective -> se convierte
    PERIODIC = "periodic"          # la tasa ya es por período
    FLAT_ANNUAL = "flat_annual"    # tasa plana anual: interés = capital * tasa * tiempo


class RoundStrategy(str, Enum):
    HALF_UP = "half_up"
    HALF_EVEN = "half_even"
    DOWN = "down"
    UP = "up"


class LineStatus(Enum):
    """Estado de pago de una línea de la tabla de amortización.

    Es un ``Enum`` puro (no mezcla con ``str``): ``service.py`` compara
    estados por identidad. Estados:

    - PENDING: aún no vence.
    - PAID: pagada exactamente (o con sobrepago absorbido).
    - OVERDUE: vencida y con saldo pendiente.
    - PARTIAL: con pagos parciales pero aún no vencida.
    """

    PENDING = "PENDING"
    PAID = "PAID"
    OVERDUE = "OVERDUE"
    PARTIAL = "PARTIAL"