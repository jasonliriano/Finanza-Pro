/**
 * Inversionistas: listado de aportes (filtro por estado), resumen por
 * inversionista con retorno estimado, alta de aporte y retiro.
 * InvestmentCreate exige exactamente una vía: investor_user_id o investor_name.
 */
import { useState } from 'react'
import { api } from '../api/client'
import type { InvestmentOut, InvestmentSummaryOut, UserOut } from '../api/types'
import { useAction, useFetch } from '../hooks'
import { useAuth as useAuthCtx } from '../auth/AuthContext'
import { fmtDate, fmtMoney, isValidMoneyInput, shortId } from '../format'
import {
  Badge, Button, EmptyState, ErrorBox, Field, Input, Modal, Select, Table, Td,
} from '../components/ui'
import { IconPlus } from '../components/icons'

export default function InvestmentsPage() {
  const { can } = useAuthCtx()
  const [statusFilter, setStatusFilter] = useState('')
  const [createOpen, setCreateOpen] = useState(false)
  const [withdrawTarget, setWithdrawTarget] = useState<InvestmentOut | null>(null)

  const list = useFetch<InvestmentOut[]>(
    statusFilter
      ? `/api/investments?status_filter=${encodeURIComponent(statusFilter)}`
      : '/api/investments',
  )
  const summary = useFetch<InvestmentSummaryOut>('/api/investments/summary')
  const users = useFetch<UserOut[]>(can('user_manage') ? '/api/users' : null)

  async function withdraw(inv: InvestmentOut) {
    if (!window.confirm('¿Retirar esta inversión? La acción queda auditada.')) return
    await api(`/api/investments/${inv.id}/withdraw`, { method: 'POST' })
    list.reload()
    summary.reload()
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-lg font-semibold text-navy">Inversionistas</h1>
        <div className="flex flex-wrap gap-2">
          <Select className="w-40" value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}>
            <option value="">(todos)</option>
            <option value="active">active</option>
            <option value="withdrawn">withdrawn</option>
          </Select>
          {can('investor_manage') && (
            <Button onClick={() => setCreateOpen(true)}>
              <IconPlus className="mr-1 inline h-4 w-4" /> Nuevo aporte
            </Button>
          )}
        </div>
      </div>

      {summary.data && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <SummaryCard label="Activo total" value={fmtMoney(summary.data.total_active)} />
          <SummaryCard label="Retirado total" value={fmtMoney(summary.data.total_withdrawn)} />
          <SummaryCard label="Aportes activos" value={String(summary.data.active_count)} />
          <SummaryCard label="Interés neto" value={fmtMoney(summary.data.net_interest_income)} />
        </div>
      )}

      {summary.data && summary.data.rows.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white">
          <h2 className="border-b border-slate-100 px-4 py-3 text-sm font-semibold text-navy">
            Por inversionista
          </h2>
          <Table headers={['Inversionista', 'Monto activo', 'Retorno estimado']}>
            {summary.data.rows.map((r, i) => (
              <tr key={i} className="border-t border-slate-50 hover:bg-paper">
                <Td>{r.investor_name || shortId(r.investor_user_id) || '—'}</Td>
                <Td num>{fmtMoney(r.active_amount)}</Td>
                <Td num>{fmtMoney(r.estimated_return)}</Td>
              </tr>
            ))}
          </Table>
        </div>
      )}

      {list.error && <ErrorBox message={list.error} />}
      {list.loading && <p className="text-sm text-slate2">Cargando…</p>}
      {list.data && list.data.length === 0 && (
        <EmptyState>Sin aportes registrados</EmptyState>
      )}
      {list.data && list.data.length > 0 && (
        <Table headers={['Fecha', 'Inversionista', 'Monto', 'Estado', 'Notas', 'Acciones']}>
          {list.data.map((inv) => (
            <tr key={inv.id} className="border-t border-slate-50 hover:bg-paper">
              <Td>{fmtDate(inv.date)}</Td>
              <Td>{inv.investor_name || shortId(inv.investor_user_id) || '—'}</Td>
              <Td num>{fmtMoney(inv.amount)}</Td>
              <Td><Badge value={inv.status} /></Td>
              <Td>{inv.notes ?? ''}</Td>
              <Td>
                {inv.status === 'active' && can('investor_manage') && (
                  <Button variant="danger" onClick={() => withdraw(inv)}>Retirar</Button>
                )}
              </Td>
            </tr>
          ))}
        </Table>
      )}

      {createOpen && (
        <CreateModal users={users.data ?? []} onClose={() => setCreateOpen(false)}
          onDone={() => { setCreateOpen(false); list.reload(); summary.reload() }} />
      )}
      {withdrawTarget && (
        <Modal title="Retirar inversión" onClose={() => setWithdrawTarget(null)}>
          <p className="text-sm text-ink">
            Retiro de <span className="font-mono">{fmtMoney(withdrawTarget.amount)}</span> de
            {' '}{withdrawTarget.investor_name || shortId(withdrawTarget.investor_user_id)}.
          </p>
          <div className="mt-3 flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setWithdrawTarget(null)}>Cancelar</Button>
            <Button variant="danger" onClick={() => {
              withdraw(withdrawTarget).then(() => setWithdrawTarget(null))
            }}>Confirmar retiro</Button>
          </div>
        </Modal>
      )}
    </div>
  )
}

function SummaryCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-3">
      <p className="text-xs text-slate2">{label}</p>
      <p className="mt-1 text-sm font-semibold text-navy">{value}</p>
    </div>
  )
}

function CreateModal({ users, onClose, onDone }: {
  users: UserOut[]; onClose: () => void; onDone: () => void
}) {
  const action = useAction()
  const [mode, setMode] = useState<'user' | 'name'>('name')
  const [investorUserId, setInvestorUserId] = useState('')
  const [investorName, setInvestorName] = useState('')
  const [amount, setAmount] = useState('')
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10))
  const [notes, setNotes] = useState('')

  async function submit() {
    const amt = amount.trim()
    if (!isValidMoneyInput(amt)) { action.reset(); return }
    if (mode === 'user' && !investorUserId) { action.reset(); return }
    if (mode === 'name' && investorName.trim().length < 2) { action.reset(); return }
    await action.run(async () => {
      await api('/api/investments', {
        method: 'POST',
        body: {
          investor_user_id: mode === 'user' ? investorUserId : null,
          investor_name: mode === 'name' ? investorName.trim() : null,
          amount: amt,
          date,
          notes: notes.trim() || null,
        },
      })
      onDone()
    })
  }

  return (
    <Modal title="Nuevo aporte" onClose={onClose}>
      <div className="space-y-3">
        {action.error && <ErrorBox message={action.error} />}
        <Field label="Vía de identificación" hint="Exactamente una: usuario del sistema o nombre libre.">
          <Select value={mode} onChange={(e) => setMode(e.target.value as 'user' | 'name')}>
            <option value="name">Nombre libre</option>
            <option value="user">Usuario del sistema</option>
          </Select>
        </Field>
        {mode === 'user' ? (
          <Field label="Inversionista">
            <Select value={investorUserId} onChange={(e) => setInvestorUserId(e.target.value)}>
              <option value="">— seleccionar —</option>
              {users.map((u) => (
                <option key={u.id} value={u.id}>{u.email} ({u.role})</option>
              ))}
            </Select>
          </Field>
        ) : (
          <Field label="Nombre del inversionista">
            <Input value={investorName} onChange={(e) => setInvestorName(e.target.value)} />
          </Field>
        )}
        <Field label="Monto">
          <Input value={amount} onChange={(e) => setAmount(e.target.value)}
            placeholder="0.00" inputMode="decimal" />
        </Field>
        <Field label="Fecha">
          <Input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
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