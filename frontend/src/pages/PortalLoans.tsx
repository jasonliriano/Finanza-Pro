/**
 * Portal cliente — Mis préstamos (GET /api/portal/my-loans): listado de los
 * préstamos del usuario autenticado, derivados de sus solicitudes vía
 * application.email == user.email con aislamiento por empresa. Solo lectura:
 * las condiciones las fija la empresa en el servidor.
 */
import { Link } from 'react-router-dom'
import type { PortalLoanSummaryOut } from '../api/types'
import { useFetch } from '../hooks'
import { fmtDate, fmtMoney, shortId } from '../format'
import { Badge, EmptyState, ErrorBox, Table, Td } from '../components/ui'

export default function PortalLoansPage() {
  const loans = useFetch<PortalLoanSummaryOut[]>('/api/portal/my-loans?limit=50')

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