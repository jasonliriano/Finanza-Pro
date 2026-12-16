"""Finanza Pro - Motor financiero.

Paquete independiente y reutilizable. No depende de FastAPI ni de SQLAlchemy:
trabaja exclusivamente con Decimal y fechas de Python, lo que permite probarlo
de forma aislada y reutilizarlo desde cualquier capa (API, calculadora, CLI).
"""
from app.engine.types import (
    InterestType,
    Periodicity,
    AmortizationMethod,
    RateBasis,
    RoundStrategy,
)
from app.engine.decimal_utils import D, money, rate_dec, quantize_money, allocate_payment
from app.engine.dates import next_period_date, period_count, build_schedule_dates
from app.engine.schedule import (
    LoanTerms,
    ScheduleLine,
    AmortizationSchedule,
    build_schedule,
    build_custom_schedule,
    terms_to_dict,
    terms_from_dict,
)
from app.engine.mora import late_fee_for_line, default_late_fee, cumulative_late_fees
from app.engine.service import (
    PaymentEvent,
    LineStatus,
    LoanView,
    apply_payment,
    early_settlement,
    recalculate_after_payment,
    build_loan_view,
)

__all__ = [
    "InterestType",
    "Periodicity",
    "AmortizationMethod",
    "RateBasis",
    "RoundStrategy",
    "D",
    "money",
    "rate_dec",
    "quantize_money",
    "allocate_payment",
    "next_period_date",
    "period_count",
    "build_schedule_dates",
    "LoanTerms",
    "ScheduleLine",
    "AmortizationSchedule",
    "build_schedule",
    "build_custom_schedule",
    "terms_to_dict",
    "terms_from_dict",
    "late_fee_for_line",
    "default_late_fee",
    "cumulative_late_fees",
    "PaymentEvent",
    "LineStatus",
    "LoanView",
    "apply_payment",
    "early_settlement",
    "recalculate_after_payment",
    "build_loan_view",
]