/**
 * Administración de usuarios de la empresa: listado, alta y cambios de
 * estado/rol. El PATCH usa query params (active/role), no body.
 * El backend rechaza crear un superadmin y degradar al último admin activo.
 */
import { useState } from 'react'
import { api } from '../api/client'
import type { UserOut } from '../api/types'
import { useAction, useFetch } from '../hooks'
import { useAuth as useAuthCtx } from '../auth/AuthContext'
import {
  Badge, Button, EmptyState, ErrorBox, Field, Input, Modal, Select, Table, Td,
} from '../components/ui'
import { IconPlus } from '../components/icons'

const ROLES = [
  'company_admin', 'manager', 'credit_officer', 'cashier',
  'collector', 'accountant', 'auditor', 'client', 'investor',
] as const

export default function UsersPage() {
  const { user: me } = useAuthCtx()
  const list = useFetch<UserOut[]>('/api/users')
  const [createOpen, setCreateOpen] = useState(false)
  const [rowError, setRowError] = useState<string | null>(null)

  async function setActive(u: UserOut, active: boolean) {
    setRowError(null)
    try {
      await api(`/api/users/${u.id}?active=${active}`, { method: 'PATCH' })
      list.reload()
    } catch (e) {
      setRowError(e instanceof Error ? e.message : String(e))
    }
  }

  async function setRole(u: UserOut, role: string) {
    setRowError(null)
    try {
      await api(`/api/users/${u.id}?role=${encodeURIComponent(role)}`, { method: 'PATCH' })
      list.reload()
    } catch (e) {
      setRowError(e instanceof Error ? e.message : String(e))
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-lg font-semibold text-navy">Usuarios</h1>
        <Button onClick={() => setCreateOpen(true)}>
          <IconPlus className="mr-1 inline h-4 w-4" /> Nuevo usuario
        </Button>
      </div>

      {rowError && <ErrorBox message={rowError} />}
      {list.error && <ErrorBox message={list.error} />}
      {list.loading && <p className="text-sm text-slate2">Cargando…</p>}
      {list.data && list.data.length === 0 && (
        <EmptyState>Sin usuarios</EmptyState>
      )}
      {list.data && list.data.length > 0 && (
        <Table headers={['Correo', 'Nombre', 'Rol', '2FA', 'Estado', 'Acciones']}>
          {list.data.map((u) => {
            const isSelf = me?.id === u.id
            return (
              <tr key={u.id} className="border-t border-slate-50 hover:bg-paper">
                <Td>{u.email}{isSelf && <span className="ml-1 text-xs text-slate2">(tú)</span>}</Td>
                <Td>{u.full_name}</Td>
                <Td>
                  <Select className="w-40" value={u.role} disabled={isSelf}
                    onChange={(e) => setRole(u, e.target.value)}>
                    {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
                  </Select>
                </Td>
                <Td>
                  <Badge value={u.totp_enabled ? 'active' : 'cancelled'} />
                </Td>
                <Td>
                  <Badge value={u.is_active ? 'active' : 'suspended'} />
                </Td>
                <Td>
                  {!isSelf && (
                    <Button variant={u.is_active ? 'danger' : 'success'}
                      onClick={() => setActive(u, !u.is_active)}>
                      {u.is_active ? 'Desactivar' : 'Activar'}
                    </Button>
                  )}
                </Td>
              </tr>
            )
          })}
        </Table>
      )}

      {createOpen && (
        <CreateModal onClose={() => setCreateOpen(false)}
          onDone={() => { setCreateOpen(false); list.reload() }} />
      )}
    </div>
  )
}

function CreateModal({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const action = useAction()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [fullName, setFullName] = useState('')
  const [role, setRole] = useState<string>('credit_officer')

  async function submit() {
    if (password.length < 8) { action.reset(); return }
    if (fullName.trim().length < 2) { action.reset(); return }
    await action.run(async () => {
      await api('/api/users', {
        method: 'POST',
        body: {
          email: email.trim(),
          password,
          full_name: fullName.trim(),
          role,
        },
      })
      onDone()
    })
  }

  return (
    <Modal title="Nuevo usuario" onClose={onClose}>
      <div className="space-y-3">
        {action.error && <ErrorBox message={action.error} />}
        <Field label="Correo" hint="Será el usuario de inicio de sesión.">
          <Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
        <Field label="Contraseña" hint="Mínimo 8 caracteres.">
          <Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </Field>
        <Field label="Nombre completo">
          <Input value={fullName} onChange={(e) => setFullName(e.target.value)} />
        </Field>
        <Field label="Rol" hint="company_admin puede delegar; el backend impide dejar la empresa sin admin activo.">
          <Select value={role} onChange={(e) => setRole(e.target.value)}>
            {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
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