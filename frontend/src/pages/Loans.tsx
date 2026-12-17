/**
 * Lista de préstamos: filtros por estado, cliente y texto; alta de préstamo
 * nuevo con snapshot de condiciones (inmutable tras creado).
 */
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import type { ClientOut, LoanOut } from '../api/types'
import { useFetch } from '../hooks'
import { useAuth as useAuthCtx } from '../auth/AuthContext'
import { fmtDate, isValidMoneyInput, shortId, today } from '../format'
import {
  Badge, Button, EmptyState, ErrorBox, Field, Input, Modal, Select, Table, Td,
} from '../components/ui'
import { IconPlus, IconSearch } from '../components/icons'

const STATUSES = ['pending', 'active', 'overdue', 'paid_off'] as const

interface TermsForm {
  principal: string
  annual_rate_pct: string
  interest_type: string
  rate_basis: string
  periodicity: string
  method: string
  installments: string
  start_date: string
  grace_periods: string
  grace_days: string
  late_fee_daily_rate_pct: string
  round_strategy: string
}

const defaultTerms: TermsForm = {
  principal: '10000.00',
  annual_rate_pct: '12',
  interest_type: 'outstanding',
  rate_basis: 'annual',
  periodicity: 'monthly',
  method: 'french',
  installments: '12',
  start_date: today(),
  grace_periods: '0',
  grace_days: '0',
  late_fee_daily_rate_pct: '0',
  round_strategy: 'half_up',
}

export default function LoansPage() {
  const { can } = useAuthCtx()
  const [params, setParams] = useSearchParams()
  const statusFilter = params.get('status') ?? ''
  const clientId = params.get('client_id') ?? ''
  const [q, setQ] = useState(params.get('q') ?? '')
  const [debouncedQ, setDebouncedQ] = useState(q)
  const [creating, setCreating] = useState(false)
  const [terms, setTerms] = useState<TermsForm>(defaultTerms)
  const [clientSearch, setClientSearch] = useState('')
  const [debouncedClientSearch, setDebouncedClientSearch] = useState('')
  const [selectedClientId, setSelectedClientId] = useState(clientId)
  const [productName, setProductName] = useState('')
  const [notes, setNotes] = useState('')
  const [formError, setFormError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const loans = useFetch<LoanOut[]>(
    `/api/loans?status=${encodeURIComponent(statusFilter)}&client_id=${encodeURIComponent(clientId)}&q=${encodeURIComponent(debouncedQ)}&limit=50`,
  )
  const clientMatches = useFetch<ClientOut[]>(
    creating && debouncedClientSearch.trim().length >= 2
      ? `/api/clients?q=${encodeURIComponent(debouncedClientSearch.trim())}&limit=50`
      : null,
  )

  // Debounce 250ms del buscador de clientes del modal de alta.
  useEffect(() => {
    const t = setTimeout(() => setDebouncedClientSearch(clientSearch), 250)
    return () => clearTimeout(t)
  }, [clientSearch])

  useEffect(() => {
    const t = setTimeout(() => {
      setDebouncedQ(q)
      const next = new URLSearchParams(params)
      if (q) next.set('q', q); else next.delete('q')
      setParams(next, { replace: true })
    }, 250)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q])

  function setStatus(s: string) {
    const next = new URLSearchParams(params)
    if (s) next.set('status', s); else next.delete('status')
    setParams(next, { replace: true })
  }

  async function submitLoan() {
    setFormError(null)
    if (!selectedClientId) { setFormError('Seleccione un cliente'); return }
    // Validación local del dinero: mismo patrón que el backend (evita 422).
    if (!isValidMoneyInput(terms.principal.trim())) {
      setFormError('Monto (principal) inválido: use un decimal positivo, p. ej. 10000.00'); return
    }
    if (!isValidMoneyInput(terms.annual_rate_pct.trim())) {
      setFormError('Tasa % anual inválida: use un decimal no negativo, p. ej. 12 o 12.5'); return
    }
    if (!isValidMoneyInput(terms.late_fee_daily_rate_pct.trim())) {
      setFormError('Mora % diaria inválida: use un decimal no negativo'); return
    }
    const installments = Number(terms.installments)
    if (!Number.isInteger(installments) || installments < 1) {
      setFormError('Cuotas inválidas'); return
    }
    setBusy(true)
    try {
      await api('/api/loans', {
        method: 'POST',
        body: {
          client_id: selectedClientId,
          product_name: productName.trim(),
          notes: notes.trim() || null,
          terms: {
            principal: terms.principal.trim(),
            annual_rate_pct: terms.annual_rate_pct.trim(),
            interest_type: terms.interest_type,
            rate_basis: terms.rate_basis,
            periodicity: terms.periodicity,
            method: terms.method,
            installments,
            start_date: terms.start_date,
            grace_periods: Number(terms.grace_periods) || 0,
            grace_days: Number(terms.grace_days) || 0,
            late_fee_daily_rate_pct: terms.late_fee_daily_rate_pct.trim(),
            round_strategy: terms.round_strategy,
          },
        },
      })
      setCreating(false)
      setProductName('')
      setNotes('')
      setTerms(defaultTerms)
      loans.reload()
    } catch (e) {
      setFormError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div>
      <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-navy">Préstamos</h1>
          <p className="text-sm text-slate2">
            {loans.data
              ? (loans.total !== null
                ? `${loans.data.length} de ${loans.total} préstamo(s)`
                : `${loans.data.length} préstamo(s)`)
              : 'Cargando…'}
          </p>
        </div>
        {can('loan_write') && (
          <Button onClick={() => { setCreating(true); setFormError(null) }}>
            <IconPlus className="h-4 w-4" /> Nuevo préstamo
          </Button>
        )}
      </div>

      <div className="mb-4 flex flex-wrap items-center gap-3">
        <div className="relative">
          <IconSearch className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate2" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Buscar…" className="w-64 pl-9" />
        </div>
        <Select value={statusFilter} onChange={(e) => setStatus(e.target.value)} className="w-44">
          <option value="">Todos los estados</option>
          {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
        </Select>
        {clientId && (
          <button
            onClick={() => {
              const next = new URLSearchParams(params)
              next.delete('client_id')
              setParams(next, { replace: true })
            }}
            className="rounded-full bg-blue-100 px-3 py-1 text-xs text-blue-800 hover:bg-blue-200"
          >
            cliente: {shortId(clientId)} ×
          </button>
        )}
      </div>

      {loans.error && <ErrorBox message={loans.error} />}
      {loans.data && loans.data.length === 0 && <EmptyState>Sin préstamos.</EmptyState>}

      {loans.data && loans.data.length > 0 && (
        <Table headers={['ID', 'Cliente', 'Producto', 'Estado', 'Creado', 'Aprobado']}>
          {loans.data.map((l) => (
            <tr key={l.id} className="hover:bg-paper/60">
              <Td><Link to={`/loans/${l.id}`} className="font-mono text-[13px] text-brand hover:underline">{shortId(l.id)}</Link></Td>
              <Td><Link to={`/loans/${l.id}`} className="hover:text-brand">{shortId(l.client_id)}</Link></Td>
              <Td>{l.product_name}</Td>
              <Td><Badge value={l.status} /></Td>
              <Td>{fmtDate(l.created_at)}</Td>
              <Td>{fmtDate(l.approved_at)}</Td>
            </tr>
          ))}
        </Table>
      )}

      {creating && (
        <Modal title="Nuevo préstamo" onClose={() => setCreating(false)} wide>
          <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void submitLoan() }}>
            <ErrorBox message={formError} />
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Cliente" hint={clientMatches.data ? `${clientMatches.data.length} coincidencia(s)` : (debouncedClientSearch.trim().length >= 2 ? 'Sin coincidencias' : 'Busque por nombre o documento (mín. 2 caracteres)')}>
                <Input
                  value={clientSearch}
                  onChange={(e) => setClientSearch(e.target.value)}
                  placeholder="Buscar cliente…"
                />
                <Select
                  value={selectedClientId}
                  onChange={(e) => setSelectedClientId(e.target.value)}
                  className="mt-2"
                  required
                >
                  <option value="">— seleccione —</option>
                  {(clientMatches.data ?? []).map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.full_name} ({c.document_number})
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Nombre del producto">
                <Input required value={productName} onChange={(e) => setProductName(e.target.value)} minLength={2} />
              </Field>
            </div>

            <fieldset className="grid gap-3 rounded-lg border border-slate-200 p-3 sm:grid-cols-2 lg:grid-cols-3">
              <legend className="px-1 text-xs font-semibold uppercase text-slate2">Condiciones (snapshot)</legend>
              <Field label="Monto (principal)">
                <Input required value={terms.principal} onChange={(e) => setTerms({ ...terms, principal: e.target.value })} />
              </Field>
              <Field label="Tasa % anual">
                <Input required value={terms.annual_rate_pct} onChange={(e) => setTerms({ ...terms, annual_rate_pct: e.target.value })} />
              </Field>
              <Field label="Cuotas">
                <Input required type="number" min={1} max={1200} value={terms.installments} onChange={(e) => setTerms({ ...terms, installments: e.target.value })} />
              </Field>
              <Field label="Tipo de interés">
                <Select value={terms.interest_type} onChange={(e) => setTerms({ ...terms, interest_type: e.target.value })}>
                  <option value="flat_init">flat_init</option>
                  <option value="outstanding">outstanding</option>
                  <option value="simple_init">simple_init</option>
                  <option value="compound">compound</option>
                </Select>
              </Field>
              <Field label="Base de tasa">
                <Select value={terms.rate_basis} onChange={(e) => setTerms({ ...terms, rate_basis: e.target.value })}>
                  <option value="annual">annual</option>
                  <option value="periodic">periodic</option>
                  <option value="flat_annual">flat_annual</option>
                </Select>
              </Field>
              <Field label="Periodicidad">
                <Select value={terms.periodicity} onChange={(e) => setTerms({ ...terms, periodicity: e.target.value })}>
                  {['daily', 'weekly', 'biweekly', 'monthly', 'quarterly', 'semiannual', 'annual'].map((p) => (
                    <option key={p} value={p}>{p}</option>
                  ))}
                </Select>
              </Field>
              <Field label="Método">
                <Select value={terms.method} onChange={(e) => setTerms({ ...terms, method: e.target.value })}>
                  <option value="french">french</option>
                  <option value="german">german</option>
                  <option value="flat_interest_at_maturity">flat_interest_at_maturity</option>
                  <option value="bullet">bullet</option>
                  <option value="custom">custom</option>
                </Select>
              </Field>
              <Field label="Fecha de inicio">
                <Input type="date" required value={terms.start_date} onChange={(e) => setTerms({ ...terms, start_date: e.target.value })} />
              </Field>
              <Field label="Estrategia de redondeo">
                <Select value={terms.round_strategy} onChange={(e) => setTerms({ ...terms, round_strategy: e.target.value })}>
                  {['half_up', 'half_even', 'down', 'up'].map((r) => <option key={r} value={r}>{r}</option>)}
                </Select>
              </Field>
              <Field label="Gracia (periodos)">
                <Input type="number" min={0} value={terms.grace_periods} onChange={(e) => setTerms({ ...terms, grace_periods: e.target.value })} />
              </Field>
              <Field label="Gracia (días)">
                <Input type="number" min={0} value={terms.grace_days} onChange={(e) => setTerms({ ...terms, grace_days: e.target.value })} />
              </Field>
              <Field label="Mora % diaria">
                <Input value={terms.late_fee_daily_rate_pct} onChange={(e) => setTerms({ ...terms, late_fee_daily_rate_pct: e.target.value })} />
              </Field>
            </fieldset>

            <Field label="Notas">
              <Input value={notes} onChange={(e) => setNotes(e.target.value)} />
            </Field>

            <div className="flex justify-end gap-2">
              <Button type="button" variant="secondary" onClick={() => setCreating(false)}>Cancelar</Button>
              <Button type="submit" busy={busy}>Crear préstamo</Button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  )
}