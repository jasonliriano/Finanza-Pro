/**
 * Contabilidad: catálogo de cuentas, asientos (con filtro por fuente),
 * asiento manual doble entry y balance de comprobación (trial balance).
 * El dinero viaja como strings decimales; nunca floats.
 */
import { useState } from 'react'
import type { ReactNode } from 'react'
import { api } from '../api/client'
import type { AccountOut, JournalEntryOut, TrialBalanceRowOut } from '../api/types'
import { useAction, useFetch } from '../hooks'
import { useAuth as useAuthCtx } from '../auth/AuthContext'
import { fmtMoney, isValidMoneyInput } from '../format'
import {
  Button, EmptyState, ErrorBox, Field, Input, Modal, Select, Table, Td,
} from '../components/ui'
import { IconPlus } from '../components/icons'

const ACCOUNT_TYPES = ['asset', 'liability', 'equity', 'income', 'expense'] as const
const SOURCES = ['', 'loan_disbursement', 'payment', 'manual', 'investment', 'withdrawal',
  'late_fee', 'adjustment'] as const

type Tab = 'entries' | 'accounts' | 'trial'

export default function AccountingPage() {
  const { can } = useAuthCtx()
  const [tab, setTab] = useState<Tab>('entries')
  const [sourceFilter, setSourceFilter] = useState('')
  const [entryOpen, setEntryOpen] = useState(false)
  const [accountOpen, setAccountOpen] = useState(false)

  const entries = useFetch<JournalEntryOut[]>(
    `/api/entries?source=${encodeURIComponent(sourceFilter)}&limit=200`,
  )
  const accounts = useFetch<AccountOut[]>(tab === 'accounts' ? '/api/accounts' : null)
  const trial = useFetch<TrialBalanceRowOut[]>(tab === 'trial' ? '/api/trial-balance' : null)

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-lg font-semibold text-navy dark:text-slate-100">Contabilidad</h1>
        <div className="flex flex-wrap gap-2">
          <TabButton active={tab === 'entries'} onClick={() => setTab('entries')}>Asientos</TabButton>
          <TabButton active={tab === 'accounts'} onClick={() => setTab('accounts')}>Cuentas</TabButton>
          <TabButton active={tab === 'trial'} onClick={() => setTab('trial')}>Balance</TabButton>
          {can('accounting_write') && tab === 'entries' && (
            <Button onClick={() => setEntryOpen(true)}>
              <IconPlus className="mr-1 inline h-4 w-4" /> Asiento manual
            </Button>
          )}
          {can('accounting_write') && tab === 'accounts' && (
            <Button onClick={() => setAccountOpen(true)}>
              <IconPlus className="mr-1 inline h-4 w-4" /> Nueva cuenta
            </Button>
          )}
        </div>
      </div>

      {tab === 'entries' && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <label className="text-sm text-slate2">Fuente:</label>
            <Select className="w-48" value={sourceFilter}
              onChange={(e) => setSourceFilter(e.target.value)}>
              {SOURCES.map((s) => <option key={s} value={s}>{s || '(todas)'}</option>)}
            </Select>
          </div>
          {entries.error && <ErrorBox message={entries.error} />}
          {entries.loading && <p className="text-sm text-slate2">Cargando…</p>}
          {entries.data && entries.data.length === 0 && (
            <EmptyState>Sin asientos para este filtro</EmptyState>
          )}
          {entries.data && entries.data.length > 0 && (
            <div className="space-y-3">
              {entries.data.map((e) => (
                <div key={e.id} className="rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-2.5 dark:border-slate-700">
                    <div className="text-sm">
                      <span className="font-medium text-navy dark:text-slate-100">{e.description}</span>
                      <span className="ml-2 text-slate2">
                        {e.entry_date.slice(0, 10)} · fuente: {e.source}
                      </span>
                    </div>
                    <span className="font-mono text-[11px] text-slate2">{e.id.slice(0, 8)}</span>
                  </div>
                  <Table headers={['Cuenta', 'Tipo', 'Debe', 'Haber', 'Nota']}>
                    {e.lines.map((l, i) => (
                      <tr key={i} className="border-t border-slate-50">
                        <Td>{l.account_code} — {l.account_name}</Td>
                        <Td>{l.account_type}</Td>
                        <Td num>{l.debit !== '0' ? fmtMoney(l.debit) : ''}</Td>
                        <Td num>{l.credit !== '0' ? fmtMoney(l.credit) : ''}</Td>
                        <Td>{l.memo ?? ''}</Td>
                      </tr>
                    ))}
                  </Table>
                </div>
              ))}
            </div>
          )}
        </>
      )}

      {tab === 'accounts' && (
        <>
          {accounts.error && <ErrorBox message={accounts.error} />}
          {accounts.loading && <p className="text-sm text-slate2">Cargando…</p>}
          {accounts.data && accounts.data.length === 0 && (
            <EmptyState>Sin cuentas; el sistema siembra el catálogo básico al crear la empresa</EmptyState>
          )}
          {accounts.data && accounts.data.length > 0 && (
            <Table headers={['Código', 'Nombre', 'Tipo', 'Activa']}>
              {accounts.data.map((a) => (
                <tr key={a.id} className="border-t border-slate-50 hover:bg-paper">
                  <Td className="font-mono">{a.code}</Td>
                  <Td>{a.name}</Td>
                  <Td>{a.type}</Td>
                  <Td>{a.is_active ? 'Sí' : 'No'}</Td>
                </tr>
              ))}
            </Table>
          )}
        </>
      )}

      {tab === 'trial' && (
        <>
          {trial.error && <ErrorBox message={trial.error} />}
          {trial.loading && <p className="text-sm text-slate2">Cargando…</p>}
          {trial.data && trial.data.length === 0 && (
            <EmptyState>Sin movimientos</EmptyState>
          )}
          {trial.data && trial.data.length > 0 && (
            <Table headers={['Código', 'Cuenta', 'Tipo', 'Debe', 'Haber', 'Saldo']}>
              {trial.data.map((r) => (
                <tr key={r.code} className="border-t border-slate-50 hover:bg-paper">
                  <Td className="font-mono">{r.code}</Td>
                  <Td>{r.name}</Td>
                  <Td>{r.type}</Td>
                  <Td num>{fmtMoney(r.debit)}</Td>
                  <Td num>{fmtMoney(r.credit)}</Td>
                  <Td num>{fmtMoney(r.balance)}</Td>
                </tr>
              ))}
            </Table>
          )}
        </>
      )}

      {entryOpen && (
        <ManualEntryModal accounts={accounts.data ?? []} onClose={() => setEntryOpen(false)}
          onDone={() => { setEntryOpen(false); entries.reload() }} />
      )}
      {accountOpen && (
        <AccountModal onClose={() => setAccountOpen(false)}
          onDone={() => { setAccountOpen(false); accounts.reload() }} />
      )}
    </div>
  )
}

function TabButton({ active, onClick, children }: {
  active: boolean; onClick: () => void; children: ReactNode
}) {
  return (
    <button onClick={onClick}
      className={`rounded-lg px-3 py-1.5 text-sm font-medium ${
        active ? 'bg-navy text-white' : 'bg-white text-slate2 hover:bg-paper dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700'
      } border border-slate-200 dark:border-slate-600`}>
      {children}
    </button>
  )
}

interface LineForm { account_code: string; debit: string; credit: string; memo: string }

function ManualEntryModal({ accounts, onClose, onDone }: {
  accounts: AccountOut[]; onClose: () => void; onDone: () => void
}) {
  const action = useAction()
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10))
  const [description, setDescription] = useState('')
  const [lines, setLines] = useState<LineForm[]>([
    { account_code: '', debit: '', credit: '', memo: '' },
    { account_code: '', debit: '', credit: '', memo: '' },
  ])

  function setLine(i: number, patch: Partial<LineForm>) {
    setLines((ls) => ls.map((l, idx) => (idx === i ? { ...l, ...patch } : l)))
  }

  async function submit() {
    const desc = description.trim()
    if (desc.length < 3) { action.reset(); return }
    for (const l of lines) {
      if (!l.account_code) return
      const d = l.debit.trim() || '0'
      const c = l.credit.trim() || '0'
      if (!isValidMoneyInput(d) || !isValidMoneyInput(c)) return
    }
    await action.run(async () => {
      await api('/api/entries', {
        method: 'POST',
        body: {
          entry_date: date,
          description: desc,
          lines: lines.map((l) => ({
            account_code: l.account_code,
            debit: l.debit.trim() || '0',
            credit: l.credit.trim() || '0',
            memo: l.memo.trim() || null,
          })),
        },
      })
      onDone()
    })
  }

  return (
    <Modal title="Asiento manual" onClose={onClose} wide>
      <div className="space-y-3">
        {action.error && <ErrorBox message={action.error} />}
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Fecha">
            <Input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          </Field>
          <Field label="Descripción">
            <Input value={description} onChange={(e) => setDescription(e.target.value)} />
          </Field>
        </div>
        <div className="space-y-2">
          {lines.map((l, i) => (
            <div key={i} className="grid grid-cols-2 gap-2 sm:grid-cols-5">
              <Select value={l.account_code} onChange={(e) => setLine(i, { account_code: e.target.value })}>
                <option value="">— cuenta —</option>
                {accounts.map((a) => (
                  <option key={a.code} value={a.code}>{a.code} {a.name}</option>
                ))}
              </Select>
              <Input placeholder="Debe" value={l.debit} inputMode="decimal"
                onChange={(e) => setLine(i, { debit: e.target.value })} />
              <Input placeholder="Haber" value={l.credit} inputMode="decimal"
                onChange={(e) => setLine(i, { credit: e.target.value })} />
              <Input placeholder="Nota" value={l.memo}
                onChange={(e) => setLine(i, { memo: e.target.value })} />
              {lines.length > 2 && (
                <Button variant="ghost" onClick={() =>
                  setLines((ls) => ls.filter((_, idx) => idx !== i))}>Quitar</Button>
              )}
            </div>
          ))}
          {lines.length < 10 && (
            <Button variant="secondary" onClick={() =>
              setLines((ls) => [...ls, { account_code: '', debit: '', credit: '', memo: '' }])}>
              + Línea
            </Button>
          )}
        </div>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button busy={action.busy} onClick={submit}>Grabar asiento</Button>
        </div>
      </div>
    </Modal>
  )
}

function AccountModal({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const action = useAction()
  const [code, setCode] = useState('')
  const [name, setName] = useState('')
  const [type, setType] = useState<string>('asset')

  async function submit() {
    await action.run(async () => {
      await api('/api/accounts', {
        method: 'POST',
        body: { code: code.trim(), name: name.trim(), type },
      })
      onDone()
    })
  }

  return (
    <Modal title="Nueva cuenta" onClose={onClose}>
      <div className="space-y-3">
        {action.error && <ErrorBox message={action.error} />}
        <Field label="Código" hint="Solo letras, números y guiones (máx. 16).">
          <Input value={code} onChange={(e) => setCode(e.target.value)} />
        </Field>
        <Field label="Nombre">
          <Input value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="Tipo">
          <Select value={type} onChange={(e) => setType(e.target.value)}>
            {ACCOUNT_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
          </Select>
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button busy={action.busy} onClick={submit}>Crear</Button>
        </div>
      </div>
    </Modal>
  )
}