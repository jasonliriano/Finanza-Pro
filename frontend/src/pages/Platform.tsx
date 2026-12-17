/**
 * Panel de plataforma (solo superadmin): métricas globales, empresas
 * (alta y cambio de estado) y visión global de usuarios. El prefijo del
 * router es /api/superadmin.
 */
import { useState } from 'react'
import { api } from '../api/client'
import type { CompanyOut, PlatformMetrics, SuperUserOut, TokenPair } from '../api/types'
import { useAction, useFetch } from '../hooks'
import { shortId } from '../format'
import {
  Badge, Button, EmptyState, ErrorBox, Field, Input, Modal, Select, Table, Td,
  enumLabel, useConfirm,
} from '../components/ui'
import { IconPlus } from '../components/icons'
import { beginImpersonation } from '../auth/impersonation'
import { purgeApiCache } from '../pwa'

const COMPANY_STATUSES = ['active', 'suspended', 'closed'] as const

export default function PlatformPage() {
  const metrics = useFetch<PlatformMetrics>('/api/superadmin/metrics')
  const companies = useFetch<CompanyOut[]>('/api/superadmin/companies')
  const [companyFilter, setCompanyFilter] = useState('')
  const [createOpen, setCreateOpen] = useState(false)
  const [statusError, setStatusError] = useState<string | null>(null)
  const confirm = useConfirm()

  const users = useFetch<SuperUserOut[]>(
    companyFilter ? `/api/superadmin/users?company_id=${companyFilter}` : '/api/superadmin/users',
  )

  async function setStatus(c: CompanyOut, status: string) {
    setStatusError(null)
    try {
      await api(`/api/superadmin/companies/${c.id}/status`, {
        method: 'PATCH',
        body: { status },
      })
      companies.reload()
      metrics.reload()
    } catch (e) {
      setStatusError(e instanceof Error ? e.message : String(e))
    }
  }

  // Fase 28: el superadmin abre el panel de una empresa como company_admin.
  // Los tokens propios se respaldan en localStorage (beginImpersonation) y
  // la app se recarga para que AuthContext re-resuelva la identidad
  // transitoria; el banner de Layout.tsx ofrece salir.
  function impersonate(c: CompanyOut) {
    confirm.ask({
      title: 'Suplantar empresa',
      message: `Verás el panel de "${c.name}" como administrador de esa empresa: los cambios que realices afectan sus datos reales. ¿Continuar?`,
      confirmLabel: 'Suplantar',
      onConfirm: async () => {
        try {
          const pair = await api<TokenPair>('/api/superadmin/impersonate', {
            method: 'POST',
            body: { company_id: c.id },
          })
          purgeApiCache()
          beginImpersonation(
            { id: c.id, name: c.name },
            { access_token: pair.access_token, refresh_token: pair.refresh_token },
          )
          window.location.href = '/'
        } catch (e) {
          setStatusError(e instanceof Error ? e.message : String(e))
        }
      },
    })
  }

  return (
    <div className="space-y-4">
      <h1 className="text-lg font-semibold text-navy">Plataforma</h1>

      {metrics.error && <ErrorBox message={metrics.error} />}
      {metrics.data && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Kpi label="Empresas" value={String(metrics.data.companies_total)} />
          <Kpi label="Empresas activas" value={String(metrics.data.companies_by_status?.active ?? 0)} />
          <Kpi label="Usuarios" value={String(metrics.data.users_total)} />
          <Kpi label="Usuarios activos" value={String(metrics.data.users_active)} />
          <Kpi label="Préstamos" value={String(metrics.data.loans_total)} />
          <Kpi label="Préstamos activos" value={String(metrics.data.loans_by_status?.active ?? 0)} />
          <Kpi label="En mora" value={String(metrics.data.loans_by_status?.overdue ?? 0)} />
          <Kpi label="Pagados" value={String(metrics.data.loans_by_status?.paid_off ?? 0)} />
        </div>
      )}

      {statusError && <ErrorBox message={statusError} />}

      <div className="rounded-xl border border-slate-200 bg-white">
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
          <h2 className="text-sm font-semibold text-navy">Empresas</h2>
          <Button onClick={() => setCreateOpen(true)}>
            <IconPlus className="mr-1 inline h-4 w-4" /> Nueva empresa
          </Button>
        </div>
        {companies.loading && <p className="p-4 text-sm text-slate2">Cargando…</p>}
        {companies.error && <ErrorBox message={companies.error} />}
        {companies.data && companies.data.length === 0 && (
          <EmptyState>Sin empresas registradas</EmptyState>
        )}
        {companies.data && companies.data.length > 0 && (
          <Table headers={['ID', 'Nombre', 'RNC', 'Moneda', 'Estado', 'Acciones']}>
            {companies.data.map((c) => (
              <tr key={c.id} className="border-t border-slate-50 hover:bg-paper">
                <Td className="font-mono text-[12px]">{shortId(c.id)}</Td>
                <Td>{c.name}</Td>
                <Td>{c.rnc ?? '—'}</Td>
                <Td>{c.currency}</Td>
                <Td><Badge value={c.status} /></Td>
                <Td>
                  <div className="flex items-center gap-2">
                    <Select className="w-36" value={c.status}
                      onChange={(e) => setStatus(c, e.target.value)}>
                      {COMPANY_STATUSES.map((s) => <option key={s} value={s}>{enumLabel(s)}</option>)}
                    </Select>
                    {/* Fase 28: suplantación — solo empresas activas. */}
                    <Button variant="secondary" disabled={c.status !== 'active'}
                      title={c.status !== 'active'
                        ? 'La empresa debe estar activa para abrir su panel'
                        : 'Abrir el panel de esta empresa como administrador'}
                      onClick={() => impersonate(c)}>
                      Abrir panel
                    </Button>
                  </div>
                </Td>
              </tr>
            ))}
          </Table>
        )}
      </div>

      <div className="rounded-xl border border-slate-200 bg-white">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3">
          <h2 className="text-sm font-semibold text-navy">Usuarios (global)</h2>
          <Select className="w-64" value={companyFilter}
            onChange={(e) => setCompanyFilter(e.target.value)}>
            <option value="">(todas las empresas)</option>
            {companies.data?.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </Select>
        </div>
        {users.loading && <p className="p-4 text-sm text-slate2">Cargando…</p>}
        {users.error && <ErrorBox message={users.error} />}
        {users.data && users.data.length === 0 && (
          <EmptyState>Sin usuarios</EmptyState>
        )}
        {users.data && users.data.length > 0 && (
          <Table headers={['Correo', 'Nombre', 'Empresa', 'Rol', 'Activo', '2FA']}>
            {users.data.map((u) => (
              <tr key={u.id} className="border-t border-slate-50 hover:bg-paper">
                <Td>{u.email}</Td>
                <Td>{u.full_name}</Td>
                <Td>{u.company_name ?? <span className="text-slate2">global</span>}</Td>
                <Td>{enumLabel(u.role)}</Td>
                <Td>{u.is_active ? 'Sí' : 'No'}</Td>
                <Td>{u.totp_enabled ? 'Sí' : 'No'}</Td>
              </tr>
            ))}
          </Table>
        )}
      </div>

      {createOpen && (
        <CompanyModal onClose={() => setCreateOpen(false)}
          onDone={() => { setCreateOpen(false); companies.reload(); metrics.reload() }} />
      )}
      {confirm.dialog}
    </div>
  )
}

function Kpi({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-3">
      <p className="text-xs text-slate2">{label}</p>
      <p className="mt-1 text-sm font-semibold text-navy">{value}</p>
    </div>
  )
}

function CompanyModal({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const action = useAction()
  const [name, setName] = useState('')
  const [rnc, setRnc] = useState('')
  const [currency, setCurrency] = useState('DOP')
  const [adminEmail, setAdminEmail] = useState('')
  const [adminPassword, setAdminPassword] = useState('')
  const [adminFullName, setAdminFullName] = useState('')

  async function submit() {
    if (adminPassword.length < 8) { action.reset(); return }
    if (name.trim().length < 2) { action.reset(); return }
    if (adminFullName.trim().length < 2) { action.reset(); return }
    await action.run(async () => {
      await api('/api/superadmin/companies', {
        method: 'POST',
        body: {
          name: name.trim(),
          rnc: rnc.trim() || null,
          currency: currency.trim().toUpperCase(),
          admin_email: adminEmail.trim(),
          admin_password: adminPassword,
          admin_full_name: adminFullName.trim(),
        },
      })
      onDone()
    })
  }

  return (
    <Modal title="Nueva empresa" onClose={onClose}>
      <div className="space-y-3">
        {action.error && <ErrorBox message={action.error} />}
        <Field label="Nombre">
          <Input value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="RNC" hint="Opcional.">
            <Input value={rnc} onChange={(e) => setRnc(e.target.value)} />
          </Field>
          <Field label="Moneda" hint="ISO 4217, 3 letras mayúsculas.">
            <Input value={currency} maxLength={3}
              onChange={(e) => setCurrency(e.target.value.toUpperCase())} />
          </Field>
        </div>
        <Field label="Correo del administrador">
          <Input type="email" value={adminEmail} onChange={(e) => setAdminEmail(e.target.value)} />
        </Field>
        <Field label="Contraseña del administrador" hint="Mínimo 8 caracteres.">
          <Input type="password" value={adminPassword}
            onChange={(e) => setAdminPassword(e.target.value)} />
        </Field>
        <Field label="Nombre del administrador">
          <Input value={adminFullName} onChange={(e) => setAdminFullName(e.target.value)} />
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button busy={action.busy} onClick={submit}>Crear empresa</Button>
        </div>
      </div>
    </Modal>
  )
}