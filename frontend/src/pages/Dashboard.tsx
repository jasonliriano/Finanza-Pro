/**
 * Panel principal: tarjetas de resumen según permisos del usuario.
 * Cada sección se carga de forma independiente; un 403 simply no muestra esa
 * tarjeta (el backend es la fuente de verdad).
 */
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { useFetch } from '../hooks'
import { useAuth } from '../auth/AuthContext'
import { fmtInt, fmtMoney } from '../format'
import type {
  CollectionsSummaryOut, PortfolioReportOut, UnreadCountOut,
} from '../api/types'
import { Card, ErrorBox, Spinner, enumLabel } from '../components/ui'
import { IconAlert, IconBanknote, IconBell, IconInbox } from '../components/icons'

function Stat({ label, value, to, tone = 'default' }: {
  label: string; value: string; to?: string; tone?: 'default' | 'danger' | 'success'
}) {
  const valueCls = tone === 'danger' ? 'text-danger' : tone === 'success' ? 'text-mint' : 'text-navy dark:text-slate-100'
  const body = (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm transition-shadow hover:shadow dark:border-slate-700 dark:bg-slate-800">
      <div className="text-xs font-medium uppercase tracking-wide text-slate2">{label}</div>
      <div className={`mt-1 font-mono text-lg font-semibold ${valueCls}`}>{value}</div>
    </div>
  )
  return to ? <Link to={to}>{body}</Link> : body
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div>
      <h2 className="mb-2 text-sm font-semibold text-navy dark:text-slate-100">{title}</h2>
      {children}
    </div>
  )
}

export default function DashboardPage() {
  const { user, can } = useAuth()
  const portfolio = useFetch<PortfolioReportOut>(can('report_read') ? '/api/reports/portfolio' : null)
  const collections = useFetch<CollectionsSummaryOut>(can('collection_manage') ? '/api/collections/summary' : null)
  const unread = useFetch<UnreadCountOut>('/api/notifications/unread-count')

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-navy dark:text-slate-100">Panel</h1>
        <p className="text-sm text-slate2">Bienvenida, {user?.full_name}.</p>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {portfolio.loading && <div className="col-span-full"><Spinner /></div>}
        {portfolio.data && (
          <>
            <Stat label="Préstamos" value={fmtInt(portfolio.data.totals.loans)} to="/loans" />
            <Stat label="Capital total" value={fmtMoney(portfolio.data.totals.principal)} to="/loans" />
            <Stat label="Saldo por cobrar" value={fmtMoney(portfolio.data.totals.current_balance)} to="/loans" />
            <Stat
              label="Líneas en mora" value={fmtInt(portfolio.data.totals.overdue_lines)}
              to="/collections" tone={portfolio.data.totals.overdue_lines > 0 ? 'danger' : 'default'}
            />
          </>
        )}
        {collections.data && (
          <>
            <Stat
              label="Préstamos en mora" value={fmtInt(collections.data.delinquent_loans)}
              to="/collections" tone={collections.data.delinquent_loans > 0 ? 'danger' : 'default'}
            />
            <Stat label="Monto en mora" value={fmtMoney(collections.data.total_overdue_amount)} to="/collections" tone="danger" />
            <Stat label="Casos abiertos" value={fmtInt(collections.data.open_cases)} to="/collections" />
          </>
        )}
        {unread.data && (
          <Stat label="Notificaciones sin leer" value={fmtInt(unread.data.unread)} to="/notifications" />
        )}
      </div>

      {(portfolio.error || collections.error) && (
        <ErrorBox message={portfolio.error ?? collections.error} />
      )}

      {can('report_read') && portfolio.data && (
        <Section title="Resumen de cartera">
          <Card>
            <dl className="grid grid-cols-2 gap-4 text-sm sm:grid-cols-4">
              <div>
                <dt className="text-slate2">Capital original</dt>
                <dd className="font-mono font-semibold text-navy">{fmtMoney(portfolio.data.totals.principal)}</dd>
              </div>
              <div>
                <dt className="text-slate2">Total pagado</dt>
                <dd className="font-mono font-semibold text-mint">{fmtMoney(portfolio.data.totals.total_paid)}</dd>
              </div>
              <div>
                <dt className="text-slate2">Saldo actual</dt>
                <dd className="font-mono font-semibold text-navy">{fmtMoney(portfolio.data.totals.current_balance)}</dd>
              </div>
              <div>
                <dt className="text-slate2">Mora máxima (días)</dt>
                <dd className="font-mono font-semibold text-danger">{fmtInt(portfolio.data.totals.max_days_overdue)}</dd>
              </div>
            </dl>
          </Card>
        </Section>
      )}

      {collections.data && collections.data.delinquent_loans > 0 && (
        <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
          <IconAlert className="h-4 w-4 shrink-0" />
          Hay {fmtInt(collections.data.delinquent_loans)} préstamo(s) en mora.
          <Link to="/collections" className="ml-1 inline-flex items-center gap-1 font-medium underline">
            Ver cobranzas <IconBanknote className="h-3.5 w-3.5" />
          </Link>
        </div>
      )}

      {!can('report_read') && !can('collection_manage') && (
        <div className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate2 shadow-sm dark:border-slate-700 dark:bg-slate-800">
          <div className="flex items-center gap-2">
            <IconInbox className="h-4 w-4" />
            Su rol ({user ? enumLabel(user.role) : 'desconocido'}) no tiene acceso a cartera ni cobranzas.
          </div>
        </div>
      )}

      <div className="flex flex-wrap gap-2 text-sm">
        {can('client_write') && (
          <Link to="/clients" className="rounded-lg border border-slate-200 bg-white px-3 py-2 hover:bg-paper dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700">
            Ir a clientes
          </Link>
        )}
        {can('loan_read') && (
          <Link to="/loans" className="rounded-lg border border-slate-200 bg-white px-3 py-2 hover:bg-paper dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700">
            Ir a préstamos
          </Link>
        )}
        <Link to="/notifications" className="rounded-lg border border-slate-200 bg-white px-3 py-2 hover:bg-paper dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700">
          <span className="inline-flex items-center gap-1"><IconBell className="h-4 w-4" /> Notificaciones</span>
        </Link>
      </div>
    </div>
  )
}