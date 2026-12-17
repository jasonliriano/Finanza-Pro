/**
 * Portal cliente — detalle de un préstamo propio (GET /api/portal/my-loans/{id}):
 * estado vivo derivado del motor + tabla de amortización + pagos registrados
 * (GET /api/portal/my-loans/{id}/payments) + fotos de la garantía
 * (GET /api/portal/my-loans/{id}/collateral-images). Solo lectura; el backend
 * aplica aislamiento por empresa y por email del titular.
 * Fase 5: descarga de documentos informativos en PDF (certificado, recibo
 * por pago y carta de saldo) vía apiBlob.
 */
import type { ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'
import { apiBlob } from '../api/client'
import type { FileMetaOut, LoanStatusOut, PaymentOut } from '../api/types'
import { useFetch } from '../hooks'
import { fmtDate, fmtMoney, shortId } from '../format'
import { Badge, Button, enumLabel, ErrorBox, Table, Td } from '../components/ui'
import { IconDownload } from '../components/icons'
import { CollateralImageGrid } from '../components/CollateralImages'

export default function PortalLoanDetailPage() {
  const { id = '' } = useParams()
  const status = useFetch<LoanStatusOut>(id ? `/api/portal/my-loans/${encodeURIComponent(id)}` : null)
  const payments = useFetch<PaymentOut[]>(
    id ? `/api/portal/my-loans/${encodeURIComponent(id)}/payments` : null,
  )
  const images = useFetch<FileMetaOut[]>(
    id ? `/api/portal/my-loans/${encodeURIComponent(id)}/collateral-images` : null,
  )

  /** Fase 5: descarga genérica de documentos informativos en PDF. */
  async function downloadPdf(path: string, filename: string) {
    const blob = await apiBlob(path)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold text-navy">Mi préstamo</h1>
          <p className="text-sm text-slate2">
            <Link to="/loans" className="hover:text-brand">Volver a mis préstamos</Link>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {status.data && (
            <>
              <Button variant="secondary"
                onClick={() => downloadPdf(
                  `/api/portal/my-loans/${encodeURIComponent(id)}/certificate.pdf`,
                  `certificado-${shortId(id)}.pdf`)}>
                <IconDownload className="mr-1 inline h-4 w-4" /> Certificado
              </Button>
              <Button variant="secondary"
                onClick={() => downloadPdf(
                  `/api/portal/my-loans/${encodeURIComponent(id)}/balance-letter.pdf`,
                  `carta-saldo-${shortId(id)}.pdf`)}>
                <IconDownload className="mr-1 inline h-4 w-4" /> Carta de saldo
              </Button>
            </>
          )}
          {status.data && <Badge value={status.data.status} />}
        </div>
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

      {/* Fase 4: pagos registrados del préstamo (orden de aplicación del
          backend: payment_date, id). */}
      {payments.error && !status.error && <ErrorBox message={payments.error} />}
      {payments.data && payments.data.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800">
          <h2 className="border-b border-slate-100 px-4 py-3 text-sm font-semibold text-navy dark:border-slate-700 dark:text-slate-100">
            Pagos
          </h2>
          <Table headers={['Fecha', 'Monto', 'Método', 'Notas', 'Recibo']}>
            {payments.data.map((p) => (
              <tr key={p.id} className="border-t border-slate-50 hover:bg-paper">
                <Td>{fmtDate(p.payment_date)}</Td>
                <Td num>{fmtMoney(p.amount)}</Td>
                <Td>{enumLabel(p.method)}</Td>
                <Td>{p.notes ?? '—'}</Td>
                <Td>
                  <Button variant="ghost"
                    onClick={() => downloadPdf(
                      `/api/portal/my-loans/${encodeURIComponent(id)}/payments/${p.id}/receipt.pdf`,
                      `recibo-${shortId(p.id)}.pdf`)}>
                    <IconDownload className="mr-1 inline h-4 w-4" /> Recibo
                  </Button>
                </Td>
              </tr>
            ))}
          </Table>
        </div>
      )}

      {/* Fase 25: fotos de la garantía adjuntas por el cliente o el equipo. */}
      {images.error && !status.error && <ErrorBox message={images.error} />}
      {images.data && images.data.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800">
          <h2 className="border-b border-slate-100 px-4 py-3 text-sm font-semibold text-navy dark:border-slate-700 dark:text-slate-100">
            Fotos de la garantía
          </h2>
          <div className="p-4">
            <CollateralImageGrid assets={images.data} emptyLabel="Sin imágenes" />
          </div>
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