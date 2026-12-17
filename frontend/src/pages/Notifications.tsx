/**
 * Notificaciones: buzón personal. Al hacer clic se marca leída y navega a la
 * sección relacionada (mapeo entity→ruta); botón para marcar todas.
 * El contador de no leídas se refresca con cada acción.
 */
import { useNavigate } from 'react-router-dom'
import { useState } from 'react'
import { api } from '../api/client'
import type { NotificationOut, UnreadCountOut } from '../api/types'
import { useAction, useFetch } from '../hooks'
import { fmtDateTime } from '../format'
import { Button, EmptyState, ErrorBox, enumLabel } from '../components/ui'
import { IconCheck } from '../components/icons'

/** Rutas destino por entidad de la notificación. Si no hay mapeo, no navega. */
const ENTITY_ROUTES: Record<string, (entityId: string | null) => string> = {
  account: () => '/accounting',
  client: () => '/clients',
  collateral: () => '/loans',
  collection_case: () => '/collections',
  company: () => '/settings',
  investment: () => '/investments',
  journal_entry: () => '/accounting',
  loan: (id) => `/loans/${id ?? ''}`,
  loan_application: () => '/applications',
  payment: () => '/loans',
  user: () => '/users',
}

/** Etiquetas legibles en español para los `kind` que emite el backend. */
const KIND_LABELS: Record<string, string> = {
  'application.submitted': 'Solicitud de crédito',
  'collection.case_opened': 'Caso de cobro abierto',
  'investment.withdrawn': 'Retiro de inversión',
  'loan.approved': 'Préstamo aprobado',
  'loan.restructured': 'Préstamo reestructurado',
  'loan.settled': 'Préstamo liquidado',
  'payment.registered': 'Pago registrado',
}

export default function NotificationsPage() {
  const navigate = useNavigate()
  const [unreadOnly, setUnreadOnly] = useState(false)
  const list = useFetch<NotificationOut[]>(
    unreadOnly ? '/api/notifications?unread=true&limit=200' : '/api/notifications?limit=200',
  )
  const unread = useFetch<UnreadCountOut>('/api/notifications/unread-count')
  const action = useAction()

  /** Marca leída (si aplica) y navega a la sección relacionada. */
  async function open(n: NotificationOut) {
    if (!n.read_at) {
      try {
        await api(`/api/notifications/${n.id}/read`, { method: 'POST' })
        list.reload()
        unread.reload()
      } catch {
        // Si falla el marcado, navegación continua: el dato es secundario.
      }
    }
    const route = n.entity ? ENTITY_ROUTES[n.entity] : undefined
    if (route) navigate(route(n.entity_id))
  }

  async function markAll() {
    await action.run(async () => {
      await api('/api/notifications/read-all', { method: 'POST' })
      list.reload()
      unread.reload()
      return 'Todas marcadas como leídas'
    })
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-lg font-semibold text-navy dark:text-slate-100">
          Notificaciones
          {unread.data && unread.data.unread > 0 && (
            <span className="ml-2 rounded-full bg-danger px-2 py-0.5 text-xs font-medium text-white">
              {unread.data.unread} sin leer
            </span>
          )}
        </h1>
        <div className="flex gap-2">
          <label className="flex items-center gap-2 text-sm text-ink dark:text-slate-300">
            <input type="checkbox" checked={unreadOnly}
              onChange={(e) => setUnreadOnly(e.target.checked)} />
            Solo no leídas
          </label>
          <Button variant="secondary" busy={action.busy} onClick={markAll}
            disabled={!unread.data || unread.data.unread === 0}>
            <IconCheck className="mr-1 inline h-4 w-4" /> Marcar todas
          </Button>
        </div>
      </div>

      {action.ok && (
        <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300">{action.ok}</p>
      )}
      {list.error && <ErrorBox message={list.error} />}
      {list.loading && <p className="text-sm text-slate2">Cargando…</p>}
      {list.data && list.data.length === 0 && (
        <EmptyState>Sin notificaciones</EmptyState>
      )}
      {list.data && list.data.length > 0 && (
        <ul className="space-y-2">
          {list.data.map((n) => (
            <li key={n.id}>
              <button
                onClick={() => open(n)}
                className={`w-full rounded-xl border p-3 text-left transition ${
                  n.read_at
                    ? 'border-slate-200 bg-white opacity-70 hover:opacity-100 dark:border-slate-700 dark:bg-slate-800'
                    : 'border-brand/30 bg-blue-50 hover:border-brand dark:border-brand/40 dark:bg-slate-800'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium text-navy dark:text-slate-100">{n.title}</span>
                  <span className="shrink-0 text-xs text-slate2">{fmtDateTime(n.created_at)}</span>
                </div>
                <p className="mt-1 text-sm text-ink dark:text-slate-300">{n.body}</p>
                <p className="mt-1 text-xs text-slate2">
                  {KIND_LABELS[n.kind] ?? enumLabel(n.kind)}
                  {n.entity && <> · {enumLabel(n.entity)}{n.entity_id ? ` ${n.entity_id.slice(0, 8)}` : ''}</>}
                </p>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}