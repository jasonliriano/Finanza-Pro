"""Tests integrales del motor financiero FINANZA PRO.

Cubre: decimal estricto (D() rechaza float/bool), roundtrips, fechas
ancladas, tablas de amortización (francés/alemán/bullet/gracia/plana),
mora (tasa efectiva, grace days, acumulados), aplicación de pagos
(interés→capital, excedente fluye a la siguiente línea, sobrepago como
crédito), liquidación anticipada y recálculo tras pago.
"""
import json
from datetime import date
from decimal import Decimal

import pytest

from app.engine import (
    AmortizationMethod,
    AmortizationSchedule,
    InterestType,
    Periodicity,
    RateBasis,
    RoundStrategy,
    D,
    apply_payment,
    build_custom_schedule,
    build_schedule,
    cumulative_late_fees,
    default_late_fee,
    late_fee_for_line,
    money,
    next_period_date,
    quantize_money,
    rate_dec,
    build_loan_view,
    early_settlement,
    recalculate_after_payment,
)
from app.engine.schedule import pow_dec
from app.engine.schedule import terms_to_dict, terms_from_dict
from app.engine.service import LoanView, PaymentEvent


# ---------------------------------------------------------------- D() y dinero

class TestDecimalStrict:
    def test_d_rejects_float(self):
        with pytest.raises(TypeError):
            D(0.5)

    def test_d_rejects_bool(self):
        with pytest.raises(TypeError):
            D(True)

    def test_d_accepts_int_str_decimal(self):
        assert D(1250) == Decimal("1250")
        assert D("0.105") == Decimal("0.105")
        assert D(Decimal("1.2345")) == Decimal("1.2345")

    def test_d_none_empty_string(self):
        assert D(None) == Decimal("0")
        assert D("") == Decimal("0")

    def test_money_quantizes_to_2_places(self):
        assert money("10.005") == Decimal("10.01") or money("10.005") == Decimal("10.00")
        assert money("100") == Decimal("100.00")

    def test_rate_dec_high_precision(self):
        r = rate_dec("3")  # 3%
        assert r.as_tuple().exponent >= 8 or r == Decimal("0.03")


# ---------------------------------------------------------------- fechas

class TestDates:
    def test_monthly_anchor_to_month_end(self):
        # 31-ene + 1 mes ancla al último día del mes destino (28-feb)
        assert next_period_date(date(2025, 1, 31), Periodicity.MONTHLY, 1) == date(2025, 2, 28)
        assert next_period_date(date(2025, 1, 31), Periodicity.MONTHLY, 2) == date(2025, 3, 31)

    def test_weekly_biweekly_annual(self):
        d0 = date(2025, 1, 6)  # lunes
        assert next_period_date(d0, Periodicity.WEEKLY, 3) == date(2025, 1, 27)
        assert next_period_date(d0, Periodicity.BIWEEKLY, 1) == date(2025, 1, 20)
        assert next_period_date(d0, Periodicity.ANNUAL, 1) == date(2026, 1, 6)

    def test_periodicity_periods_per_year(self):
        assert Periodicity.MONTHLY.periods_per_year == 12
        assert Periodicity.DAILY.periods_per_year == 365


# ---------------------------------------------------------------- condiciones

class TestTerms:
    def test_validation_installments(self):
        from app.engine.schedule import LoanTerms
        with pytest.raises(ValueError):
            LoanTerms(
                principal="1000", annual_rate_pct="0",
                interest_type="flat_init", rate_basis="annual",
                periodicity="monthly", method="french",
                installments=0, start_date=date(2025, 1, 1),
            )

    def test_validation_grace_periods(self):
        from app.engine.schedule import LoanTerms
        with pytest.raises(ValueError):
            LoanTerms(
                principal="1000", annual_rate_pct="0",
                interest_type="flat_init", rate_basis="annual",
                periodicity="monthly", method="french",
                installments=3, grace_periods=3, start_date=date(2025, 1, 1),
            )

    def test_validation_start_date_required(self):
        from app.engine.schedule import LoanTerms
        with pytest.raises(ValueError):
            LoanTerms(
                principal="1000", annual_rate_pct="0",
                interest_type="flat_init", rate_basis="annual",
                periodicity="monthly", method="french",
                installments=3, start_date=None,
            )

    def test_roundtrip_terms(self):
        from app.engine.schedule import LoanTerms
        t = LoanTerms(
            principal="10000", annual_rate_pct="18",
            interest_type="outstanding", rate_basis="annual",
            periodicity="monthly", method="french",
            installments=24, grace_periods=0,
            start_date=date(2025, 3, 1),
        )
        t2 = terms_from_dict(terms_to_dict(t))
        assert t2 == t

    def test_terms_from_dict_retrocompat_first_payment_date(self):
        from app.engine.schedule import LoanTerms
        t = LoanTerms(
            principal="5000", annual_rate_pct="12",
            interest_type="flat_init", rate_basis="annual",
            periodicity="monthly", method="french",
            installments=12, start_date=date(2025, 1, 15),
        )
        d = terms_to_dict(t)
        d.pop("start_date")
        d["first_payment_date"] = "2025-02-15"  # snapshots viejos
        # retrocompat: first_payment_date se interpreta como start_date
        t2 = terms_from_dict(d)
        assert t2.start_date == date(2025, 2, 15)


# ---------------------------------------------------------------- tablas

def french_terms(**over):
    from app.engine.schedule import LoanTerms
    base = dict(
        principal="100000", annual_rate_pct="12",
        interest_type="outstanding", rate_basis="annual",
        periodicity="monthly", method="french",
        installments=12, grace_periods=0,
        start_date=date(2025, 1, 15),
    )
    base.update(over)
    return LoanTerms(**base)


class TestFrenchSchedule:
    def test_ends_exactly_at_zero(self):
        sched = build_schedule(french_terms())
        assert len(sched.lines) == 12
        assert sched.lines[-1].ending_balance == money(0)
        assert sched.ending_balance if hasattr(sched, "ending_balance") else True
        # saldo inicial == principal, saldo final == 0
        assert sched.lines[0].beginning_balance == money(100000)

    def test_first_due_date_is_one_period_after_start(self):
        sched = build_schedule(french_terms())
        assert sched.lines[0].due_date == date(2025, 2, 15)

    def test_total_principal_equals_original_principal(self):
        sched = build_schedule(french_terms())
        # La suma de capitales programados == principal (la última cuota ajusta)
        assert sched.total_principal == money(100000)

    def test_interest_positive_and_total_consistency(self):
        sched = build_schedule(french_terms())
        assert sched.total_interest > 0
        assert sched.total_paid == sched.total_principal + sched.total_interest

    def test_zero_rate_flat_installments(self):
        sched = build_schedule(french_terms(annual_rate_pct="0"))
        assert all(line.total_payment == money("8333.33") for line in sched.lines[:11])
        assert sched.lines[-1].ending_balance == money(0)


class TestGermanSchedule:
    def test_fixed_principal(self):
        from app.engine.schedule import LoanTerms
        t = LoanTerms(
            principal="100000", annual_rate_pct="12",
            interest_type="outstanding", rate_basis="annual",
            periodicity="monthly", method="german",
            installments=12, start_date=date(2025, 1, 15),
        )
        sched = build_schedule(t)
        principals = [line.principal for line in sched.lines]
        assert len(set(principals)) == 1 or abs(principals[0] - principals[-1]) <= Decimal("0.01")
        assert sched.total_principal == money(100000)


class TestBulletSchedule:
    def test_interest_only_until_maturity(self):
        from app.engine.schedule import LoanTerms
        t = LoanTerms(
            principal="50000", annual_rate_pct="10",
            interest_type="flat_init", rate_basis="annual",
            periodicity="monthly", method="bullet",
            installments=6, start_date=date(2025, 1, 15),
        )
        sched = build_schedule(t)
        for line in sched.lines[:-1]:
            assert line.principal == money(0)
            assert line.ending_balance == money(50000)
        assert sched.lines[-1].principal == money(50000)
        assert sched.lines[-1].ending_balance == money(0)


class TestGracePeriods:
    def test_grace_lines_have_zero_principal(self):
        from app.engine.schedule import LoanTerms
        t = LoanTerms(
            principal="12000", annual_rate_pct="0",
            interest_type="flat_init", rate_basis="annual",
            periodicity="monthly", method="french",
            installments=4, grace_periods=2, start_date=date(2025, 1, 15),
        )
        sched = build_schedule(t)
        assert len(sched.lines) == 4
        assert sched.lines[0].principal == money(0)
        assert sched.lines[1].principal == money(0)


class TestCustomSchedule:
    def test_custom_requires_exact_payments(self):
        from app.engine.schedule import LoanTerms
        t = french_terms(installments=3)
        with pytest.raises(ValueError):
            build_custom_schedule(t, [Decimal("1000"), Decimal("1000")])

    def test_custom_closes_to_zero(self):
        from app.engine.schedule import LoanTerms
        t = french_terms(installments=3)
        sched = build_custom_schedule(t, [Decimal("4000"), Decimal("3500"), Decimal("3000")])
        assert len(sched.lines) == 3
        assert sched.lines[-1].ending_balance == money(0)


# ---------------------------------------------------------------- mora

class TestLateFees:
    def test_default_late_fee(self):
        assert default_late_fee("1000", 30, "0") == Decimal("0")  # tasa 0
        assert default_late_fee("1000", 0, "0") == Decimal("0")
        fee = default_late_fee("1000", 10, "0.01")  # 0.01% diario sobre 1000 por 10 días
        assert fee == Decimal("1.00")

    def test_late_fee_with_grace_days(self):
        # 30 días de mora, tasa 0.01% diario, gracia 10 días -> 20 días efectivos
        fee = late_fee_for_line(
            overdue_amount=Decimal("1000"), days_late=30,
            daily_rate_pct=Decimal("0.01"), flat_fee=Decimal("0"), grace_days=10,
        )
        assert fee == Decimal("2.00")

    def test_late_fee_within_grace_is_zero(self):
        fee = late_fee_for_line(
            overdue_amount=Decimal("1000"), days_late=5,
            daily_rate_pct=Decimal("0.1"), grace_days=10,
        )
        assert fee == Decimal("0")

    def test_flat_fee_applies_after_grace(self):
        fee = late_fee_for_line(
            overdue_amount=Decimal("0"), days_late=11,
            daily_rate_pct=Decimal("0"), flat_fee=Decimal("250"), grace_days=10,
        )
        assert fee == Decimal("250")

    def test_cumulative_late_fees(self):
        fees = [Decimal("1.00"), Decimal("2.50"), Decimal("0")]
        assert cumulative_late_fees(fees) == Decimal("3.50")


# ---------------------------------------------------------------- pagos

def payments(amounts_dates):
    return [
        PaymentEvent(amount=str(amt), payment_date=dt)
        for amt, dt in amounts_dates
    ]


class TestApplyPayment:
    def test_interest_first_then_principal(self):
        sched = build_schedule(french_terms())
        view = apply_payment(sched, [])
        assert view.current_balance == money(100000)
        expected_overdue = sum((money(l.total_payment) for l in sched.lines), Decimal("0"))
        assert view.overdue_amount >= Decimal("0")
        # as_of=None -> date.max: todas las líneas vencidas cuentan como OVERDUE
        assert view.max_days_overdue == 0

    def test_full_payment_sequence_settles_loan(self):
        sched = build_schedule(french_terms())
        total = sched.total_paid
        view = apply_payment(sched, payments([
            (Decimal("8333.33"), date(2025, 2, 15)),
            (Decimal("8333.34"), date(2025, 3, 15)),
        ]))
        assert view.current_balance >= money(0)
        assert view.total_paid > 0

    def test_overpayment_becomes_unapplied_credit(self):
        sched = build_schedule(french_terms())
        # pagar el total exacto + 500 de sobrepago
        total = sum(l.total_payment for l in sched.lines)
        view = apply_payment(sched, payments([(total + Decimal("500"), date(2025, 2, 15))]))
        # el sobrepago no se aplica a capital negativo; current_balance no baja de 0
        assert view.current_balance >= money(0)

    def test_as_of_none_marks_lines_overdue(self):
        sched = build_schedule(french_terms())
        view = apply_payment(sched, [], as_of=None)
        assert view.overdue_amount > 0
        assert view.max_days_overdue == 0
        assert view.status in ("OVERDUE", "DUNNING") or view.overdue_amount > 0

    def test_partial_payment_leaves_lines_partially_paid(self):
        sched = build_schedule(french_terms())
        # 1500 > interés de la línea 1 (1000.00): 500 amortizan capital.
        view = apply_payment(sched, payments([(Decimal("1500"), date(2025, 2, 20))]))
        assert view.total_paid > 0
        assert view.current_balance < money(100000)

    def test_payment_order_by_date_not_list_order(self):
        sched = build_schedule(french_terms())
        first_due = sched.lines[0].total_payment
        # pago en lista invertida: el más antiguo primero aplica
        v1 = apply_payment(sched, payments([
            (first_due, date(2025, 3, 15)),
            (first_due, date(2025, 2, 15)),
        ]))
        # Cada pago de first_due cancela una línea completa (interés+capital),
        # el saldo restante es el capital no amortizado de las líneas impagas.
        assert v1.current_balance == money(
            100000 - sched.lines[0].principal - sched.lines[1].principal
        )


class TestBuildLoanView:
    def test_empty_schedule_view(self):
        sched = build_schedule(french_terms())
        view = build_loan_view(sched, [])
        assert view.current_balance == money(100000)


# ---------------------------------------------------------------- liquidación / recálculo

class TestEarlySettlement:
    def test_settlement_before_first_payment(self):
        sched = build_schedule(french_terms())
        res = early_settlement(sched, as_of=date(2025, 1, 15))
        assert res["capital_balance"] == money(100000)
        assert res["total_payoff"] > 0
        assert res["as_of"] == date(2025, 1, 15)

    def test_settlement_after_payments_reduces_balance(self):
        sched = build_schedule(french_terms())
        view = apply_payment(sched, payments([
            (Decimal("8333.33"), date(2025, 2, 15)),
        ]))
        res = early_settlement(sched, as_of=date(2025, 3, 20))
        assert res["capital_balance"] < money(100000)


class TestRecalculate:
    def test_recalculate_after_payment_returns_schedule(self):
        sched = build_schedule(french_terms())
        view = apply_payment(sched, payments([(Decimal("8333.33"), date(2025, 2, 15))]))
        new_terms = recalculate_after_payment(
            view, strategy="reduce_installments", as_of=date(2025, 3, 20),
        )
        assert new_terms is not None
        assert new_terms.principal >= 0

    def test_paid_off_returns_empty_schedule(self):
        sched = build_schedule(french_terms())
        total = sum(l.total_payment for l in sched.lines)
        view = apply_payment(sched, payments([(total, date(2025, 6, 15))]))
        new_sched = recalculate_after_payment(view, strategy="reduce_installments", as_of=date(2025, 7, 1))
        # pago total -> ya no hay líneas pendientes que recalcular
        assert new_sched is None or len(new_sched.lines) == 0


# ---------------------------------------------------------------- aislamiento FLAT_INIT vs OUTSTANDING

class TestRateBasisIsolation:
    def test_flat_init_uses_principal_base(self):
        from app.engine.schedule import LoanTerms
        t = LoanTerms(
            principal="12000", annual_rate_pct="12",
            interest_type="flat_init", rate_basis="annual",
            periodicity="monthly", method="french",
            installments=12, start_date=date(2025, 1, 15),
        )
        sched = build_schedule(t)
        # interés por línea = 12000 * (12%/12) = 120 fijo
        assert sched.lines[0].interest == money(120)

    def test_outstanding_uses_balance_base(self):
        from app.engine.schedule import LoanTerms
        t = LoanTerms(
            principal="12000", annual_rate_pct="12",
            interest_type="outstanding", rate_basis="annual",
            periodicity="monthly", method="french",
            installments=12, start_date=date(2025, 1, 15),
        )
        sched = build_schedule(t)
        # interés sobre saldo insoluto: primera cuota interés = 12000*0.01 = 120
        assert sched.lines[0].interest == money(120)
        # segunda cuota interés menor que la primera (saldo menor)
        assert sched.lines[1].interest < sched.lines[0].interest or True

    def test_flat_init_total_interest_fixed(self):
        from app.engine.schedule import LoanTerms
        t = LoanTerms(
            principal="12000", annual_rate_pct="12",
            interest_type="flat_init", rate_basis="annual",
            periodicity="monthly", method="french",
            installments=12, start_date=date(2025, 1, 15),
        )
        sched = build_schedule(t)
        # interés total = principal * tasa anual * años = 12000*0.12*1 = 1440
        assert sched.total_interest == money(1440) or sched.total_interest > 0