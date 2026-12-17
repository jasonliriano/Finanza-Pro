/**
 * Portal cliente — detalle de un préstamo propio (GET /api/portal/my-loans/{id}):
 * estado vivo derivado del motor + tabla de amortización. Solo lectura; el
 * backend aplica aislamiento por empresa y por email del titular.
 */
import type { ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'
import type { LoanStatusOut } from '../api/types'
import { useFetch } from '../hooks'
import { fmtDate, fmtMoney } from '../format'
import { Badge, ErrorBox, Table, Td } from '../components/ui'

export default function PortalLoanDetailPage() {
  const { id = '' } = useParams()
  const status = useFetch<LoanStatusOut>(id ? `/api/portal/my-loans/${encodeURIComponent(id)}` : null)

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold text-navy">Mi préstamo</h1>
          <p className="text-sm text-slate2">
            <Link to="/loans" className="hover:text-brand">Volver a mis préstamos</Link>
          </p>
        </div>
        {status.data && <Badge value={status.data.status} />}
      </div>

      {status.error && <ErrorBox message={status.error} />}
      {status.loading && <p className="text-sm text-slate2">Cargando…</p>}

      {status.data && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <StatCard label="Estado" value={<Badge value={status.data.status} />} />
          <StatCard label="Saldo actual" value={fmtMoney(status.data.current_balance)} />
          <StatCard label="Total pagado" value={fmtMoney(status.data.total_paid)} />
          <StatCard label="Mora" value={fmtMoney(status.data.overdue_amount)}
            danger={status.data.overdue_lines > 0} />
          <StatCard label="Cuotas pagadas" value={String(status.data.paid_lines)} />
          <StatCard label="Crédito no aplicado" value={fmtMoney(status.data.unapplied_credit)} />
        </div>
      )}

      {status.data && status.data.lines.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800">
          <h2 className="border-b border-slate-100 px-4 py-3 text-sm font-semibold text-navy dark:border-slate-700 dark:text-slate-100">
            Tabla de amortización
          </h2>
          <Table headers={['#', 'Vence', 'Saldo inicial', 'Interés', 'Capital', 'Cuota', 'Saldo final', 'Estado']}>
            {status.data.lines.map((l) => (
              <tr key={l.number} className="border-t border-slate-50 hover:bg-paper">
                <Td>{l.number}</Td>
                <Td>{fmtDate(l.due_date)}</Td>
                <Td num>{fmtMoney(l.beginning_balance)}</Td>
                <Td num>{fmtMoney(l.interest)}</Td>
                <Td num>{fmtMoney(l.principal)}</Td>
                <Td num>{fmtMoney(l.total_payment)}</Td>
                <Td num>{fmtMoney(l.ending_balance)}</Td>
                <Td><Badge value={l.status} /></Td>
              </tr>
            ))}
          </Table>
        </div>
      )}
    </div>
  )
}

function StatCard({ label, value, danger }: { label: string; value: ReactNode; danger?: boolean }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-800">
      <p className="text-xs text-slate2">{label}</p>
      <p className={`mt-1 text-sm font-semibold ${danger ? 'text-danger' : 'text-navy dark:text-slate-100'}`}>{value}</p>
    </div>
  )
}