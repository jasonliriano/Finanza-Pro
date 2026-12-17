/**
 * Bandeja de solicitudes de préstamo (staff) y formulario público /apply/:token.
 * El formulario público POST a /api/public/applications/{token} sin sesión.
 */
import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { api } from '../api/client'
import type { ApplicationOut, PublicApplicationCreate } from '../api/types'
import { useAction, useFetch } from '../hooks'
import { fmtMoney, isValidMoneyInput, shortId } from '../format'
import {
  Badge, Button, Card, EmptyState, ErrorBox, Field, Input, PageHeader,
  Select, Spinner, Table, Td,
} from '../components/ui'
import { IconCheck, IconX } from '../components/icons'

const INTEREST_TYPES = ['flat_init', 'outstanding', 'simple_init', 'compound'] as const
const RATE_BASES = ['annual', 'periodic', 'flat_annual'] as const
const PERIODICITIES = ['daily', 'weekly', 'biweekly', 'monthly', 'quarterly', 'semiannual', 'annual'] as const
const METHODS = ['french', 'german', 'flat_interest_at_maturity', 'bullet', 'custom'] as const

export default function Applications() {
  const [status, setStatus] = useState('')
  const [q, setQ] = useState('')
  const [query, setQuery] = useState('')
  useEffect(() => {
    const t = setTimeout(() => setQuery(q.trim()), 250)
    return () => clearTimeout(t)
  }, [q])

  const path = `/api/applications${status ? `?status=${status}` : ''}`
  const { data, error, loading, reload } = useFetch<ApplicationOut[]>(path)

  const rows = (data ?? []).filter((a) =>
    !query || `${a.full_name} ${a.document_number} ${a.product_name}`
      .toLowerCase().includes(query.toLowerCase()))

  return (
    <div className="space-y-4">
      <PageHeader title="Solicitudes" subtitle="Solicitudes de préstamo recibidas" />
      <div className="flex flex-wrap items-center gap-3">
        <Input placeholder="Buscar por nombre, documento o producto…" value={q}
          onChange={(e) => setQ(e.target.value)} className="max-w-xs" />
        <Select value={status} onChange={(e) => setStatus(e.target.value)} className="w-44">
          <option value="">Todos los estados</option>
          <option value="pending">Pendiente</option>
          <option value="approved">Aprobada</option>
          <option value="rejected">Rechazada</option>
        </Select>
      </div>
      {error && <ErrorBox message={error} />}
      {loading ? <Spinner /> : rows.length === 0 ? <EmptyState>Sin solicitudes.</EmptyState> : (
        <Table headers={['Documento', 'Solicitante', 'Producto', 'Monto', 'Estado', 'Decisión']}>
          {rows.map((a) => <Row key={a.id} a={a} onChanged={reload} />)}
        </Table>
      )}
    </div>
  )
}

function Row({ a, onChanged }: { a: ApplicationOut; onChanged: () => void }) {
  const act = useAction()
  const [note, setNote] = useState('')
  return (
    <tr>
      <Td className="font-mono text-[13px]">{a.document_type === 'cedula' ? 'Cédula' : 'RNC'} {a.document_number}</Td>
      <Td>{a.full_name}</Td>
      <Td>{a.product_name}</Td>
      <Td num>{fmtMoney(a.amount)}</Td>
      <Td><Badge value={a.status} /></Td>
      <Td>
        {a.status === 'pending' ? (
          <div className="flex items-center gap-2">
            <Input value={note} onChange={(e) => setNote(e.target.value)}
              placeholder="Nota" className="w-32" />
            <Button busy={act.busy} onClick={() => act.run(async () => {
              await api<unknown>(`/api/applications/${a.id}/approve`,
                { method: 'POST', body: { notes: note.trim() || null } })
              onChanged()
            })}><IconCheck className="h-4 w-4" /></Button>
            <Button variant="danger" busy={act.busy} onClick={() => act.run(async () => {
              await api<unknown>(`/api/applications/${a.id}/reject`,
                { method: 'POST', body: { notes: note.trim() || null } })
              onChanged()
            })}><IconX className="h-4 w-4" /></Button>
            {act.error && <span className="text-xs text-danger">{act.error}</span>}
          </div>
        ) : (
          <span className="text-xs text-slate2">{a.decision_notes ?? shortId(a.loan_id)}</span>
        )}
      </Td>
    </tr>
  )
}

/** Formulario público de solicitud (/apply/:token) — sin sesión. */
export function PublicApply() {
  const { token = '' } = useParams()
  const act = useAction()
  const [done, setDone] = useState(false)
  const [form, setForm] = useState<PublicApplicationCreate>({
    document_type: 'cedula',
    document_number: '',
    first_name: '',
    last_name: '',
    name: '',
    phone: '',
    email: '',
    product_name: '',
    amount: '',
    interest_type: 'flat_init',
    rate_pct: '',
    rate_basis: 'annual',
    periodicity: 'monthly',
    installments: 12,
    method: 'french',
    notes: '',
  })

  const set = <K extends keyof PublicApplicationCreate>(k: K, v: PublicApplicationCreate[K]) =>
    setForm((f) => ({ ...f, [k]: v }))

  if (done) {
    return (
      <div className="mx-auto max-w-lg p-6">
        <Card>
          <div className="p-6 text-center">
            <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-emerald-50 text-mint">
              <IconCheck className="h-6 w-6" />
            </div>
            <h2 className="text-lg font-semibold text-navy">Solicitud enviada</h2>
            <p className="mt-1 text-sm text-slate2">
              Recibimos tu solicitud; el equipo comercial te contactará.
            </p>
          </div>
        </Card>
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-lg p-6">
      <Card>
        <div className="border-b border-slate-200 px-5 py-4">
          <h1 className="text-lg font-semibold text-navy">Solicitud de préstamo</h1>
          <p className="text-sm text-slate2">Complete sus datos; un asesor le contactará.</p>
        </div>
        <form className="space-y-4 p-5" onSubmit={(e) => {
          e.preventDefault()
          act.run(async () => {
            // Validación local del dinero: mismo patrón que el backend (evita 422).
            if (!isValidMoneyInput(form.amount.trim())) {
              throw new Error('Monto solicitado inválido: use un decimal positivo, p. ej. 50000.00')
            }
            if (!isValidMoneyInput(form.rate_pct.trim())) {
              throw new Error('Tasa % inválida: use un decimal, p. ej. 12 o 12.5')
            }
            await api<unknown>(`/api/public/applications/${encodeURIComponent(token)}`, {
              method: 'POST',
              body: {
                ...form,
                amount: form.amount.trim(),
                rate_pct: form.rate_pct.trim(),
                // EmailStr del backend rechaza cadena vacía: enviar null.
                email: form.email?.trim() || null,
              },
            })
            setDone(true)
          })
        }}>
          {act.error && <ErrorBox message={act.error} />}
          <Field label="Tipo de documento">
            <Select value={form.document_type}
              onChange={(e) => set('document_type', e.target.value as 'cedula' | 'rnc')}>
              <option value="cedula">Cédula</option>
              <option value="rnc">RNC (empresa)</option>
            </Select>
          </Field>
          <Field label="Número de documento" hint="Requerido">
            <Input required value={form.document_number}
              onChange={(e) => set('document_number', e.target.value)} />
          </Field>
          {form.document_type === 'cedula' ? (
            <div className="grid grid-cols-2 gap-3">
              <Field label="Nombre" hint="Requerido">
                <Input required value={form.first_name ?? ''}
                  onChange={(e) => set('first_name', e.target.value)} />
              </Field>
              <Field label="Apellido" hint="Requerido">
                <Input required value={form.last_name ?? ''}
                  onChange={(e) => set('last_name', e.target.value)} />
              </Field>
            </div>
          ) : (
            <Field label="Nombre comercial" hint="Requerido">
              <Input required value={form.name ?? ''}
                onChange={(e) => set('name', e.target.value)} />
            </Field>
          )}
          <div className="grid grid-cols-2 gap-3">
            <Field label="Teléfono">
              <Input value={form.phone ?? ''} onChange={(e) => set('phone', e.target.value)} />
            </Field>
            <Field label="Email">
              <Input type="email" value={form.email ?? ''} onChange={(e) => set('email', e.target.value)} />
            </Field>
          </div>
          <Field label="Producto solicitado" hint="Requerido">
            <Input required value={form.product_name}
              onChange={(e) => set('product_name', e.target.value)} />
          </Field>
          <Field label="Monto solicitado" hint="Formato decimal, p. ej. 50000.00">
            <Input required value={form.amount}
              onChange={(e) => set('amount', e.target.value)} />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Tasa %">
              <Input value={form.rate_pct} onChange={(e) => set('rate_pct', e.target.value)} />
            </Field>
            <Field label="Cuotas">
              <Input type="number" min={1} max={1200} value={form.installments}
                onChange={(e) => set('installments', Number(e.target.value) || 1)} />
            </Field>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Tipo de interés">
              <Select value={form.interest_type}
                onChange={(e) => set('interest_type', e.target.value)}>
                {INTEREST_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
              </Select>
            </Field>
            <Field label="Base de tasa">
              <Select value={form.rate_basis}
                onChange={(e) => set('rate_basis', e.target.value)}>
                {RATE_BASES.map((b) => <option key={b} value={b}>{b}</option>)}
              </Select>
            </Field>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Periodicidad">
              <Select value={form.periodicity}
                onChange={(e) => set('periodicity', e.target.value)}>
                {PERIODICITIES.map((p) => <option key={p} value={p}>{p}</option>)}
              </Select>
            </Field>
            <Field label="Método">
              <Select value={form.method}
                onChange={(e) => set('method', e.target.value)}>
                {METHODS.map((m) => <option key={m} value={m}>{m}</option>)}
              </Select>
            </Field>
          </div>
          <Field label="Notas">
            <Input value={form.notes ?? ''} onChange={(e) => set('notes', e.target.value)} />
          </Field>
          <Button type="submit" busy={act.busy} className="w-full">
            {act.busy ? 'Enviando…' : 'Enviar solicitud'}
          </Button>
        </form>
      </Card>
    </div>
  )
}