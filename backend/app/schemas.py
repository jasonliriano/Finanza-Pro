"""Esquemas Pydantic v2 de auth, usuarios, clientes y préstamos."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

from pydantic import (BaseModel, EmailStr, Field, field_validator,
                      model_validator)


class CompanyCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    rnc: str | None = Field(default=None, max_length=20)
    currency: str = Field(default="DOP", pattern="^[A-Z]{3}$")
    admin_email: EmailStr
    admin_password: str = Field(min_length=8, max_length=128)
    admin_full_name: str = Field(min_length=2, max_length=200)


class CompanyOut(BaseModel):
    id: str
    name: str
    rnc: str | None
    currency: str
    status: str

    model_config = {"from_attributes": True}


class CompanyStatusUpdate(BaseModel):
    """Cambio de estado de empresa reservado al superadmin (Fase 16)."""
    status: str

    @field_validator("status")
    @classmethod
    def _valid_status(cls, v: str) -> str:
        from app.models import CompanyStatus
        try:
            return CompanyStatus(v).value
        except ValueError:
            raise ValueError("status debe ser active, suspended o closed")


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=200)
    role: str

    @field_validator("role")
    @classmethod
    def _valid_role(cls, v: str) -> str:
        from app.models import UserRole
        allowed = {r.value for r in UserRole} - {"superadmin"}
        if v not in allowed:
            raise ValueError("rol no permitido")
        return v


class UserOut(BaseModel):
    id: str
    company_id: str | None
    email: str
    full_name: str
    role: str
    is_active: bool
    totp_enabled: bool

    model_config = {"from_attributes": True}


class SuperUserOut(BaseModel):
    """Usuario en la visión global del superadmin (Fase 16): incluye empresa."""
    id: str
    company_id: str | None
    company_name: str | None
    email: str
    full_name: str
    role: str
    is_active: bool
    totp_enabled: bool


class PlatformMetrics(BaseModel):
    """Métricas globales de plataforma para el superadmin (Fase 16)."""
    companies_total: int
    companies_by_status: dict
    users_total: int
    users_active: int
    loans_total: int
    loans_by_status: dict


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class LoginResponse(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"
    requires_2fa: bool = False
    user: UserOut | None = None


class TwoFactorRequest(BaseModel):
    email: EmailStr
    password: str
    totp_code: str = Field(min_length=6, max_length=6)


class RefreshRequest(BaseModel):
    refresh_token: str


class ImpersonateRequest(BaseModel):
    """Fase 28: el superadmin solicita una sesión de suplantación."""
    company_id: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


class TwoFactorEnableStart(BaseModel):
    password: str


class TwoFactorEnableConfirm(BaseModel):
    password: str
    totp_code: str = Field(min_length=6, max_length=6)


class TwoFactorSetup(BaseModel):
    secret: str
    provisioning_uri: str


# Documentos de identidad son numéricos (cédula RD = 11 dígitos; RNC = 9–11).
# Patrón laxo a propósito: solo dígitos, sin guiones ni puntos.
_DIGITS_RE = r"^\d+$"
# Teléfonos: dígitos, +, espacios, guiones y paréntesis.
_PHONE_RE = r"^[0-9+\s\-()]*$"
# Producto que el servidor deriva cuando el formulario público/portal no lo
# envía (el cliente ya no elige producto; la columna se conserva en DB).
DEFAULT_PRODUCT_NAME = "Préstamo estándar"

# Tipos de garantía que el solicitante puede elegir al aplicar (Fase 25).
# Deben coincidir con el patrón de CollateralCreate y con el UI del portal.
COLLATERAL_TYPES = ("vehiculo", "inmueble", "nomina", "pagare",
                    "aval_personal", "otro")


def resolve_product_name(raw: str | None) -> str:
    """Deriva el producto guardado: el cliente ya no lo elige, así que el
    servidor fija un valor por defecto cuando el body no lo trae."""
    if raw is None:
        return DEFAULT_PRODUCT_NAME
    stripped = raw.strip()
    return stripped or DEFAULT_PRODUCT_NAME


class ClientCreate(BaseModel):
    document_type: str = Field(pattern="^(cedula|rnc)$")
    document_number: str = Field(min_length=1, max_length=40,
                                 pattern=_DIGITS_RE)
    first_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    name: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=30,
                               pattern=_PHONE_RE)

    @field_validator("first_name", "last_name", "name", mode="before")
    @classmethod
    def _empty_to_none(cls, v: object):
        if isinstance(v, str) and not v.strip():
            return None
        return v


class ClientUpdate(BaseModel):
    first_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    name: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=30,
                               pattern=_PHONE_RE)


class ClientOut(BaseModel):
    id: str
    company_id: str
    document_type: str
    document_number: str
    first_name: str | None
    last_name: str | None
    name: str | None
    full_name: str
    phone: str | None
    active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Préstamos
# ---------------------------------------------------------------------------

# Patrón para importes/tasas decimales en string (nunca float).
_DECIMAL_RE = r"^\d+(\.\d{1,6})?$"


class LoanTermsIn(BaseModel):
    """Condiciones financieras de un préstamo nuevo. El dinero y las tasas
    viajan como string decimal; el motor los coerce a Decimal."""

    principal: str = Field(pattern=_DECIMAL_RE)
    annual_rate_pct: str = Field(pattern=_DECIMAL_RE)
    interest_type: str = Field(
        pattern="^(flat_init|outstanding|simple_init|compound)$")
    rate_basis: str = Field(pattern="^(annual|periodic|flat_annual)$")
    periodicity: str = Field(
        pattern="^(daily|weekly|biweekly|monthly|quarterly|semiannual|annual)$")
    method: str = Field(
        pattern="^(french|german|flat_interest_at_maturity|bullet|custom)$")
    installments: int = Field(ge=1, le=1200)
    start_date: date
    grace_periods: int = Field(default=0, ge=0)
    grace_days: int = Field(default=0, ge=0)
    late_fee_daily_rate_pct: str = Field(default="0", pattern=_DECIMAL_RE)
    round_strategy: str = Field(
        default="half_up", pattern="^(half_up|half_even|down|up)$")

    def to_engine_terms(self):
        """Convierte a LoanTerms del motor (validación estricta allí)."""
        from app.engine import LoanTerms
        return LoanTerms(
            principal=Decimal(self.principal),
            annual_rate_pct=Decimal(self.annual_rate_pct),
            interest_type=self.interest_type,
            rate_basis=self.rate_basis,
            periodicity=self.periodicity,
            method=self.method,
            installments=self.installments,
            start_date=self.start_date,
            grace_periods=self.grace_periods,
            grace_days=self.grace_days,
            late_fee_daily_rate_pct=Decimal(self.late_fee_daily_rate_pct),
            round_strategy=self.round_strategy,
        )


class LoanCreate(BaseModel):
    client_id: str = Field(min_length=1, max_length=32)
    product_name: str = Field(min_length=2, max_length=200)
    terms: LoanTermsIn
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("notes", mode="before")
    @classmethod
    def _empty_notes_to_none(cls, v: object):
        if isinstance(v, str) and not v.strip():
            return None
        return v


class LoanUpdate(BaseModel):
    """Actualización permitida de metadatos (las condiciones son snapshot
    inmutable; reestructurar es otra operación)."""

    product_name: str | None = Field(default=None, min_length=2, max_length=200)
    notes: str | None = Field(default=None, max_length=2000)


class LoanOut(BaseModel):
    id: str
    company_id: str
    client_id: str
    product_name: str
    status: str
    terms: dict
    notes: str | None
    created_at: datetime
    approved_at: datetime | None
    approved_by: str | None
    closed_at: datetime | None

    model_config = {"from_attributes": True}


class ScheduleLineOut(BaseModel):
    number: int
    due_date: date
    beginning_balance: str
    interest: str
    principal: str
    total_payment: str
    ending_balance: str
    status: str
    unpaid_interest: str
    unpaid_principal: str
    overdue_amount: str

    @classmethod
    def from_engine_line(cls, line) -> "ScheduleLineOut":
        return cls(
            number=line.number,
            due_date=line.due_date,
            beginning_balance=str(line.beginning_balance),
            interest=str(line.interest),
            principal=str(line.principal),
            total_payment=str(line.total_payment),
            ending_balance=str(line.ending_balance),
            status=line.status.value if hasattr(line.status, "value") else str(line.status),
            unpaid_interest=str(line.unpaid_interest),
            unpaid_principal=str(line.unpaid_principal),
            overdue_amount=str(line.overdue_amount),
        )


class LoanStatusOut(BaseModel):
    """Estado vivo reconstruido por el motor (no se persiste)."""

    loan_id: str
    status: str
    current_balance: str
    total_paid: str
    overdue_amount: str
    max_days_overdue: int
    unapplied_credit: str
    paid_lines: int
    overdue_lines: int
    unpaid_interest: str
    unpaid_principal: str
    lines: List[ScheduleLineOut]


class PaymentCreate(BaseModel):
    amount: str = Field(pattern=_DECIMAL_RE)
    payment_date: date
    method: str = Field(default="cash",
                        pattern="^(cash|transfer|check|card|savings)$")
    is_extraordinary: bool = False
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("notes", mode="before")
    @classmethod
    def _empty_notes_to_none(cls, v: object):
        if isinstance(v, str) and not v.strip():
            return None
        return v


class PaymentOut(BaseModel):
    id: str
    loan_id: str
    company_id: str
    amount: str
    payment_date: date
    method: str
    is_extraordinary: bool
    notes: str | None
    created_at: datetime

    @field_validator("amount", mode="before")
    @classmethod
    def _amount_to_str(cls, v):
        # SQLAlchemy Numeric devuelve Decimal; el contrato JSON es string.
        return str(v)

    model_config = {"from_attributes": True}


class RestructureIn(BaseModel):
    """Estrategia de reestructuración tras un pago grande."""

    strategy: str = Field(pattern="^(reduce_installments|reduce_payment)$")


class SettlementOut(BaseModel):
    capital_balance: str
    interest_pending: str
    late_fees: str
    total_payoff: str
    as_of: date | None


# --- Cobranzas (Fase 7) ---


class DelinquentLoanOut(BaseModel):
    """Préstamo en mora derivado del motor (no se persiste)."""

    loan_id: str
    client_id: str
    client_name: str
    product_name: str
    overdue_amount: str
    max_days_overdue: int
    overdue_lines: int
    current_balance: str
    open_case_id: str | None = None


class CollectionsSummaryOut(BaseModel):
    """Resumen de mora de la cartera (derivado, en tiempo de lectura)."""

    delinquent_loans: int
    total_overdue_amount: str
    max_days_overdue: int
    open_cases: int


class CollectionCaseCreate(BaseModel):
    loan_id: str = Field(min_length=1, max_length=32)
    assigned_to: str | None = Field(default=None, max_length=32)
    priority: str = Field(default="normal",
                          pattern="^(low|normal|high|critical)$")
    notes: str | None = Field(default=None, max_length=2000)
    promise_to_pay_date: date | None = None

    @field_validator("notes", mode="before")
    @classmethod
    def _empty_notes_to_none(cls, v: object):
        if isinstance(v, str) and not v.strip():
            return None
        return v


class CollectionCaseUpdate(BaseModel):
    assigned_to: str | None = Field(default=None, max_length=32)
    priority: str | None = Field(default=None,
                                 pattern="^(low|normal|high|critical)$")
    notes: str | None = Field(default=None, max_length=2000)
    promise_to_pay_date: date | None = None
    status: str | None = Field(default=None,
                               pattern="^(open|resolved|closed)$")


class CollectionCaseOut(BaseModel):
    id: str
    company_id: str
    loan_id: str
    client_id: str
    assigned_to: str | None
    status: str
    priority: str
    notes: str | None
    promise_to_pay_date: date | None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    resolved_by: str | None

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Solicitudes digitales de préstamo (Fase 8)
# ---------------------------------------------------------------------------


class PublicApplicationCreate(BaseModel):
    """Formulario público de solicitud (sin autenticación; se valida vía
    Company.application_token). El dinero y las tasas viajan como string
    decimal; la moneda NO se acepta del cliente: se fija desde Company."""

    document_type: str = Field(pattern="^(cedula|rnc)$")
    document_number: str = Field(min_length=1, max_length=40,
                                 pattern=_DIGITS_RE)
    first_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    name: str | None = Field(default=None, max_length=200)  # jurídica
    phone: str | None = Field(default=None, max_length=30,
                               pattern=_PHONE_RE)
    email: EmailStr | None = None
    # Condiciones financieras solicitadas. El producto ya no lo elige el
    # cliente: opcional, el servidor deriva el valor si viene vacío ausente.
    product_name: str | None = Field(default=None, min_length=2,
                                      max_length=200)
    amount: str = Field(pattern=_DECIMAL_RE)
    interest_type: str = Field(
        pattern="^(flat_init|outstanding|simple_init|compound)$")
    rate_pct: str = Field(pattern=_DECIMAL_RE)
    rate_basis: str = Field(pattern="^(annual|periodic|flat_annual)$")
    periodicity: str = Field(
        pattern="^(daily|weekly|biweekly|monthly|quarterly|semiannual|annual)$")
    installments: int = Field(ge=1, le=1200)
    method: str = Field(
        pattern="^(french|german|flat_interest_at_maturity|bullet|custom)$")
    notes: str | None = Field(default=None, max_length=2000)
    # Fase 25: garantía opcional elegida por el solicitante. Al aprobar la
    # solicitud se materializa como Collateral (active) y se re-vinculan las
    # fotos que el cliente suba después vía portal.
    collateral_type: str | None = Field(
        default=None, pattern=f"^({'|'.join(COLLATERAL_TYPES)})$")
    collateral_description: str | None = Field(default=None, max_length=2000)
    collateral_value: str | None = Field(default=None, pattern=_DECIMAL_RE)
    collateral_reference: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _identity_rules(self) -> "PublicApplicationCreate":
        # Mismas reglas de identidad fiscal que ClientCreate.
        if self.document_type == "cedula" and not (self.first_name
                                                   and self.last_name):
            raise ValueError("cedula requiere first_name y last_name")
        if self.document_type == "rnc" and not self.name:
            raise ValueError("rnc requiere name")
        return self

    @field_validator("notes", mode="before")
    @classmethod
    def _empty_notes_to_none(cls, v: object):
        if isinstance(v, str) and not v.strip():
            return None
        return v


class ApplicationDecisionIn(BaseModel):
    """Notas de la decisión (aprobar/rechazar)."""

    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("notes", mode="before")
    @classmethod
    def _empty_notes_to_none(cls, v: object):
        if isinstance(v, str) and not v.strip():
            return None
        return v


class ApplicationOut(BaseModel):
    id: str
    company_id: str
    status: str
    document_type: str
    document_number: str
    first_name: str | None
    last_name: str | None
    name: str | None
    full_name: str
    phone: str | None
    email: str | None
    product_name: str
    amount: str
    currency: str
    interest_type: str
    rate_pct: str
    rate_basis: str
    periodicity: str
    installments: int
    method: str
    notes: str | None
    created_at: datetime
    decided_at: datetime | None
    decided_by: str | None
    decision_notes: str | None
    loan_id: str | None
    client_id: str | None
    # Fase 25: garantía declarada por el solicitante (opcional).
    collateral_type: str | None
    collateral_description: str | None
    collateral_value: str | None
    collateral_reference: str | None

    @field_validator("amount", "rate_pct", "collateral_value", mode="before")
    @classmethod
    def _numeric_to_str(cls, v):
        # SQLAlchemy Numeric devuelve Decimal; el contrato JSON es string.
        if v is None:
            return None
        return str(v)

    model_config = {"from_attributes": True}


class PublicLinkOut(BaseModel):
    """Enlace público de solicitudes de la empresa (solo company_admin)."""

    token: str
    url: str


# ---------------------------------------------------------------------------
# Garantías (Fase 9)
# ---------------------------------------------------------------------------

_COLLATERAL_STATUS = ("active", "released", "executed")


class CollateralCreate(BaseModel):
    type: str = Field(pattern=f"^({'|'.join(COLLATERAL_TYPES)})$")
    description: str = Field(min_length=2, max_length=2000)
    estimated_value: str | None = Field(default=None, pattern=_DECIMAL_RE)
    currency: str | None = Field(default=None, pattern="^[A-Z]{3}$")
    reference: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("notes", mode="before")
    @classmethod
    def _empty_notes_to_none(cls, v: object):
        if isinstance(v, str) and not v.strip():
            return None
        return v


class CollateralUpdate(BaseModel):
    description: str | None = Field(default=None, min_length=2, max_length=2000)
    estimated_value: str | None = Field(default=None, pattern=_DECIMAL_RE)
    reference: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=2000)


class CollateralOut(BaseModel):
    id: str
    company_id: str
    loan_id: str
    type: str
    description: str
    estimated_value: str | None
    currency: str
    reference: str | None
    status: str
    notes: str | None
    created_at: datetime
    updated_at: datetime
    released_at: datetime | None
    released_by: str | None

    @field_validator("estimated_value", mode="before")
    @classmethod
    def _numeric_to_str(cls, v):
        # SQLAlchemy Numeric devuelve Decimal; el contrato JSON es string.
        return None if v is None else str(v)

    model_config = {"from_attributes": True}


class FileMetaOut(BaseModel):
    """Metadato de un archivo adjunto (Fase 3/25). El binario se sirve
    vía ``GET /api/files/{id}`` con aislamiento por empresa."""
    id: str
    kind: str
    content_type: str
    size: int
    original_name: str | None
    application_id: str | None
    collateral_id: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


# --- Contabilidad doble partida (Fase 11) ---

_ACCOUNT_TYPE_RE = r"^(asset|liability|equity|income|expense)$"


class AccountCreate(BaseModel):
    code: str = Field(min_length=1, max_length=16, pattern=r"^[0-9A-Za-z\-]+$")
    name: str = Field(min_length=2, max_length=200)
    type: str = Field(pattern=_ACCOUNT_TYPE_RE)

    @field_validator("type", mode="before")
    @classmethod
    def _lower_type(cls, v: object):
        return v.lower() if isinstance(v, str) else v


class AccountOut(BaseModel):
    id: str
    code: str
    name: str
    type: str
    is_active: bool

    model_config = {"from_attributes": True}


class JournalLineIn(BaseModel):
    account_code: str = Field(min_length=1, max_length=16)
    debit: str = Field(default="0", pattern=_DECIMAL_RE)
    credit: str = Field(default="0", pattern=_DECIMAL_RE)
    memo: str | None = Field(default=None, max_length=500)


class ManualEntryIn(BaseModel):
    entry_date: date
    description: str = Field(min_length=3, max_length=2000)
    lines: List[JournalLineIn] = Field(min_length=2)


class JournalLineOut(BaseModel):
    account_code: str
    account_name: str
    account_type: str
    debit: str
    credit: str
    memo: str | None


class JournalEntryOut(BaseModel):
    id: str
    company_id: str
    loan_id: str | None
    entry_date: datetime
    source: str
    description: str
    created_by: str | None
    created_at: datetime
    lines: List[JournalLineOut]


class TrialBalanceRowOut(BaseModel):
    code: str
    name: str
    type: str
    debit: str
    credit: str
    balance: str


# --- Inversionistas (Fase 12) ---

class InvestmentCreate(BaseModel):
    """Aporte de capital. Debe venir investor_user_id o investor_name
    (exactamente una vía; el router resuelve la otra)."""
    investor_user_id: str | None = Field(default=None, max_length=32)
    investor_name: str | None = Field(default=None, min_length=2, max_length=200)
    amount: str = Field(pattern=_DECIMAL_RE)
    date: date
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("notes", mode="before")
    @classmethod
    def _empty_notes_to_none(cls, v: object):
        if isinstance(v, str) and not v.strip():
            return None
        return v


class InvestmentOut(BaseModel):
    id: str
    company_id: str
    investor_user_id: str | None
    investor_name: str | None
    amount: str
    date: date
    status: str
    notes: str | None
    created_at: datetime
    updated_at: datetime
    withdrawn_at: datetime | None
    withdrawn_by: str | None

    @field_validator("amount", mode="before")
    @classmethod
    def _numeric_to_str(cls, v):
        # SQLAlchemy Numeric devuelve Decimal; el contrato JSON es string.
        return str(v)

    model_config = {"from_attributes": True}


class InvestmentSummaryRowOut(BaseModel):
    investor_user_id: str | None
    investor_name: str
    active_amount: str
    estimated_return: str


class InvestmentSummaryOut(BaseModel):
    total_active: str
    total_withdrawn: str
    active_count: int
    net_interest_income: str
    rows: List[InvestmentSummaryRowOut]


class AuditLogOut(BaseModel):
    """Salida de consulta de auditoría (Fase 17). Solo lectura."""
    id: str
    company_id: str | None
    actor_id: str | None
    actor_email: str | None = None
    action: str
    entity: str | None
    entity_id: str | None
    detail: str | None
    ip_address: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Reportes gerenciales (Fase 13): solo lectura, estado derivado del motor.
# El dinero viaja como string en el contrato JSON.
# ---------------------------------------------------------------------------

class PortfolioLoanRowOut(BaseModel):
    """Una fila de cartera viva por préstamo activo."""
    loan_id: str
    client_id: str
    client_name: str
    product_name: str
    principal: str
    total_paid: str
    current_balance: str
    unpaid_interest: str
    unpaid_principal: str
    overdue_lines: int
    max_days_overdue: int
    status: str


class PortfolioTotalsOut(BaseModel):
    loans: int
    principal: str
    total_paid: str
    current_balance: str
    overdue_lines: int
    max_days_overdue: int


class PortfolioReportOut(BaseModel):
    rows: List[PortfolioLoanRowOut]
    totals: PortfolioTotalsOut


class AgingBucketOut(BaseModel):
    bucket: str
    amount: str
    lines: int
    loans: int


class AgingLoanRowOut(BaseModel):
    loan_id: str
    client_name: str
    overdue_amount: str
    max_days_overdue: int


class AgingReportOut(BaseModel):
    as_of: date
    buckets: List[AgingBucketOut]
    total_overdue: str
    loans_overdue: int
    rows: List[AgingLoanRowOut]


class MonthlyFlowRowOut(BaseModel):
    month: str
    disbursed: str
    collected: str


class MonthlyFlowOut(BaseModel):
    rows: List[MonthlyFlowRowOut]
    total_disbursed: str
    total_collected: str


class IncomeStatementRowOut(BaseModel):
    code: str
    name: str
    type: str
    amount: str


class IncomeStatementOut(BaseModel):
    rows: List[IncomeStatementRowOut]
    total_income: str
    total_expense: str
    net_income: str


class CashPositionOut(BaseModel):
    cash: str
    receivables: str
    late_fees_receivable: str
    overpayments_liability: str
    outstanding_balance: str
    overdue_amount: str
    net_position: str


class NotificationOut(BaseModel):
    """Notificación in-app (Fase 14). Solo lectura desde el buzón personal."""
    id: str
    kind: str
    title: str
    body: str
    entity: str | None
    entity_id: str | None
    read_at: datetime | None
    created_at: datetime

    model_config = {"from_attributes": True}


class UnreadCountOut(BaseModel):
    unread: int


class MarkAllOut(BaseModel):
    marked: int


# ---------------------------------------------------------------------------
# Fase 24: doble puerto — portal cliente (:3001) + panel proveedor (:3002)
# ---------------------------------------------------------------------------


class PortalRegisterIn(BaseModel):
    """Auto-registro de cliente en el portal con código de invitación.

    El código lo genera la empresa desde el panel proveedor (inalterable,
    ``secrets.token_urlsafe``); el registro valida el código en una
    transacción atómica y nunca crea usuario si es inválido.
    """

    code: str = Field(min_length=8, max_length=64)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=200)


class PortalApplicationIn(BaseModel):
    """Solicitud de préstamo desde el portal autenticado.

    El cliente NO elige condiciones financieras (método, tasa, periodicidad,
    redondeo): esas las fija la configuración financiera de la empresa en el
    servidor. El cliente solo aporta identificación, monto, plazo (cuotas) y
    notas. La moneda tampoco se acepta: se fija desde Company.currency.
    """

    document_type: str = Field(pattern="^(cedula|rnc)$")
    document_number: str = Field(min_length=1, max_length=40,
                                 pattern=_DIGITS_RE)
    first_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    name: str | None = Field(default=None, max_length=200)  # jurídica
    phone: str | None = Field(default=None, max_length=30,
                               pattern=_PHONE_RE)
    # El producto ya no lo elige el cliente: opcional, el servidor deriva.
    product_name: str | None = Field(default=None, min_length=2,
                                      max_length=200)
    amount: str = Field(pattern=_DECIMAL_RE)
    installments: int = Field(ge=1, le=1200)
    notes: str | None = Field(default=None, max_length=2000)
    # Fase 25: garantía opcional elegida por el solicitante (mismo contrato
    # que PublicApplicationCreate; se materializa al aprobar).
    collateral_type: str | None = Field(
        default=None, pattern=f"^({'|'.join(COLLATERAL_TYPES)})$")
    collateral_description: str | None = Field(default=None, max_length=2000)
    collateral_value: str | None = Field(default=None, pattern=_DECIMAL_RE)
    collateral_reference: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _identity_rules(self) -> "PortalApplicationIn":
        # Mismas reglas de identidad fiscal que PublicApplicationCreate.
        if self.document_type == "cedula" and not (self.first_name
                                                   and self.last_name):
            raise ValueError("cedula requiere first_name y last_name")
        if self.document_type == "rnc" and not self.name:
            raise ValueError("rnc requiere name")
        return self

    @field_validator("notes", mode="before")
    @classmethod
    def _empty_notes_to_none(cls, v: object):
        if isinstance(v, str) and not v.strip():
            return None
        return v


class FinancialSettingsIn(BaseModel):
    """Configuración financiera por defecto de la empresa (solo proveedor).

    El cliente nunca ve ni edita estas condiciones: el simulador del portal
    y la pre-carga de términos las consumen como valores por defecto. Los
    términos de cada préstamo siguen siendo inmutables una vez emitidos.
    """

    default_method: str = Field(
        pattern="^(french|german|flat_interest_at_maturity|bullet)$")
    default_round_strategy: str = Field(
        pattern="^(half_up|half_even|down|up)$")
    default_periodicity: str = Field(
        pattern="^(daily|weekly|biweekly|monthly|quarterly|semiannual|annual)$")
    fixed_rate_pct: str = Field(pattern=_DECIMAL_RE)
    late_fee_daily_rate_pct: str = Field(pattern=_DECIMAL_RE)
    grace_days: int = Field(ge=0, le=3650)


class FinancialSettingsOut(BaseModel):
    default_method: str
    default_round_strategy: str
    default_periodicity: str
    fixed_rate_pct: str
    late_fee_daily_rate_pct: str
    grace_days: int
    updated_at: datetime | None = None

    @field_validator("fixed_rate_pct", "late_fee_daily_rate_pct", mode="before")
    @classmethod
    def _numeric_to_str(cls, v):
        # SQLAlchemy Numeric devuelve Decimal; el contrato JSON es string.
        return str(v)

    model_config = {"from_attributes": True}


class CompanyProfileIn(BaseModel):
    """Perfil/contacto de la empresa (Fase 25; solo company_admin).

    Datos de marca que aparecen en los PDFs informativos y en el portal.
    Todos opcionales: ``null``/vacío limpia el campo. El teléfono acepta
    dígitos y separadores (Patrón Fase 25); el email usa EmailStr.
    """

    phone: str | None = Field(default=None, max_length=40,
                               pattern=_PHONE_RE)
    address: str | None = Field(default=None, max_length=300)
    email: EmailStr | None = None
    website: str | None = Field(default=None, max_length=200,
                                 pattern=r"^(https?:\/\/)?[^\s]+$")

    @field_validator("phone", "address", "website", mode="before")
    @classmethod
    def _empty_to_none(cls, v):
        # El formulario del panel envía "" para limpiar un campo.
        if isinstance(v, str) and not v.strip():
            return None
        return v.strip() if isinstance(v, str) else v


class CompanyProfileOut(BaseModel):
    phone: str | None = None
    address: str | None = None
    email: str | None = None
    website: str | None = None
    # Id del CompanyFile del logo (kind=company_logo); None = sin logo.
    logo_asset_id: str | None = None

    model_config = {"from_attributes": True}


class InviteCodeCreate(BaseModel):
    """Generación de código de invitación (solo company_admin)."""

    max_uses: int = Field(default=1, ge=1, le=100000)
    expires_at: datetime | None = None


class InviteCodeOut(BaseModel):
    id: str
    code: str
    max_uses: int
    uses: int
    expires_at: datetime | None
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class SimulateIn(BaseModel):
    """Simulador del portal cliente: el cliente solo introduce monto y plazo.

    La tasa, el método y el resto de condiciones los aporta el servidor
    desde la configuración financiera de la empresa (motor Decimal).
    """

    amount: str = Field(pattern=_DECIMAL_RE)
    installments: int = Field(ge=1, le=1200)


class SimulateOut(BaseModel):
    """Resultado de la simulación (sin persistencia)."""

    currency: str
    terms: dict
    lines: List[ScheduleLineOut]
    total_interest: str
    total_paid: str


class PortalLoanSummaryOut(BaseModel):
    """Resumen de préstamo del portal cliente (solo datos propios)."""

    id: str
    product_name: str
    status: str
    principal: str
    currency: str
    created_at: datetime
    approved_at: datetime | None


class PortalNextPaymentOut(BaseModel):
    """El próximo vencimiento pendiente del cliente (Fase 4).

    Derivado del motor: primera línea no pagada entre TODOS los préstamos
    propios, con el vencimiento más antiguo primero (la mora manda).
    """

    loan_id: str
    due_date: date
    amount: str


class PortalSummaryOut(BaseModel):
    """Resumen agregado del portal cliente (Fase 4).

    Agregados del motor por préstamo propio; dinero siempre como string
    (nunca float). ``active_loans`` cuenta los préstamos en estado activo
    (o vencido si el estado persistido llegara a serlo).
    """

    currency: str
    total_loans: int
    active_loans: int
    total_balance: str
    total_overdue: str
    total_paid: str
    next_payment: PortalNextPaymentOut | None
