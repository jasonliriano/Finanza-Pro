/**
 * Clientes: búsqueda (q), listado con inactivos opcionales, alta y edición.
 * Identidad fiscal RD: cédula requiere nombre+apellido; RNC requiere razón
 * social (reglas aplicadas también por el backend).
 */
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import type { ClientOut } from '../api/types'
import { useAction, useFetch } from '../hooks'
import { useAuth as useAuthCtx } from '../auth/AuthContext'
import { fmtDate, shortId } from '../format'
import {
  Badge, Button, DigitsInput, EmptyState, ErrorBox, Field, Input, Modal, OkBox, PageHeader,
  PhoneInput, Select, Table, Td, useConfirm,
} from '../components/ui'
import { IconPencil, IconPlus, IconSearch, IconTrash } from '../components/icons'

interface ClientForm {
  document_type: 'cedula' | 'rnc'
  document_number: string
  first_name: string
  last_name: string
  name: string
  phone: string
}

const emptyForm: ClientForm = {
  document_type: 'cedula', document_number: '', first_name: '', last_name: '',
  name: '', phone: '',
}

export default function ClientsPage() {
  const { can } = useAuthCtx()
  const [q, setQ] = useState('')
  const [debouncedQ, setDebouncedQ] = useState('')
  const [includeInactive, setIncludeInactive] = useState(false)
  const [editing, setEditing] = useState<ClientOut | null>(null)
  const [creating, setCreating] = useState(false)
  const [form, setForm] = useState<ClientForm>(emptyForm)
  const action = useAction()
  const confirm = useConfirm()
  const clients = useFetch<ClientOut[]>(
    `/api/clients?q=${encodeURIComponent(debouncedQ)}&include_inactive=${includeInactive}`,
  )

  // Búsqueda con pequeño debounce para no martillar la API.
  useEffect(() => {
    const t = setTimeout(() => setDebouncedQ(q), 250)
    return () => clearTimeout(t)
  }, [q])

  const canWrite = can('client_write')

  function openCreate() {
    setForm(emptyForm)
    action.reset()
    setCreating(true)
    setEditing(null)
  }

  function openEdit(c: ClientOut) {
    setForm({
      document_type: c.document_type,
      document_number: c.document_number,
      first_name: c.first_name ?? '',
      last_name: c.last_name ?? '',
      name: c.name ?? '',
      phone: c.phone ?? '',
    })
    action.reset()
    setEditing(c)
    setCreating(false)
  }

  async function submit() {
    let ok = false
    await action.run(async () => {
      const body = {
        document_type: form.document_type,
        document_number: form.document_number.trim(),
        first_name: form.first_name.trim() || null,
        last_name: form.last_name.trim() || null,
        name: form.name.trim() || null,
        phone: form.phone.trim() || null,
      }
      if (editing) {
        await api(`/api/clients/${editing.id}`, { method: 'PATCH', body: {
          first_name: body.first_name, last_name: body.last_name,
          name: body.name, phone: body.phone,
        } })
        ok = true
        return 'Cliente actualizado'
      }
      await api('/api/clients', { method: 'POST', body })
      ok = true
      return 'Cliente creado'
    })
    if (ok) {
      setCreating(false)
      setEditing(null)
      clients.reload()
    }
  }

  function deactivate(c: ClientOut) {
    confirm.ask({
      title: 'Desactivar cliente',
      message: `¿Desactivar al cliente ${c.full_name}? Podrá reactivarse desde el listado con "Incluir inactivos".`,
      confirmLabel: 'Desactivar',
      danger: true,
      onConfirm: async () => {
        await api(`/api/clients/${c.id}`, { method: 'DELETE' })
        clients.reload()
      },
    })
  }

  const showModal = creating || editing !== null

  return (
    <div>
      <PageHeader
        title="Clientes"
        subtitle={clients.data
          ? (clients.total !== null
            ? `${clients.data.length} de ${clients.total} cliente(s)`
            : `${clients.data.length} resultado(s)`)
          : undefined}
        actions={canWrite && (
          <Button onClick={openCreate}><IconPlus className="h-4 w-4" /> Nuevo cliente</Button>
        )}
      />

      <div className="mb-4 flex flex-wrap items-center gap-3">
        <div className="relative">
          <IconSearch className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate2" />
          <Input
            value={q} onChange={(e) => setQ(e.target.value)}
            placeholder="Buscar por nombre, cédula o RNC…"
            className="w-72 pl-9"
          />
        </div>
        <label className="flex items-center gap-2 text-sm text-slate2">
          <input
            type="checkbox" checked={includeInactive}
            onChange={(e) => setIncludeInactive(e.target.checked)}
            className="rounded border-slate-300"
          />
          Incluir inactivos
        </label>
      </div>

      {clients.error && <ErrorBox message={clients.error} />}
      {clients.loading && !clients.data && <p className="text-sm text-slate2">Cargando…</p>}

      {clients.data && clients.data.length === 0 && (
        <EmptyState>No hay clientes que coincidan.</EmptyState>
      )}

      {clients.data && clients.data.length > 0 && (
        <Table headers={['Documento', 'Nombre', 'Teléfono', 'Estado', 'Alta', 'Acciones']}>
          {clients.data.map((c) => (
            <tr key={c.id} className="hover:bg-paper/60">
              <Td>
                <span className="font-medium">{c.document_type === 'cedula' ? 'Cédula' : 'RNC'}</span>
                {' '}<span className="font-mono text-[13px]">{c.document_number}</span>
              </Td>
              <Td>
                <Link to={`/loans?client_id=${c.id}`} className="text-brand hover:underline">
                  {c.full_name}
                </Link>
              </Td>
              <Td>{c.phone ?? '—'}</Td>
              <Td>{c.active ? <Badge value="active" /> : <Badge value="closed" />}</Td>
              <Td>{fmtDate(c.created_at)}</Td>
              <Td>
                <div className="flex gap-1">
                  {canWrite && c.active && (
                    <>
                      <button onClick={() => openEdit(c)} className="rounded p-1.5 text-slate2 hover:bg-paper hover:text-brand" title="Editar">
                        <IconPencil className="h-4 w-4" />
                      </button>
                      <button onClick={() => deactivate(c)} className="rounded p-1.5 text-slate2 hover:bg-paper hover:text-danger" title="Desactivar">
                        <IconTrash className="h-4 w-4" />
                      </button>
                    </>
                  )}
                </div>
              </Td>
            </tr>
          ))}
        </Table>
      )}

      {showModal && (
        <Modal
          title={editing ? `Editar cliente ${shortId(editing.id)}` : 'Nuevo cliente'}
          onClose={() => { setCreating(false); setEditing(null) }}
        >
          <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void submit() }}>
            <ErrorBox message={action.error} />
            <OkBox message={action.ok} />
            <div className="grid grid-cols-2 gap-3">
              <Field label="Tipo de documento">
                <Select
                  value={form.document_type}
                  onChange={(e) => setForm({ ...form, document_type: e.target.value as 'cedula' | 'rnc' })}
                  disabled={editing !== null}
                >
                  <option value="cedula">Cédula</option>
                  <option value="rnc">RNC (jurídica)</option>
                </Select>
              </Field>
              <Field label="Número de documento" hint="Solo dígitos">
                <DigitsInput
                  required maxLength={40} value={form.document_number}
                  onChange={(e) => setForm({ ...form, document_number: e.target.value })}
                  disabled={editing !== null}
                />
              </Field>
            </div>
            {form.document_type === 'cedula' ? (
              <div className="grid grid-cols-2 gap-3">
                <Field label="Nombre">
                  <Input
                    required value={form.first_name}
                    onChange={(e) => setForm({ ...form, first_name: e.target.value })}
                  />
                </Field>
                <Field label="Apellido">
                  <Input
                    required value={form.last_name}
                    onChange={(e) => setForm({ ...form, last_name: e.target.value })}
                  />
                </Field>
              </div>
            ) : (
              <Field label="Razón social">
                <Input
                  required value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                />
              </Field>
            )}
            <Field label="Teléfono">
              <PhoneInput value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} />
            </Field>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="secondary" onClick={() => { setCreating(false); setEditing(null) }}>
                Cancelar
              </Button>
              <Button type="submit" busy={action.busy}>Guardar</Button>
            </div>
          </form>
        </Modal>
      )}
      {confirm.dialog}
    </div>
  )
}