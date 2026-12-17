/**
 * Auditoría: logs de la empresa con filtros (actor, entidad, acción, fechas).
 * El backend fuerza company_id propio para no-superadmin; el filtro de
 * compañía solo aplica si el usuario es superadmin global.
 */
import { useEffect, useState } from 'react'
import { useFetch } from '../hooks'
import { fmtDateTime, shortId } from '../format'
import { EmptyState, ErrorBox, Field, Input, Table, Td } from '../components/ui'
import { IconSearch } from '../components/icons'

interface Filters {
  q: string
  entity: string
  action: string
  dateFrom: string
  dateTo: string
}

const EMPTY: Filters = { q: '', entity: '', action: '', dateFrom: '', dateTo: '' }

export default function AuditPage() {
  const [filters, setFilters] = useState<Filters>(EMPTY)
  const [debounced, setDebounced] = useState(EMPTY)

  // Debounce 250ms sobre los filtros de texto.
  useEffect(() => {
    const t = setTimeout(() => setDebounced(filters), 250)
    return () => clearTimeout(t)
  }, [filters])

  const qs = new URLSearchParams()
  if (debounced.q) qs.set('q', debounced.q)
  if (debounced.entity) qs.set('entity', debounced.entity)
  if (debounced.action) qs.set('action', debounced.action)
  if (debounced.dateFrom) qs.set('date_from', debounced.dateFrom)
  if (debounced.dateTo) qs.set('date_to', debounced.dateTo)
  qs.set('limit', '200')

  const logs = useFetch<{ items?: unknown } | unknown[]>(
    `/api/audit/logs?${qs.toString()}`,
  )

  // El backend devuelve lista plana de AuditLogOut.
  const rows = Array.isArray(logs.data) ? logs.data : []

  function set<K extends keyof Filters>(key: K, value: string) {
    setFilters((f) => ({ ...f, [key]: value }))
  }

  return (
    <div className="space-y-4">
      <h1 className="text-lg font-semibold text-navy">Auditoría</h1>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <Field label="Buscar (acción/entidad)">
          <Input value={filters.q} onChange={(e) => set('q', e.target.value)}
            placeholder="p. ej. loan.approved" />
        </Field>
        <Field label="Entidad">
          <Input value={filters.entity} onChange={(e) => set('entity', e.target.value)}
            placeholder="loan" />
        </Field>
        <Field label="Acción">
          <Input value={filters.action} onChange={(e) => set('action', e.target.value)}
            placeholder="loan.created" />
        </Field>
        <Field label="Desde">
          <Input type="date" value={filters.dateFrom}
            onChange={(e) => set('dateFrom', e.target.value)} />
        </Field>
        <Field label="Hasta">
          <Input type="date" value={filters.dateTo}
            onChange={(e) => set('dateTo', e.target.value)} />
        </Field>
      </div>

      {logs.error && <ErrorBox message={logs.error} />}
      {logs.loading && <p className="text-sm text-slate2">Cargando…</p>}
      {logs.data && rows.length === 0 && (
        <EmptyState>
          <span className="inline-flex items-center gap-1">
            <IconSearch className="h-4 w-4" /> Sin registros para estos filtros
          </span>
        </EmptyState>
      )}
      {rows.length > 0 && (
        <Table headers={['Fecha', 'Actor', 'Acción', 'Entidad', 'ID', 'Detalle', 'IP']}>
          {rows.map((r) => {
            const log = r as import('../api/types').AuditLogOut
            return (
              <tr key={log.id} className="border-t border-slate-50 hover:bg-paper">
                <Td>{fmtDateTime(log.created_at)}</Td>
                <Td>{log.actor_email ?? '—'}</Td>
                <Td className="font-mono text-[12px]">{log.action}</Td>
                <Td>{log.entity ?? '—'}</Td>
                <Td className="font-mono text-[12px]">{log.entity_id ? shortId(log.entity_id) : '—'}</Td>
                <Td>{log.detail ?? ''}</Td>
                <Td className="font-mono text-[12px]">{log.ip_address ?? '—'}</Td>
              </tr>
            )
          })}
        </Table>
      )}
    </div>
  )
}