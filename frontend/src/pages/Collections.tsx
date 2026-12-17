/**
 * Cobranzas: resumen de mora, préstamos en mora (derivados del motor) y
 * casos de cobranza. El Badge ya cubre open/resolved/closed y low..critical.
 */
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import type {
  CollectionCaseOut, CollectionsSummaryOut, DelinquentLoanOut,
} from '../api/types'
import { useAction, useFetch } from '../hooks'
import { fmtInt, fmtMoney, shortId } from '../format'
import {
  Badge, Button, Card, EmptyState, ErrorBox, Input, Modal, Spinner, Table, Td,
} from '../components/ui'
import { IconSearch } from '../components/icons'

type Priority = 'low' | 'normal' | 'high' | 'critical'

export default function Collections() {
  const summary = useFetch<CollectionsSummaryOut>('/api/collections/summary')
  const delinquent = useFetch<DelinquentLoanOut[]>('/api/collections/delinquent')
  const [status, setStatus] = useState('')
  const [q, setQ] = useState('')
  const [query, setQuery] = useState('')
  useEffect(() => {
    const t = setTimeout(() => setQuery(q.trim()), 250)
    return () => clearTimeout(t)
  }, [q])

  const cases = useFetch<CollectionCaseOut[]>(`/api/collections/cases${status ? `?status=${status}` : ''}`)

  const delinRows = (delinquent.data ?? []).filter((d) =>
    !query || `${d.client_name} ${d.product_name}`.toLowerCase().includes(query.toLowerCase()))
  const caseRows = (cases.data ?? []).filter((c) =>
    !query || `${c.loan_id} ${c.client_id} ${c.assigned_to ?? ''}`.toLowerCase().includes(query.toLowerCase()))

  return (
    <div className="space-y-4">
      {summary.data && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <SummaryCard label="Préstamos en mora" value={fmtInt(summary.data.delinquent_loans)} />
          <SummaryCard label="Monto vencido" value={fmtMoney(summary.data.total_overdue_amount)} tone="danger" />
          <SummaryCard label="Máx. días en mora" value={fmtInt(summary.data.max_days_overdue)} />
          <SummaryCard label="Casos abiertos" value={fmtInt(summary.data.open_cases)} />
        </div>
      )}
      {summary.error && <ErrorBox message={summary.error} />}

      <Card title="Préstamos en mora" actions={(
        <div className="relative w-full max-w-xs">
          <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400">
            <IconSearch className="h-4 w-4" />
          </span>
          <Input placeholder="Buscar…" value={q} onChange={(e) => setQ(e.target.value)} className="pl-9" />
        </div>
      )}>
        {delinquent.loading ? <Spinner /> : delinquent.error ? <ErrorBox message={delinquent.error} />
          : delinRows.length === 0 ? <EmptyState>Sin préstamos en mora.</EmptyState> : (
          <Table headers={['Cliente', 'Producto', 'Vencido', 'Días', 'Cuotas', 'Caso', '']}>
            {delinRows.map((d) => (
              <tr key={d.loan_id}>
                <Td><Link to={`/loans/${d.loan_id}`} className="hover:text-brand">{d.client_name}</Link></Td>
                <Td>{d.product_name}</Td>
                <Td num className="text-danger">{fmtMoney(d.overdue_amount)}</Td>
                <Td>{fmtInt(d.max_days_overdue)}</Td>
                <Td>{fmtInt(d.overdue_lines)}</Td>
                <Td>{d.open_case_id ? <Badge value="open" /> : '—'}</Td>
                <Td className="text-right"><CreateCaseButton loanId={d.loan_id} onDone={delinquent.reload} /></Td>
              </tr>
            ))}
          </Table>
        )}
      </Card>

      <Card title="Casos de cobranza" actions={(
        <select value={status} onChange={(e) => setStatus(e.target.value)}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-brand focus:outline-none">
          <option value="">Todos</option>
          <option value="open">Abiertos</option>
          <option value="resolved">Resueltos</option>
          <option value="closed">Cerrados</option>
        </select>
      )}>
        {cases.loading ? <Spinner /> : cases.error ? <ErrorBox message={cases.error} />
          : caseRows.length === 0 ? <EmptyState>Sin casos.</EmptyState> : (
          <Table headers={['Préstamo', 'Asignado', 'Prioridad', 'Estado', 'Promesa', 'Notas', '']}>
            {caseRows.map((c) => <CaseRow key={c.id} c={c} onChanged={cases.reload} />)}
          </Table>
        )}
      </Card>
    </div>
  )
}

function SummaryCard({ label, value, tone }: { label: string; value: string; tone?: 'danger' }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="text-xs font-medium uppercase tracking-wide text-slate2">{label}</div>
      <div className={`mt-1 text-xl font-semibold ${tone === 'danger' ? 'text-danger' : 'text-navy'}`}>{value}</div>
    </div>
  )
}

function CreateCaseButton({ loanId, onDone }: { loanId: string; onDone: () => void }) {
  const [open, setOpen] = useState(false)
  const act = useAction()
  const [priority, setPriority] = useState<Priority>('normal')
  const [notes, setNotes] = useState('')
  const [pto, setPto] = useState('')
  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)}>Crear caso</Button>
      {open && (
        <Modal title="Crear caso de cobranza" onClose={() => setOpen(false)}>
          <div className="space-y-3">
            {act.error && <ErrorBox message={act.error} />}
            <label className="block text-sm">
              <span className="mb-1 block font-medium text-ink">Prioridad</span>
              <select value={priority} onChange={(e) => setPriority(e.target.value as Priority)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 focus:border-brand focus:outline-none">
                <option value="low">Baja</option>
                <option value="normal">Normal</option>
                <option value="high">Alta</option>
                <option value="critical">Crítica</option>
              </select>
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium text-ink">Fecha promesa de pago</span>
              <input type="date" value={pto} onChange={(e) => setPto(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 focus:border-brand focus:outline-none" />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium text-ink">Notas</span>
              <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 focus:border-brand focus:outline-none" />
            </label>
            <div className="flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setOpen(false)}>Cancelar</Button>
              <Button busy={act.busy} onClick={() => act.run(async () => {
                await api<CollectionCaseOut>('/api/collections/cases', {
                  method: 'POST',
                  body: { loan_id: loanId, priority, notes: notes.trim() || null, promise_to_pay_date: pto || null },
                })
                setOpen(false)
                onDone()
              })}>Crear</Button>
            </div>
          </div>
        </Modal>
      )}
    </>
  )
}

function CaseRow({ c, onChanged }: { c: CollectionCaseOut; onChanged: () => void }) {
  const act = useAction()
  const [priority, setPriority] = useState<Priority>(c.priority as Priority)
  const [pto, setPto] = useState(c.promise_to_pay_date ?? '')
  const [notes, setNotes] = useState(c.notes ?? '')
  return (
    <tr>
      <Td><Link to={`/loans/${c.loan_id}`} className="font-mono text-[13px] text-brand hover:underline">{shortId(c.loan_id)}</Link></Td>
      <Td>{c.assigned_to ?? '—'}</Td>
      <Td>
        <select value={priority} onChange={(e) => setPriority(e.target.value as Priority)}
          className="rounded border border-slate-200 px-2 py-1 text-xs focus:border-brand focus:outline-none">
          <option value="low">Baja</option>
          <option value="normal">Normal</option>
          <option value="high">Alta</option>
          <option value="critical">Crítica</option>
        </select>
      </Td>
      <Td><Badge value={c.status} /></Td>
      <Td>
        <input type="date" value={pto} onChange={(e) => setPto(e.target.value)}
          className="rounded border border-slate-200 px-2 py-1 text-xs focus:border-brand focus:outline-none" />
      </Td>
      <Td>
        <input value={notes} onChange={(e) => setNotes(e.target.value)}
          className="w-full min-w-[10rem] rounded border border-slate-200 px-2 py-1 text-xs focus:border-brand focus:outline-none" />
      </Td>
      <Td className="text-right whitespace-nowrap">
        {act.error && <span className="mr-2 text-xs text-danger">{act.error}</span>}
        {c.status === 'open' && (
          <Button variant="secondary" busy={act.busy} onClick={() => act.run(async () => {
            await api<CollectionCaseOut>(`/api/collections/cases/${c.id}`, {
              method: 'PATCH',
              body: { priority, promise_to_pay_date: pto || null, notes: notes.trim() || null },
            })
            onChanged()
          })}>Guardar</Button>
        )}
        {c.status === 'open' && (
          <Button variant="success" busy={act.busy} onClick={() => act.run(async () => {
            await api<CollectionCaseOut>(`/api/collections/cases/${c.id}/resolve`, { method: 'POST' })
            onChanged()
          })}>Resolver</Button>
        )}
      </Td>
    </tr>
  )
}