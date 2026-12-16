"""Fase 13: reportes gerenciales — solo lectura sobre estado derivado.

Cobertura:
- portfolio: cartera viva por préstamo activo + totales agregados.
- aging: buckets 1-30/31-60/61-90/90+ con días REALES (as_of explícito,
  determinista).
- monthly-flow: desembolsos (mes de approved_at) vs cobros (mes de
  payment_date), clave 'YYYY-MM' en orden cronológico.
- income-statement: estado de resultados desde el libro (Fase 11).
- cash-position: tesorería = libro cruzado con cartera viva.
- RBAC: report_read → company_admin/manager sí; cashier/collector → 403.
- Aislamiento multiempresa estricto; 401 sin token.

Referencia (plan francés P=100000, 1% mensual, n=12, inicio 2026-01-01):
pmt exacto 8884.88 HALF_UP; interés total 6618.53; tabla total 106618.53.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

from tests.conftest import _unique_email, auth_header
from tests.test_loans import _create_client, _french_terms, _make_loan

REPORTS = ("portfolio", "aging", "monthly-flow", "income-statement",
           "cash-position")


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _make_user(client, h: dict, prefix: str, role: str,
               password: str = "Secreta123!") -> str:
    """Crea un usuario de la empresa del token y devuelve su access token."""
    email = _unique_email(prefix)
    r = client.post("/api/users", headers=h, json={
        "email": email, "password": password,
        "full_name": f"User {role}", "role": role})
    assert r.status_code == 201, r.text
    r = client.post("/api/auth/login",
                    json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _approved_french_loan(client, h: dict, cid: str,
                           start: str = "2026-01-01") -> dict:
    """Préstamo francés aprobado (estado 'active' en BD)."""
    loan = _make_loan(client, h, cid, _french_terms(start=start))
    r = client.post(f"/api/loans/{loan['id']}/approve", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "active"
    return r.json()


def _pay(client, h: dict, loan_id: str, amount: str, when: str) -> None:
    r = client.post(f"/api/loans/{loan_id}/payments", headers=h, json={
        "amount": amount, "payment_date": when, "method": "cash"})
    assert r.status_code == 201, r.text


# ---------------------------------------------------------------------------
# Portfolio
# ---------------------------------------------------------------------------

def test_portfolio_empty_company(client, company_a):
    h = _headers(company_a["access_token"])
    r = client.get("/api/reports/portfolio", headers=h)
    assert r.status_code == 200
    assert r.json() == {"rows": [], "totals": {
        "loans": 0, "principal": "0.00", "total_paid": "0.00",
        "current_balance": "0.00", "overdue_lines": 0,
        "max_days_overdue": 0}}


def test_portfolio_active_loan_totals(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _approved_french_loan(client, h, cid)

    # Sin pagos: las 12 líneas vencen a lo largo de 2026; con as_of=None el
    # motor marca todas las impagas como vencidas (días 0, patrón documentado).
    r = client.get("/api/reports/portfolio", headers=h)
    assert r.status_code == 200
    data = r.json()
    assert data["totals"]["loans"] == 1
    assert data["totals"]["principal"] == "100000.00"
    assert data["totals"]["total_paid"] == "0.00"
    assert data["totals"]["current_balance"] == "100000.00"
    assert data["totals"]["overdue_lines"] == 12
    assert data["totals"]["max_days_overdue"] == 0
    row = data["rows"][0]
    assert row["loan_id"] == loan["id"]
    assert row["client_name"] == "Ana Gómez"
    assert row["product_name"] == "Préstamo test"
    assert row["unpaid_interest"] == "6618.53"
    assert row["unpaid_principal"] == "100000.00"
    assert row["status"] == "OVERDUE"

    # Pago de la cuota 1 → saldo y mora se derivan del motor.
    _pay(client, h, loan["id"], "8884.88", "2026-01-31")
    data = client.get("/api/reports/portfolio", headers=h).json()
    assert data["totals"]["total_paid"] == "8884.88"
    assert data["totals"]["current_balance"] == "92115.12"
    assert data["rows"][0]["unpaid_interest"] == "5618.53"
    assert data["rows"][0]["overdue_lines"] == 11


def test_portfolio_excludes_pending_and_paid_off(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    _make_loan(client, h, cid)  # pending: NO cuenta en cartera viva.

    loan2 = _approved_french_loan(client, h, cid)
    # Liquidar el préstamo: pasa a paid_off y sale de la cartera viva.
    _pay(client, h, loan2["id"], "200000", "2026-12-31")

    data = client.get("/api/reports/portfolio", headers=h).json()
    assert data["totals"]["loans"] == 0
    assert data["rows"] == []


# ---------------------------------------------------------------------------
# Aging (antigüedad de mora) — días reales con as_of explícito
# ---------------------------------------------------------------------------

def test_aging_buckets_with_explicit_as_of(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    _approved_french_loan(client, h, cid, start="2026-01-01")

    # Vencimientos: 2026-02-01, 2026-03-01, 2026-04-01, 2026-05-01, ...
    # as_of=2026-06-01 → 4 líneas vencidas: 120/92/61/31 días.
    r = client.get("/api/reports/aging", params={"as_of": "2026-06-01"},
                   headers=h)
    assert r.status_code == 200
    data = r.json()
    assert data["as_of"] == "2026-06-01"
    buckets = {b["bucket"]: b for b in data["buckets"]}
    assert [b["bucket"] for b in data["buckets"]] == [
        "1-30", "31-60", "61-90", "90+"]
    assert buckets["1-30"] == {"bucket": "1-30", "amount": "0.00",
                               "lines": 0, "loans": 0}
    assert buckets["31-60"]["lines"] == 1   # 31 días
    assert buckets["61-90"]["lines"] == 1   # 61 días
    assert buckets["90+"]["lines"] == 2     # 92 y 120 días
    assert data["loans_overdue"] == 1
    assert data["total_overdue"] == "35539.52"  # 4 × 8884.88
    assert data["rows"][0]["max_days_overdue"] == 120
    assert data["rows"][0]["overdue_amount"] == "35539.52"


def test_aging_no_overdue_before_first_due_date(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    _approved_french_loan(client, h, cid, start="2026-01-01")

    # as_of=2026-01-15: nada ha vencido todavía.
    data = client.get("/api/reports/aging",
                      params={"as_of": "2026-01-15"}, headers=h).json()
    assert data["total_overdue"] == "0.00"
    assert data["loans_overdue"] == 0
    assert data["rows"] == []
    assert all(b["lines"] == 0 for b in data["buckets"])


def test_aging_payment_reduces_buckets(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _approved_french_loan(client, h, cid, start="2026-01-01")
    _pay(client, h, loan["id"], "8884.88", "2026-01-31")

    # La cuota 1 quedó pagada: al 2026-06-01 vencen 3 líneas (92/61/31 días).
    data = client.get("/api/reports/aging",
                      params={"as_of": "2026-06-01"}, headers=h).json()
    assert data["total_overdue"] == "26654.64"  # 3 × 8884.88
    buckets = {b["bucket"]: b for b in data["buckets"]}
    assert buckets["90+"]["lines"] == 1
    assert buckets["61-90"]["lines"] == 1
    assert buckets["31-60"]["lines"] == 1
    assert buckets["1-30"]["lines"] == 0


# ---------------------------------------------------------------------------
# Monthly flow
# ---------------------------------------------------------------------------

def test_monthly_flow_groups_by_month(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _approved_french_loan(client, h, cid)  # approved_at = hoy (UTC)
    _pay(client, h, loan["id"], "8884.88", "2026-01-31")
    _pay(client, h, loan["id"], "8884.88", "2026-02-15")

    data = client.get("/api/reports/monthly-flow", headers=h).json()
    months = [row["month"] for row in data["rows"]]
    assert months == sorted(months)  # orden cronológico
    assert "2026-01" in months and "2026-02" in months

    by_month = {row["month"]: row for row in data["rows"]}
    assert by_month["2026-01"]["collected"] == "8884.88"
    assert by_month["2026-01"]["disbursed"] == "0.00"
    assert by_month["2026-02"]["collected"] == "8884.88"

    # El desembolso cae en el mes actual (approved_at = utcnow).
    now = datetime.now(timezone.utc)
    current_key = f"{now.year:04d}-{now.month:02d}"
    assert current_key in by_month
    assert by_month[current_key]["disbursed"] == "100000.00"

    assert data["total_disbursed"] == "100000.00"
    assert data["total_collected"] == "17769.76"


def test_monthly_flow_empty_company(client, company_a):
    h = _headers(company_a["access_token"])
    data = client.get("/api/reports/monthly-flow", headers=h).json()
    assert data == {"rows": [], "total_disbursed": "0.00",
                    "total_collected": "0.00"}


# ---------------------------------------------------------------------------
# Income statement (desde el libro contable)
# ---------------------------------------------------------------------------

def test_income_statement_from_ledger(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _approved_french_loan(client, h, cid)

    # Sin cobros: el libro solo tiene el asiento de desembolso (activo/pasivo
    # de balance, sin cuentas de resultado).
    data = client.get("/api/reports/income-statement", headers=h).json()
    assert data["total_income"] == "0.00"
    assert data["total_expense"] == "0.00"
    assert data["net_income"] == "0.00"

    # Cobro de la cuota 1 → ingreso por intereses 1000.00 (cuenta 4100).
    _pay(client, h, loan["id"], "8884.88", "2026-01-31")
    data = client.get("/api/reports/income-statement", headers=h).json()
    assert data["total_income"] == "1000.00"
    assert data["total_expense"] == "0.00"
    assert data["net_income"] == "1000.00"
    assert any(r["code"] == "4100" and r["type"] == "income"
               for r in data["rows"])


# ---------------------------------------------------------------------------
# Cash position
# ---------------------------------------------------------------------------

def test_cash_position_cross_checks_ledger_and_engine(client, company_a):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    loan = _approved_french_loan(client, h, cid)
    _pay(client, h, loan["id"], "8884.88", "2026-01-31")

    data = client.get("/api/reports/cash-position",
                      params={"as_of": "2026-06-01"}, headers=h).json()
    # Libro: caja = −100000 (desembolso) + 8884.88 (cobro) = −91115.12.
    assert data["cash"] == "-91115.12"
    # CxC = 100000 − 7884.88 (principal de la cuota 1) = 92115.12.
    assert data["receivables"] == "92115.12"
    assert data["overpayments_liability"] == "0.00"
    assert data["late_fees_receivable"] == "0.00"
    # Cartera viva derivada del motor (independiente del as_of).
    assert data["outstanding_balance"] == "92115.12"
    # Mora al 2026-06-01: la cuota 1 está pagada → 3 líneas vencidas × 8884.88.
    assert data["overdue_amount"] == "26654.64"
    # Posición neta = caja + CxC − sobrepagos = 1000.00 (= ingreso neto).
    assert data["net_position"] == "1000.00"


def test_cash_position_empty_company(client, company_a):
    h = _headers(company_a["access_token"])
    data = client.get("/api/reports/cash-position", headers=h).json()
    assert data == {"cash": "0.00", "receivables": "0.00",
                    "late_fees_receivable": "0.00",
                    "overpayments_liability": "0.00",
                    "outstanding_balance": "0.00", "overdue_amount": "0.00",
                    "net_position": "0.00"}


# ---------------------------------------------------------------------------
# RBAC y aislamiento
# ---------------------------------------------------------------------------

def test_reports_rbac_cashier_and_collector_forbidden(client, company_a,
                                                        request):
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    _approved_french_loan(client, h, cid)

    for role in ("cashier", "collector"):
        tok = _make_user(client, h, f"rep-{role}-13", role)
        hr = _headers(tok)
        for ep in REPORTS:
            r = client.get(f"/api/reports/{ep}", headers=hr)
            assert r.status_code == 403, (role, ep, r.status_code)

    # manager SÍ tiene report_read.
    tok = _make_user(client, h, "rep-manager-13", "manager")
    assert client.get("/api/reports/portfolio",
                      headers=_headers(tok)).status_code == 200


def test_reports_isolation_between_companies(client, company_a,
                                              company_b):
    ha = _headers(company_a["access_token"])
    cid = _create_client(client, ha)
    loan = _approved_french_loan(client, ha, cid)
    _pay(client, ha, loan["id"], "8884.88", "2026-01-31")

    hb = _headers(company_b["access_token"])
    assert client.get("/api/reports/portfolio",
                      headers=hb).json()["totals"]["loans"] == 0
    assert client.get("/api/reports/aging",
                      headers=hb).json()["total_overdue"] == "0.00"
    assert client.get("/api/reports/monthly-flow",
                      headers=hb).json()["total_collected"] == "0.00"
    assert client.get("/api/reports/income-statement",
                      headers=hb).json()["total_income"] == "0.00"
    cash_b = client.get("/api/reports/cash-position", headers=hb).json()
    assert cash_b["outstanding_balance"] == "0.00"
    assert cash_b["net_position"] == "0.00"


def test_reports_require_auth(client):
    for ep in REPORTS:
        r = client.get(f"/api/reports/{ep}")
        assert r.status_code == 401, ep


def test_reports_do_not_generate_audit(client, company_a):
    """Lecturas de reportes NO auditadas (patrón Fase 17)."""
    h = _headers(company_a["access_token"])
    cid = _create_client(client, h)
    _approved_french_loan(client, h, cid)

    # Contar logs de lectura: ningún GET de reporte debe añadir acción.
    logs_before = client.get("/api/audit/logs", headers=h)
    assert logs_before.status_code == 200
    n_before = len(logs_before.json()) if isinstance(
        logs_before.json(), list) else logs_before.json().get("total", 0)

    for ep in REPORTS:
        assert client.get(f"/api/reports/{ep}", headers=h).status_code == 200

    logs_after = client.get("/api/audit/logs", headers=h)
    assert logs_after.status_code == 200
    n_after = len(logs_after.json()) if isinstance(
        logs_after.json(), list) else logs_after.json().get("total", 0)
    assert n_after == n_before