/**
 * Portal cliente — Mis préstamos: listado de los préstamos del usuario
 * autenticado (GET /api/portal/my-loans), derivados de sus solicitudes vía
 * application.email == user.email con aislamiento por empresa. Solo lectura:
 * las condiciones las fija la empresa en el servidor.
 *
 * Fase 4: tarjetas de resumen agregado (GET /api/portal/summary) + filtro por
 * estado (mismo patrón que el listado del panel proveedor).
 */
import { Link, useSearchParams } from 'react-router-dom'
import type { PortalLoanSummaryOut, PortalSummaryOut } from '../api/types'
import { useFetch } from '../hooks'
import { fmtDate, fmtMoney, shortId } from '../format'
import { Badge, EmptyState, ErrorBox, Select, Table, Td } from '../components/ui'

const STATUSES = ['pending', 'active', 'overdue', 'paid_off'] as const

export default function PortalLoansPage() {
  const [params, setParams] = useSearchParams()
  const statusFilter = params.get('status') ?? ''
  const loans = useFetch<PortalLoanSummaryOut[]>(
    `/api/portal/my-loans?limit=50${statusFilter ? `&status=${encodeURIComponent(statusFilter)}` : ''}`,
  )
  const summary = useFetch<PortalSummaryOut>('/api/portal/summary')

  function setStatus(s: string) {
    const next = new URLSearchParams(params)
    if (s) next.set('status', s); else next.delete('status')
    setParams(next, { replace: true })
  }

  return (
    <div>
      <div className="mb-5">
        <h1 className="text-xl font-bold text-navy">Mis préstamos</h1>
        <p className="text-sm text-slate2">
          {loans.data
            ? (loans.total !== null
              ? `${loans.data.length} de ${loans.total} préstamo(s)`
              : `${loans.data.length} préstamo(s)`)
            : 'Cargando…'}
        </p>
      </div>

      {/* Fase 4: resumen agregado (dinero como string; el backend cuantiza a
          2 decimales, así que "0.00" identifica el estado vacío). */}
      {summary.error && <ErrorBox message={summary.error} />}
      {summary.data && (
        <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <StatCard label="Préstamos" value={String(summary.data.total_loans)} />
          <StatCard label="En curso" value={String(summary.data.active_loans)} />
          <StatCard label="Saldo total" value={`${fmtMoney(summary.data.total_balance)} ${summary.data.currency}`} />
          <StatCard label="En mora" value={`${fmtMoney(summary.data.total_overdue)} ${summary.data.currency}`}
            danger={fmtMoney(summary.data.total_overdue) !== '0.00'} />
          <StatCard label="Total pagado" value={`${fmtMoney(summary.data.total_paid)} ${summary.data.currency}`} />
          <StatCard label="Próximo vencimiento"
            value={summary.data.next_payment
              ? `${fmtMoney(summary.data.next_payment.amount)} · ${fmtDate(summary.data.next_payment.due_date)}`
              : '—'} />
        </div>
      )}

      {loans.data && loans.data.length > 0 && (
        <div className="mb-4 flex flex-wrap items-center gap-3">
          <Select value={statusFilter} onChange={(e) => setStatus(e.target.value)} className="w-44">
            <option value="">Todos los estados</option>
            {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
          </Select>
        </div>
      )}

      {loans.error && <ErrorBox message={loans.error} />}
      {loans.data && loans.data.length === 0 && (
        <EmptyState>Aún no tiene préstamos. Solicite uno desde «Solicitar préstamo».</EmptyState>
      )}

      {loans.data && loans.data.length > 0 && (
        <Table headers={['ID', 'Producto', 'Estado', 'Monto', 'Creado', 'Aprobado']}>
          {loans.data.map((l) => (
            <tr key={l.id} className="hover:bg-paper/60">
              <Td>
                <Link to={`/loans/${l.id}`} className="font-mono text-[13px] text-brand hover:underline">
                  {shortId(l.id)}
                </Link>
              </Td>
              <Td>
                <Link to={`/loans/${l.id}`} className="hover:text-brand">{l.product_name}</Link>
              </Td>
              <Td><Badge value={l.status} /></Td>
              <Td num>{fmtMoney(l.principal)} {l.currency}</Td>
              <Td>{fmtDate(l.created_at)}</Td>
              <Td>{fmtDate(l.approved_at)}</Td>
            </tr>
          ))}
        </Table>
      )}
    </div>
  )
}

function StatCard({ label, value, danger }: { label: string; value: string; danger?: boolean }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-800">
      <p className="text-xs text-slate2">{label}</p>
      <p className={`mt-1 text-sm font-semibold ${danger ? 'text-danger' : 'text-navy dark:text-slate-100'}`}>{value}</p>
    </div>
  )
}