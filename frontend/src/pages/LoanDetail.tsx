/**
 * Detalle de préstamo: estado vivo derivado del motor, tabla de amortización,
 * colaterales (+ fotos Fase 25), pago extraordinario/ordinario,
 * reestructuración, liquidación y descarga del contrato PDF.
 */
import { useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, apiBlob, apiForm } from '../api/client'
import type { CollateralOut, FileMetaOut, LoanOut, LoanStatusOut, PaymentOut, SettlementOut } from '../api/types'
import { useAction, useFetch } from '../hooks'
import { useAuth as useAuthCtx } from '../auth/AuthContext'
import { fmtDate, fmtMoney, isValidMoneyInput, shortId, today } from '../format'
import {
  Badge, Button, EmptyState, ErrorBox, Field, Input, Modal, Select,
  Table, Td, enumLabel, useConfirm,
} from '../components/ui'
import { IconDownload, IconPlus } from '../components/icons'
import {
  ALLOWED_IMAGE_TYPES, CollateralImageGrid, MAX_IMAGES, MAX_IMAGE_BYTES,
} from '../components/CollateralImages'

const METHODS = ['cash', 'transfer', 'check', 'card', 'savings'] as const

export default function LoanDetailPage() {
  const { id = '' } = useParams()
  const { can } = useAuthCtx()
  const confirm = useConfirm()
  const [payOpen, setPayOpen] = useState(false)
  const [restructureOpen, setRestructureOpen] = useState(false)
  const [colOpen, setColOpen] = useState(false)
  // Fase 25: garantía cuya fotos se están administrando (modal).
  const [imagesFor, setImagesFor] = useState<CollateralOut | null>(null)

  const loan = useFetch<LoanOut>(id ? `/api/loans/${id}` : null)
  const status = useFetch<LoanStatusOut>(id ? `/api/loans/${id}/status` : null)
  const settlement = useFetch<SettlementOut>(id ? `/api/loans/${id}/settlement` : null)
  const collaterals = useFetch<CollateralOut[]>(
    id && loan.data ? `/api/loans/${id}/collaterals` : null,
  )
  // Fase 5: pagos registrados (alimenta los botones de recibo PDF).
  const payments = useFetch<PaymentOut[]>(
    id && loan.data ? `/api/loans/${id}/payments` : null,
  )

  async function downloadContract() {
    const blob = await apiBlob(`/api/loans/${id}/contract.pdf`)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `contrato-${shortId(id)}.pdf`
    a.click()
    URL.revokeObjectURL(url)
  }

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
          <h1 className="text-lg font-semibold text-navy">
            Préstamo {shortId(id)}
          </h1>
          {loan.data && (
            <p className="text-sm text-slate2">
              <Link to={`/loans?client_id=${loan.data.client_id}`} className="hover:text-brand">
                Cliente {shortId(loan.data.client_id)}
              </Link>
              {' · '}{loan.data.product_name}
            </p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {loan.data && <Badge value={loan.data.status} />}
          <Button variant="secondary" onClick={downloadContract}>
            <IconDownload className="mr-1 inline h-4 w-4" /> Contrato PDF
          </Button>
          <Button variant="secondary"
            onClick={() => downloadPdf(`/api/loans/${id}/certificate.pdf`,
              `certificado-${shortId(id)}.pdf`)}>
            <IconDownload className="mr-1 inline h-4 w-4" /> Certificado
          </Button>
          <Button variant="secondary"
            onClick={() => downloadPdf(`/api/loans/${id}/balance-letter.pdf`,
              `carta-saldo-${shortId(id)}.pdf`)}>
            <IconDownload className="mr-1 inline h-4 w-4" /> Carta de saldo
          </Button>
          {can('loan_approve') && loan.data?.status === 'pending' && (
            <ApproveButton loanId={id} onDone={loan.reload} />
          )}
          {can('payment_register') && (
            <Button onClick={() => setPayOpen(true)}>
              <IconPlus className="mr-1 inline h-4 w-4" /> Registrar pago
            </Button>
          )}
          {can('loan_restructure') && (
            <Button variant="secondary" onClick={() => setRestructureOpen(true)}>
              Reestructurar
            </Button>
          )}
        </div>
      </div>

      {loan.error && <ErrorBox message={loan.error} />}

      {status.data && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <StatCard label="Estado vivo" value={<Badge value={status.data.status} />} />
          <StatCard label="Saldo actual" value={fmtMoney(status.data.current_balance)} />
          <StatCard label="Total pagado" value={fmtMoney(status.data.total_paid)} />
          <StatCard label="Mora" value={fmtMoney(status.data.overdue_amount)}
            danger={status.data.overdue_lines > 0} />
          <StatCard label="Cuotas pagadas" value={String(status.data.paid_lines)} />
          <StatCard label="Crédito no aplicado" value={fmtMoney(status.data.unapplied_credit)} />
        </div>
      )}

      {settlement.data && (
        <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-800">
          <h2 className="mb-2 text-sm font-semibold text-navy dark:text-slate-100">Liquidación anticipada</h2>
          <div className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-5">
            <div><span className="text-slate2">Capital:</span>{' '}
              <span className="font-mono">{fmtMoney(settlement.data.capital_balance)}</span></div>
            <div><span className="text-slate2">Interés pendiente:</span>{' '}
              <span className="font-mono">{fmtMoney(settlement.data.interest_pending)}</span></div>
            <div><span className="text-slate2">Recargos:</span>{' '}
              <span className="font-mono">{fmtMoney(settlement.data.late_fees)}</span></div>
            <div><span className="text-slate2">Total a pagar:</span>{' '}
              <span className="font-mono font-semibold">{fmtMoney(settlement.data.total_payoff)}</span></div>
            <div><span className="text-slate2">Al:</span>{' '}
              {settlement.data.as_of ? fmtDate(settlement.data.as_of) : '—'}</div>
          </div>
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

      {/* Fase 5: pagos registrados del préstamo; cada uno descargable
          como recibo PDF. */}
      {payments.error && <ErrorBox message={payments.error} />}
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
                      `/api/loans/${id}/payments/${p.id}/receipt.pdf`,
                      `recibo-${shortId(p.id)}.pdf`)}>
                    <IconDownload className="mr-1 inline h-4 w-4" /> Recibo
                  </Button>
                </Td>
              </tr>
            ))}
          </Table>
        </div>
      )}

      <div className="rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800">
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3 dark:border-slate-700">
          <h2 className="text-sm font-semibold text-navy dark:text-slate-100">Colaterales</h2>
          {can('loan_write') && (
            <Button variant="secondary" onClick={() => setColOpen(true)}>
              <IconPlus className="mr-1 inline h-4 w-4" /> Agregar
            </Button>
          )}
        </div>
        {collaterals.loading && <p className="p-4 text-sm text-slate2">Cargando…</p>}
        {collaterals.error && <ErrorBox message={collaterals.error} />}
        {collaterals.data && collaterals.data.length === 0 && (
          <EmptyState>Sin colaterales registrados</EmptyState>
        )}
        {collaterals.data && collaterals.data.length > 0 && (
          <Table headers={['Tipo', 'Descripción', 'Valor estimado', 'Estado', 'Acciones']}>
            {collaterals.data.map((c) => (
              <tr key={c.id} className="border-t border-slate-50 hover:bg-paper">
                <Td>{enumLabel(c.type)}</Td>
                <Td>{c.description}</Td>
                <Td num>{c.estimated_value ? fmtMoney(c.estimated_value) : '—'}</Td>
                <Td><Badge value={c.status} /></Td>
                <Td>
                  <div className="flex gap-2">
                    {/* Fase 25: visor/gestor de fotos de esta garantía. */}
                    <Button variant="ghost" onClick={() => setImagesFor(c)}>Fotos</Button>
                    {c.status === 'active' && can('loan_write') && (
                      <>
                        <Button variant="ghost" onClick={() =>
                          confirm.ask({
                            title: 'Liberar colateral',
                            message: '¿Liberar este colateral? Quedará registrado como "Liberado" y sin efecto garantizador.',
                            confirmLabel: 'Liberar',
                            onConfirm: () =>
                              api(`/api/collaterals/${c.id}/release`, { method: 'POST' })
                                .then(collaterals.reload),
                          })
                        }>Liberar</Button>
                        <Button variant="danger" onClick={() =>
                          confirm.ask({
                            title: 'Ejecutar colateral',
                            message: '¿Ejecutar este colateral? La acción queda auditada y no se puede deshacer.',
                            confirmLabel: 'Ejecutar',
                            danger: true,
                            onConfirm: () =>
                              api(`/api/collaterals/${c.id}/execute`, { method: 'POST' })
                                .then(collaterals.reload),
                          })
                        }>Ejecutar</Button>
                      </>
                    )}
                  </div>
                </Td>
              </tr>
            ))}
          </Table>
        )}
      </div>

      {payOpen && (
        <PaymentModal loanId={id} onClose={() => setPayOpen(false)}
          onDone={() => { setPayOpen(false); status.reload(); settlement.reload(); payments.reload() }} />
      )}
      {restructureOpen && (
        <RestructureModal loanId={id} onClose={() => setRestructureOpen(false)}
          onDone={() => { setRestructureOpen(false); status.reload(); settlement.reload(); loan.reload() }} />
      )}
      {colOpen && (
        <CollateralModal loanId={id} onClose={() => setColOpen(false)}
          onDone={() => { setColOpen(false); collaterals.reload() }} />
      )}
      {imagesFor && (
        <CollateralImagesModal loanId={id} collateral={imagesFor}
          canWrite={can('loan_write')} onClose={() => setImagesFor(null)} />
      )}
      {confirm.dialog}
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

function ApproveButton({ loanId, onDone }: { loanId: string; onDone: () => void }) {
  const action = useAction()
  return (
    <>
      <Button busy={action.busy} onClick={() => action.run(async () => {
        await api(`/api/loans/${loanId}/approve`, { method: 'POST' })
        onDone()
        return 'Préstamo aprobado'
      })}>Aprobar</Button>
      {action.error && <ErrorBox message={action.error} />}
    </>
  )
}

function PaymentModal({ loanId, onClose, onDone }: {
  loanId: string; onClose: () => void; onDone: () => void
}) {
  const action = useAction()
  const [amount, setAmount] = useState('')
  const [date, setDate] = useState(today())
  const [method, setMethod] = useState<string>('cash')
  const [extraordinary, setExtraordinary] = useState(false)
  const [notes, setNotes] = useState('')

  async function submit() {
    await action.run(async () => {
      // Validación local del dinero: mismo patrón que el backend (evita 422).
      if (!amount.trim() || !isValidMoneyInput(amount.trim())) {
        throw new Error('Monto inválido: use un decimal positivo, p. ej. 1500.00')
      }
      await api(`/api/loans/${loanId}/payments`, {
        method: 'POST',
        body: {
          amount: amount.trim(),
          payment_date: date,
          method,
          is_extraordinary: extraordinary,
          notes: notes.trim() || null,
        },
      })
      onDone()
    })
  }

  return (
    <Modal title="Registrar pago" onClose={onClose}>
      <div className="space-y-3">
        {action.error && <ErrorBox message={action.error} />}
        <Field label="Monto">
          <Input value={amount} onChange={(e) => setAmount(e.target.value)}
            placeholder="0.00" inputMode="decimal" />
        </Field>
        <Field label="Fecha">
          <Input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
        <Field label="Método">
          <Select value={method} onChange={(e) => setMethod(e.target.value)}>
            {METHODS.map((m) => <option key={m} value={m}>{enumLabel(m)}</option>)}
          </Select>
        </Field>
        <label className="flex items-center gap-2 text-sm text-ink">
          <input type="checkbox" checked={extraordinary}
            onChange={(e) => setExtraordinary(e.target.checked)} />
          Pago extraordinario (abono a capital)
        </label>
        <Field label="Notas">
          <Input value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button busy={action.busy} onClick={submit}>Registrar</Button>
        </div>
      </div>
    </Modal>
  )
}

function RestructureModal({ loanId, onClose, onDone }: {
  loanId: string; onClose: () => void; onDone: () => void
}) {
  const action = useAction()
  const confirm = useConfirm()
  const [strategy, setStrategy] = useState('reduce_installments')

  async function submit() {
    confirm.ask({
      title: 'Reestructurar préstamo',
      message: 'La reestructuración reemplaza el snapshot de condiciones del préstamo. ¿Continuar?',
      confirmLabel: 'Reestructurar',
      danger: true,
      onConfirm: async () => {
        await api(`/api/loans/${loanId}/restructure`, {
          method: 'POST',
          body: { strategy },
        })
        onDone()
      },
    })
  }

  return (
    <>
      <Modal title="Reestructurar préstamo" onClose={onClose}>
        <div className="space-y-3">
          {action.error && <ErrorBox message={action.error} />}
          <Field label="Estrategia" hint="reduce_installments conserva la cuota y reduce plazos; reduce_payment conserva el plazo y reduce la cuota.">
            <Select value={strategy} onChange={(e) => setStrategy(e.target.value)}>
              <option value="reduce_installments">Reducir cuotas</option>
              <option value="reduce_payment">Reducir cuota</option>
            </Select>
          </Field>
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={onClose}>Cancelar</Button>
            <Button variant="danger" busy={action.busy} onClick={submit}>Reestructurar</Button>
          </div>
        </div>
      </Modal>
      {confirm.dialog}
    </>
  )
}

function CollateralModal({ loanId, onClose, onDone }: {
  loanId: string; onClose: () => void; onDone: () => void
}) {
  const action = useAction()
  const [type, setType] = useState('vehiculo')
  const [description, setDescription] = useState('')
  const [estimatedValue, setEstimatedValue] = useState('')
  const [reference, setReference] = useState('')
  const [notes, setNotes] = useState('')

  const TYPES = ['vehiculo', 'inmueble', 'nomina', 'pagare', 'aval_personal', 'otro'] as const

  async function submit() {
    await action.run(async () => {
      // Valor estimado opcional, pero si se informa debe ser decimal válido.
      if (estimatedValue.trim() && !isValidMoneyInput(estimatedValue.trim())) {
        throw new Error('Valor estimado inválido: use un decimal, p. ej. 250000.00')
      }
      await api(`/api/loans/${loanId}/collaterals`, {
        method: 'POST',
        body: {
          type,
          description: description.trim(),
          estimated_value: estimatedValue.trim() || null,
          reference: reference.trim() || null,
          notes: notes.trim() || null,
        },
      })
      onDone()
    })
  }

  return (
    <Modal title="Agregar colateral" onClose={onClose}>
      <div className="space-y-3">
        {action.error && <ErrorBox message={action.error} />}
        <Field label="Tipo">
          <Select value={type} onChange={(e) => setType(e.target.value)}>
            {TYPES.map((t) => <option key={t} value={t}>{enumLabel(t)}</option>)}
          </Select>
        </Field>
        <Field label="Descripción">
          <Input value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <Field label="Valor estimado" hint="Opcional; formato decimal (nunca float en tránsito).">
          <Input value={estimatedValue} onChange={(e) => setEstimatedValue(e.target.value)}
            placeholder="0.00" inputMode="decimal" />
        </Field>
        <Field label="Referencia">
          <Input value={reference} onChange={(e) => setReference(e.target.value)} />
        </Field>
        <Field label="Notas">
          <Input value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button busy={action.busy} onClick={submit}>Guardar</Button>
        </div>
      </div>
    </Modal>
  )
}

/**
 * Fase 25 — fotos adjuntas a una garantía: listar (GET), subir
 * (POST multipart, campo "files") y eliminar (DELETE). El borrado exige
 * confirmación; la subida respeta el límite de imágenes por garantía.
 */
function CollateralImagesModal({ loanId, collateral, canWrite, onClose }: {
  loanId: string
  collateral: CollateralOut
  canWrite: boolean
  onClose: () => void
}) {
  const images = useFetch<FileMetaOut[]>(
    `/api/loans/${loanId}/collaterals/${collateral.id}/images`,
  )
  const confirm = useConfirm()
  const action = useAction()
  const [warn, setWarn] = useState<string | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  const remaining = MAX_IMAGES - (images.data?.length ?? 0)

  function onPick(e: React.ChangeEvent<HTMLInputElement>) {
    const picked = Array.from(e.target.files ?? [])
    if (fileRef.current) fileRef.current.value = ''
    if (picked.length === 0) return
    const accepted: File[] = []
    let rejected = 0
    for (const f of picked) {
      if (!ALLOWED_IMAGE_TYPES.includes(f.type) || f.size > MAX_IMAGE_BYTES) {
        rejected++
        continue
      }
      accepted.push(f)
    }
    const batch = accepted.slice(0, Math.max(remaining, 0))
    if (batch.length === 0) {
      setWarn(rejected > 0
        ? 'Ninguna imagen cumple los requisitos (JPEG/PNG/WebP, máx. 10 MB por archivo).'
        : `Esta garantía ya alcanzó el límite de ${MAX_IMAGES} imágenes.`)
      return
    }
    const dropped = accepted.length - batch.length + rejected
    setWarn(dropped > 0
      ? `Solo se subirán ${batch.length} imagen(es); límite de ${MAX_IMAGES} por garantía`
        + (rejected > 0 ? ` y ${rejected} descartada(s) por tipo/tamaño.` : '.')
      : null)
    action.run(async () => {
      const fd = new FormData()
      batch.forEach((f) => fd.append('files', f))
      await apiForm<unknown>(`/api/loans/${loanId}/collaterals/${collateral.id}/images`, fd)
      images.reload()
    })
  }

  function onDelete(asset: FileMetaOut) {
    confirm.ask({
      title: 'Eliminar imagen',
      message: '¿Eliminar esta imagen de la garantía? La acción queda auditada y no se puede deshacer.',
      confirmLabel: 'Eliminar',
      danger: true,
      onConfirm: () =>
        api(`/api/loans/${loanId}/collaterals/${collateral.id}/images/${asset.id}`,
            { method: 'DELETE' })
          .then(images.reload),
    })
  }

  return (
    <Modal title={`Fotos — ${enumLabel(collateral.type)}`} onClose={onClose}>
      <div className="space-y-3">
        {action.error && <ErrorBox message={action.error} />}
        {images.error && <ErrorBox message={images.error} />}
        {images.loading && <p className="text-sm text-slate2">Cargando…</p>}
        {canWrite && (
          <Field label="Adjuntar imágenes"
            hint={`JPEG/PNG/WebP de hasta 10 MB; máx. ${MAX_IMAGES} por garantía`}>
            <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp"
              multiple disabled={remaining <= 0} onChange={onPick}
              className="block w-full text-sm text-slate2 file:mr-3 file:rounded-md file:border-0 file:bg-brand file:px-3 file:py-1.5 file:text-white" />
          </Field>
        )}
        {warn && <p className="text-sm text-danger">{warn}</p>}
        {images.data && (
          <CollateralImageGrid assets={images.data}
            onDelete={canWrite ? onDelete : undefined}
            emptyLabel="Esta garantía no tiene imágenes" />
        )}
      </div>
    </Modal>
  )
}