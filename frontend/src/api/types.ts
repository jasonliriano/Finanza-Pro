/**
 * Tipos del contrato JSON de Finanza Pro (espejo de backend/app/schemas.py).
 *
 * REGLA DE ORO: el dinero y las tasas viajan SIEMPRE como string decimal
 * (patrón ^\d+(\.\d{1,6})?$). Nunca se convierten a float en el frontend.
 */

export type Money = string
export type ISODate = string // YYYY-MM-DD
export type ISODateTime = string

// --- Auth / usuarios ---

export interface UserOut {
  id: string
  company_id: string | null
  email: string
  full_name: string
  role: string
  is_active: boolean
  totp_enabled: boolean
}

export interface SuperUserOut extends UserOut {
  company_name: string | null
}

export interface TwoFactorSetup {
  secret: string
  provisioning_uri: string
}

export interface CompanyOut {
  id: string
  name: string
  rnc: string | null
  currency: string
  status: string
}

export interface PlatformMetrics {
  companies_total: number
  companies_by_status: Record<string, number>
  users_total: number
  users_active: number
  loans_total: number
  loans_by_status: Record<string, number>
}

export interface LoginResponse {
  access_token: string
  refresh_token: string | null
  token_type: string
  requires_2fa: boolean
  user: UserOut | null
}

export interface TokenPair {
  access_token: string
  refresh_token: string
  token_type: string
}

// --- Clientes ---

export interface ClientOut {
  id: string
  company_id: string
  document_type: 'cedula' | 'rnc'
  document_number: string
  first_name: string | null
  last_name: string | null
  name: string | null
  full_name: string
  phone: string | null
  active: boolean
  created_at: ISODateTime
}

// --- Préstamos ---

export interface LoanTermsIn {
  principal: Money
  annual_rate_pct: Money
  interest_type: 'flat_init' | 'outstanding' | 'simple_init' | 'compound'
  rate_basis: 'annual' | 'periodic' | 'flat_annual'
  periodicity: 'daily' | 'weekly' | 'biweekly' | 'monthly' | 'quarterly' | 'semiannual' | 'annual'
  method: 'french' | 'german' | 'flat_interest_at_maturity' | 'bullet' | 'custom'
  installments: number
  start_date: ISODate
  grace_periods: number
  grace_days: number
  late_fee_daily_rate_pct: Money
  round_strategy: 'half_up' | 'half_even' | 'down' | 'up'
}

export interface LoanOut {
  id: string
  company_id: string
  client_id: string
  product_name: string
  status: string
  terms: Record<string, unknown>
  notes: string | null
  created_at: ISODateTime
  approved_at: ISODateTime | null
  approved_by: string | null
  closed_at: ISODateTime | null
}

export interface ScheduleLineOut {
  number: number
  due_date: ISODate
  beginning_balance: Money
  interest: Money
  principal: Money
  total_payment: Money
  ending_balance: Money
  status: 'PENDING' | 'PAID' | 'OVERDUE' | 'PARTIAL'
  unpaid_interest: Money
  unpaid_principal: Money
  overdue_amount: Money
}

export interface LoanStatusOut {
  loan_id: string
  status: string
  current_balance: Money
  total_paid: Money
  overdue_amount: Money
  max_days_overdue: number
  unapplied_credit: Money
  paid_lines: number
  overdue_lines: number
  unpaid_interest: Money
  unpaid_principal: Money
  lines: ScheduleLineOut[]
}

export interface PaymentOut {
  id: string
  loan_id: string
  company_id: string
  amount: Money
  payment_date: ISODate
  method: string
  is_extraordinary: boolean
  notes: string | null
  created_at: ISODateTime
}

export interface SettlementOut {
  capital_balance: Money
  interest_pending: Money
  late_fees: Money
  total_payoff: Money
  as_of: ISODate | null
}

// --- Garantías ---

export interface CollateralOut {
  id: string
  company_id: string
  loan_id: string
  type: string
  description: string
  estimated_value: Money | null
  currency: string
  reference: string | null
  status: 'active' | 'released' | 'executed'
  notes: string | null
  created_at: ISODateTime
  updated_at: ISODateTime
  released_at: ISODateTime | null
  released_by: string | null
}

// --- Cobranzas ---

export interface DelinquentLoanOut {
  loan_id: string
  client_id: string
  client_name: string
  product_name: string
  overdue_amount: Money
  max_days_overdue: number
  overdue_lines: number
  current_balance: Money
  open_case_id: string | null
}

export interface CollectionsSummaryOut {
  delinquent_loans: number
  total_overdue_amount: Money
  max_days_overdue: number
  open_cases: number
}

export interface CollectionCaseOut {
  id: string
  company_id: string
  loan_id: string
  client_id: string
  assigned_to: string | null
  status: 'open' | 'resolved' | 'closed'
  priority: 'low' | 'normal' | 'high' | 'critical'
  notes: string | null
  promise_to_pay_date: ISODate | null
  created_at: ISODateTime
  updated_at: ISODateTime
  resolved_at: ISODateTime | null
  resolved_by: string | null
}

// --- Solicitudes digitales ---

export interface ApplicationOut {
  id: string
  company_id: string
  status: string
  document_type: string
  document_number: string
  first_name: string | null
  last_name: string | null
  name: string | null
  full_name: string
  phone: string | null
  email: string | null
  product_name: string
  amount: Money
  currency: string
  interest_type: string
  rate_pct: Money
  rate_basis: string
  periodicity: string
  installments: number
  method: string
  notes: string | null
  created_at: ISODateTime
  decided_at: ISODateTime | null
  decided_by: string | null
  decision_notes: string | null
  loan_id: string | null
  client_id: string | null
  // Fase 25: garantía declarada por el solicitante (opcional).
  collateral_type: string | null
  collateral_description: string | null
  collateral_value: Money | null
  collateral_reference: string | null
}

export interface PublicLinkOut {
  token: string
  url: string
}

/** Cuerpo del formulario público POST /api/public/applications/{token}.
 *  La moneda NO se envía: el backend la fija desde la Company. */
export interface PublicApplicationCreate {
  document_type: 'cedula' | 'rnc'
  document_number: string
  first_name?: string | null
  last_name?: string | null
  name?: string | null
  phone?: string | null
  email?: string | null
  amount: string
  interest_type: string
  rate_pct: string
  rate_basis: string
  periodicity: string
  installments: number
  method: string
  notes?: string | null
}

export interface ApplicationDecisionIn {
  notes?: string | null
}

// --- Inversionistas ---

export interface InvestmentOut {
  id: string
  company_id: string
  investor_user_id: string | null
  investor_name: string | null
  amount: Money
  date: ISODate
  status: string
  notes: string | null
  created_at: ISODateTime
  updated_at: ISODateTime
  withdrawn_at: ISODateTime | null
  withdrawn_by: string | null
}

export interface InvestmentSummaryOut {
  total_active: Money
  total_withdrawn: Money
  active_count: number
  net_interest_income: Money
  rows: Array<{
    investor_user_id: string | null
    investor_name: string
    active_amount: Money
    estimated_return: Money
  }>
}

// --- Contabilidad ---

export interface AccountOut {
  id: string
  code: string
  name: string
  type: 'asset' | 'liability' | 'equity' | 'income' | 'expense'
  is_active: boolean
}

export interface JournalLineOut {
  account_code: string
  account_name: string
  account_type: string
  debit: Money
  credit: Money
  memo: string | null
}

export interface JournalEntryOut {
  id: string
  company_id: string
  loan_id: string | null
  entry_date: ISODateTime
  source: string
  description: string
  created_by: string | null
  created_at: ISODateTime
  lines: JournalLineOut[]
}

export interface TrialBalanceRowOut {
  code: string
  name: string
  type: string
  debit: Money
  credit: Money
  balance: Money
}

// --- Reportes ---

export interface PortfolioReportOut {
  rows: Array<{
    loan_id: string
    client_id: string
    client_name: string
    product_name: string
    principal: Money
    total_paid: Money
    current_balance: Money
    unpaid_interest: Money
    unpaid_principal: Money
    overdue_lines: number
    max_days_overdue: number
    status: string
  }>
  totals: {
    loans: number
    principal: Money
    total_paid: Money
    current_balance: Money
    overdue_lines: number
    max_days_overdue: number
  }
}

export interface AgingReportOut {
  as_of: ISODate
  buckets: Array<{ bucket: string; amount: Money; lines: number; loans: number }>
  total_overdue: Money
  loans_overdue: number
  rows: Array<{ loan_id: string; client_name: string; overdue_amount: Money; max_days_overdue: number }>
}

export interface MonthlyFlowOut {
  rows: Array<{ month: string; disbursed: Money; collected: Money }>
  total_disbursed: Money
  total_collected: Money
}

export interface IncomeStatementOut {
  rows: Array<{ code: string; name: string; type: string; amount: Money }>
  total_income: Money
  total_expense: Money
  net_income: Money
}

export interface CashPositionOut {
  cash: Money
  receivables: Money
  late_fees_receivable: Money
  overpayments_liability: Money
  outstanding_balance: Money
  overdue_amount: Money
  net_position: Money
}

// --- Notificaciones / auditoría ---

export interface UnreadCountOut {
  unread: number
}

// --- Fase 24: portal del cliente y configuración financiera ---

export interface FinancialSettingsIn {
  default_method: string
  default_round_strategy: string
  default_periodicity: string
  fixed_rate_pct: string
  late_fee_daily_rate_pct: string
  grace_days: number
}

export interface FinancialSettingsOut {
  default_method: string
  default_round_strategy: string
  default_periodicity: string
  fixed_rate_pct: string
  late_fee_daily_rate_pct: string
  grace_days: number
  updated_at: string | null
}

/** Fase 25: perfil/contacto de la empresa (marca de PDFs y portal). */
export interface CompanyProfileIn {
  phone: string | null
  address: string | null
  email: string | null
  website: string | null
}

export interface CompanyProfileOut {
  phone: string | null
  address: string | null
  email: string | null
  website: string | null
  /** Id del CompanyFile del logo; null = sin logo. */
  logo_asset_id: string | null
}

export interface InviteCodeCreate {
  max_uses: number
  expires_at: string | null
}

export interface InviteCodeOut {
  id: string
  code: string
  max_uses: number
  uses: number
  expires_at: string | null
  is_active: boolean
  created_at: string
}

export interface SimulateIn {
  amount: string
  installments: number
}

export interface SimulateOut {
  currency: string
  terms: Record<string, unknown>
  lines: ScheduleLineOut[]
  total_interest: string
  total_paid: string
}

export interface PortalLoanSummaryOut {
  id: string
  product_name: string
  status: string
  principal: string
  currency: string
  created_at: string
  approved_at: string | null
}

/** Próximo vencimiento del cliente (Fase 4): línea impaga más antigua entre
 *  los préstamos en curso; amount = intereses + capital de esa línea. */
export interface PortalNextPaymentOut {
  loan_id: string
  due_date: ISODate
  amount: Money
}

/** Resumen agregado del cliente (GET /api/portal/summary). El dinero viaja
 *  como string (nunca float); los agregados de saldo/mora/próximo vencimiento
 *  solo cuentan préstamos EN CURSO (active/overdue). */
export interface PortalSummaryOut {
  currency: string
  total_loans: number
  active_loans: number
  total_balance: Money
  total_overdue: Money
  total_paid: Money
  next_payment: PortalNextPaymentOut | null
}

export interface PortalRegisterIn {
  code: string
  email: string
  password: string
  full_name: string
}

export interface PortalApplicationIn {
  document_type: 'cedula' | 'rnc'
  document_number: string
  first_name: string | null
  last_name: string | null
  name: string | null
  phone: string | null
  amount: string
  installments: number
  notes: string | null
  // Fase 25: el cliente elige su garantía al aplicar (opcional).
  collateral_type?: string | null
  collateral_description?: string | null
  collateral_value?: string | null
  collateral_reference?: string | null
}

/** Metadatos de un archivo subido (Fase 25: imágenes de garantías, logo).
 *  El binario se sirve vía ``GET /api/files/{id}`` autenticado. */
export interface FileMetaOut {
  id: string
  kind: 'collateral_image' | 'company_logo'
  content_type: string
  size: number
  original_name: string | null
  application_id: string | null
  collateral_id: string | null
  created_at: ISODateTime
}

export interface NotificationOut {
  id: string
  kind: string
  title: string
  body: string
  entity: string | null
  entity_id: string | null
  read_at: ISODateTime | null
  created_at: ISODateTime
}

export interface AuditLogOut {
  id: string
  company_id: string | null
  actor_id: string | null
  actor_email: string | null
  action: string
  entity: string | null
  entity_id: string | null
  detail: string | null
  ip_address: string | null
  created_at: ISODateTime
}