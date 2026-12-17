/**
 * Reportes: cartera, antigüedad de mora, flujo mensual, estado de resultados
 * y posición de tesorería. Cada reporte se consulta bajo demanda (pestaña
 * activa) para no disparar GETs innecesarios.
 */
import { useState } from 'react'
import type { ReactNode } from 'react'
import type {
  AgingReportOut, CashPositionOut, IncomeStatementOut, MonthlyFlowOut,
  PortfolioReportOut,
} from '../api/types'
import { useFetch } from '../hooks'
import { fmtDate, fmtMoney } from '../format'
import { EmptyState, ErrorBox, Field, Input, Table, Td } from '../components/ui'

type Tab = 'portfolio' | 'aging' | 'flow' | 'income' | 'cash'

const TABS: Array<{ id: Tab; label: string }> = [
  { id: 'portfolio', label: 'Cartera' },
  { id: 'aging', label: 'Antigüedad de mora' },
  { id: 'flow', label: 'Flujo mensual' },
  { id: 'income', label: 'Estado de resultados' },
  { id: 'cash', label: 'Tesorería' },
]

export default function ReportsPage() {
  const [tab, setTab] = useState<Tab>('portfolio')
  const [asOf, setAsOf] = useState('')

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-lg font-semibold text-navy dark:text-slate-100">Reportes</h1>
        <div className="flex flex-wrap gap-2">
          {TABS.map((t) => (
            <button key={t.id} onClick={() => setTab(t.id)}
              className={`rounded-lg border border-slate-200 px-3 py-1.5 text-sm font-medium dark:border-slate-600 ${
                tab === t.id ? 'bg-navy text-white' : 'bg-white text-slate2 hover:bg-paper dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700'
              }`}>
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {(tab === 'aging' || tab === 'cash') && (
        <div className="flex items-end gap-2">
          <Field label="Fecha de referencia" hint="Vacío = hoy.">
            <Input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} />
          </Field>
        </div>
      )}

      {tab === 'portfolio' && <Portfolio />}
      {tab === 'aging' && <Aging asOf={asOf} />}
      {tab === 'flow' && <Flow />}
      {tab === 'income' && <Income />}
      {tab === 'cash' && <Cash asOf={asOf} />}
    </div>
  )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800">
      <h2 className="border-b border-slate-100 px-4 py-3 text-sm font-semibold text-navy dark:border-slate-700 dark:text-slate-100">
        {title}
      </h2>
      {children}
    </div>
  )
}

function Loading({ error, loading }: { error: string | null; loading: boolean }) {
  if (error) return <ErrorBox message={error} />
  if (loading) return <p className="text-sm text-slate2">Cargando…</p>
  return null
}

function Portfolio() {
  const { data, error, loading } = useFetch<PortfolioReportOut>('/api/reports/portfolio')
  return (
    <div className="space-y-4">
      <Loading error={error} loading={loading} />
      {data && (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
            <Kpi label="Préstamos" value={String(data.totals.loans)} />
            <Kpi label="Capital" value={fmtMoney(data.totals.principal)} />
            <Kpi label="Pagado" value={fmtMoney(data.totals.total_paid)} />
            <Kpi label="Saldo por cobrar" value={fmtMoney(data.totals.current_balance)} />
            <Kpi label="Cuotas en mora" value={String(data.totals.overdue_lines)} />
          </div>
          {data.rows.length === 0 ? <EmptyState>Sin préstamos activos</EmptyState> : (
            <Section title="Cartera viva">
              <Table headers={['Préstamo', 'Cliente', 'Producto', 'Capital', 'Pagado', 'Saldo', 'Int. pendiente', 'Cap. pendiente', 'Cuotas mora', 'Días máx.']}>
                {data.rows.map((r) => (
                  <tr key={r.loan_id} className="border-t border-slate-50 hover:bg-paper">
                    <Td>{r.loan_id.slice(0, 8)}</Td>
                    <Td>{r.client_name}</Td>
                    <Td>{r.product_name}</Td>
                    <Td num>{fmtMoney(r.principal)}</Td>
                    <Td num>{fmtMoney(r.total_paid)}</Td>
                    <Td num>{fmtMoney(r.current_balance)}</Td>
                    <Td num>{fmtMoney(r.unpaid_interest)}</Td>
                    <Td num>{fmtMoney(r.unpaid_principal)}</Td>
                    <Td num>{r.overdue_lines}</Td>
                    <Td num>{r.max_days_overdue}</Td>
                  </tr>
                ))}
              </Table>
            </Section>
          )}
        </>
      )}
    </div>
  )
}

function Aging({ asOf }: { asOf: string }) {
  const path = asOf ? `/api/reports/aging?as_of=${asOf}` : '/api/reports/aging'
  const { data, error, loading } = useFetch<AgingReportOut>(path)
  return (
    <div className="space-y-4">
      <Loading error={error} loading={loading} />
      {data && (
        <>
          <p className="text-sm text-slate2">
            Al {fmtDate(data.as_of)} · {data.loans_overdue} préstamo(s) en mora ·
            total {fmtMoney(data.total_overdue)}
          </p>
          <Section title="Buckets">
            <Table headers={['Bucket', 'Monto', 'Cuotas', 'Préstamos']}>
              {data.buckets.map((b) => (
                <tr key={b.bucket} className="border-t border-slate-50 hover:bg-paper">
                  <Td>{b.bucket}</Td>
                  <Td num>{fmtMoney(b.amount)}</Td>
                  <Td num>{b.lines}</Td>
                  <Td num>{b.loans}</Td>
                </tr>
              ))}
            </Table>
          </Section>
          {data.rows.length > 0 && (
            <Section title="Préstamos en mora">
              <Table headers={['Préstamo', 'Cliente', 'Mora', 'Días máx.']}>
                {data.rows.map((r) => (
                  <tr key={r.loan_id} className="border-t border-slate-50 hover:bg-paper">
                    <Td>{r.loan_id.slice(0, 8)}</Td>
                    <Td>{r.client_name}</Td>
                    <Td num>{fmtMoney(r.overdue_amount)}</Td>
                    <Td num>{r.max_days_overdue}</Td>
                  </tr>
                ))}
              </Table>
            </Section>
          )}
        </>
      )}
    </div>
  )
}

function Flow() {
  const { data, error, loading } = useFetch<MonthlyFlowOut>('/api/reports/monthly-flow')
  return (
    <div className="space-y-4">
      <Loading error={error} loading={loading} />
      {data && (
        <>
          <div className="grid grid-cols-2 gap-3">
            <Kpi label="Desembolsado" value={fmtMoney(data.total_disbursed)} />
            <Kpi label="Cobrado" value={fmtMoney(data.total_collected)} />
          </div>
          {data.rows.length === 0 ? <EmptyState>Sin movimientos</EmptyState> : (
            <Section title="Flujo mensual">
              <Table headers={['Mes', 'Desembolsos', 'Cobros']}>
                {data.rows.map((r) => (
                  <tr key={r.month} className="border-t border-slate-50 hover:bg-paper">
                    <Td>{r.month}</Td>
                    <Td num>{fmtMoney(r.disbursed)}</Td>
                    <Td num>{fmtMoney(r.collected)}</Td>
                  </tr>
                ))}
              </Table>
            </Section>
          )}
        </>
      )}
    </div>
  )
}

function Income() {
  const { data, error, loading } = useFetch<IncomeStatementOut>('/api/reports/income-statement')
  return (
    <div className="space-y-4">
      <Loading error={error} loading={loading} />
      {data && (
        <>
          <div className="grid grid-cols-3 gap-3">
            <Kpi label="Ingresos" value={fmtMoney(data.total_income)} />
            <Kpi label="Gastos" value={fmtMoney(data.total_expense)} />
            <Kpi label="Utilidad neta" value={fmtMoney(data.net_income)} />
          </div>
          {data.rows.length === 0 ? <EmptyState>Sin movimientos contables</EmptyState> : (
            <Section title="Cuentas de resultado">
              <Table headers={['Código', 'Cuenta', 'Tipo', 'Monto']}>
                {data.rows.map((r) => (
                  <tr key={r.code} className="border-t border-slate-50 hover:bg-paper">
                    <Td className="font-mono">{r.code}</Td>
                    <Td>{r.name}</Td>
                    <Td>{r.type}</Td>
                    <Td num>{fmtMoney(r.amount)}</Td>
                  </tr>
                ))}
              </Table>
            </Section>
          )}
        </>
      )}
    </div>
  )
}

function Cash({ asOf }: { asOf: string }) {
  const path = asOf ? `/api/reports/cash-position?as_of=${asOf}` : '/api/reports/cash-position'
  const { data, error, loading } = useFetch<CashPositionOut>(path)
  return (
    <div className="space-y-4">
      <Loading error={error} loading={loading} />
      {data && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Kpi label="Caja" value={fmtMoney(data.cash)} />
          <Kpi label="Cuentas por cobrar" value={fmtMoney(data.receivables)} />
          <Kpi label="Recargos por cobrar" value={fmtMoney(data.late_fees_receivable)} />
          <Kpi label="Sobrepagos (pasivo)" value={fmtMoney(data.overpayments_liability)} />
          <Kpi label="Saldo outstanding" value={fmtMoney(data.outstanding_balance)} />
          <Kpi label="Mora" value={fmtMoney(data.overdue_amount)} />
          <Kpi label="Posición neta" value={fmtMoney(data.net_position)} />
        </div>
      )}
    </div>
  )
}

function Kpi({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-800">
      <p className="text-xs text-slate2">{label}</p>
      <p className="mt-1 text-sm font-semibold text-navy dark:text-slate-100">{value}</p>
    </div>
  )
}