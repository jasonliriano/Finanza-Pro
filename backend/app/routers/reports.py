"""Reportes gerenciales (Fase 13): solo lectura sobre estado derivado.

Cinco endpoints GET bajo el permiso ``report_read`` (company_admin,
manager, credit_officer, accountant, auditor; cashier y collector NO):

- GET /api/reports/portfolio       — cartera viva por préstamo + totales.
- GET /api/reports/aging           — antigüedad de mora (días reales).
- GET /api/reports/monthly-flow    — desembolsos vs cobros por mes.
- GET /api/reports/income-statement— estado de resultados del libro.
- GET /api/reports/cash-position   — tesorería (libro + cartera viva).

Las lecturas NO generan auditoría (patrón Fase 17: evita recursión y
ruido sin valor de seguridad). El alcance por empresa usa
``user.company_id`` directamente, igual que el resto de routers
(aislamiento multiempresa estricto).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import deps, models, schemas
from app.db import get_db
from app.rbac import Permission
from app.services import reports as svc

router = APIRouter(prefix="/api", tags=["reports"])


def _strmoney(row: dict) -> dict:
    """Convierte los Decimales del servicio a str.

    El contrato JSON hace viajar el dinero como string (patrón del proyecto);
    Pydantic v2 NO coerciona Decimal→str, así que la conversión es explícita
    (mismo fix que el router de contabilidad, Fase 11).
    """
    return {k: (str(v) if isinstance(v, Decimal) else v)
            for k, v in row.items()}


@router.get("/reports/portfolio", response_model=schemas.PortfolioReportOut)
def get_portfolio(
    db: Session = Depends(get_db),
    user: models.User = Depends(deps.require_permission(Permission.report_read)),
):
    """Cartera viva: una fila por préstamo activo + totales agregados.

    El estado (saldo, mora, pagado) se deriva del motor financiero en
    tiempo de lectura; nada se persiste.
    """
    data = svc.portfolio_report(db, user.company_id)
    return schemas.PortfolioReportOut(
        rows=[schemas.PortfolioLoanRowOut(**_strmoney(r))
              for r in data["rows"]],
        totals=schemas.PortfolioTotalsOut(**_strmoney(data["totals"])),
    )


@router.get("/reports/aging", response_model=schemas.AgingReportOut)
def get_aging(
    db: Session = Depends(get_db),
    user: models.User = Depends(deps.require_permission(Permission.report_read)),
    as_of: date | None = Query(default=None,
                                description="Fecha de referencia (default: hoy)"),
):
    """Antigüedad de mora con días reales por bucket 1-30/31-60/61-90/90+."""
    data = svc.aging_report(db, user.company_id, as_of=as_of)
    return schemas.AgingReportOut(
        as_of=data["as_of"],
        buckets=[schemas.AgingBucketOut(**_strmoney(b)) for b in data["buckets"]],
        total_overdue=str(data["total_overdue"]),
        loans_overdue=data["loans_overdue"],
        rows=[schemas.AgingLoanRowOut(**_strmoney(r)) for r in data["rows"]],
    )


@router.get("/reports/monthly-flow", response_model=schemas.MonthlyFlowOut)
def get_monthly_flow(
    db: Session = Depends(get_db),
    user: models.User = Depends(deps.require_permission(Permission.report_read)),
):
    """Flujo mensual: desembolsos (mes de approved_at) vs cobros
    (mes de payment_date), clave 'YYYY-MM' en orden cronológico."""
    data = svc.monthly_flow_report(db, user.company_id)
    return schemas.MonthlyFlowOut(
        rows=[schemas.MonthlyFlowRowOut(**_strmoney(r)) for r in data["rows"]],
        total_disbursed=str(data["total_disbursed"]),
        total_collected=str(data["total_collected"]),
    )


@router.get("/reports/income-statement",
            response_model=schemas.IncomeStatementOut)
def get_income_statement(
    db: Session = Depends(get_db),
    user: models.User = Depends(deps.require_permission(Permission.report_read)),
):
    """Estado de resultados desde el libro contable (Fase 11)."""
    data = svc.income_statement_report(db, user.company_id)
    return schemas.IncomeStatementOut(
        rows=[schemas.IncomeStatementRowOut(**_strmoney(r))
              for r in data["rows"]],
        total_income=str(data["total_income"]),
        total_expense=str(data["total_expense"]),
        net_income=str(data["net_income"]),
    )


@router.get("/reports/cash-position", response_model=schemas.CashPositionOut)
def get_cash_position(
    db: Session = Depends(get_db),
    user: models.User = Depends(deps.require_permission(Permission.report_read)),
    as_of: date | None = Query(default=None,
                                description="Fecha de referencia (default: hoy)"),
):
    """Posición de tesorería: saldos del libro cruzados con la cartera viva."""
    data = svc.cash_position_report(db, user.company_id, as_of=as_of)
    return schemas.CashPositionOut(**_strmoney(data))