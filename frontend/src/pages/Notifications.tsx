/**
 * Notificaciones: buzón personal. Marca leída al hacer clic; botón para
 * marcar todas. El contador de no leídas se refresca con cada acción.
 */
import { useState } from 'react'
import { api } from '../api/client'
import type { NotificationOut, UnreadCountOut } from '../api/types'
import { useAction, useFetch } from '../hooks'
import { fmtDateTime } from '../format'
import { Button, EmptyState, ErrorBox } from '../components/ui'
import { IconCheck } from '../components/icons'

export default function NotificationsPage() {
  const [unreadOnly, setUnreadOnly] = useState(false)
  const list = useFetch<NotificationOut[]>(
    unreadOnly ? '/api/notifications?unread=true&limit=200' : '/api/notifications?limit=200',
  )
  const unread = useFetch<UnreadCountOut>('/api/notifications/unread-count')
  const action = useAction()

  async function markRead(n: NotificationOut) {
    if (n.read_at) return
    await api(`/api/notifications/${n.id}/read`, { method: 'POST' })
    list.reload()
    unread.reload()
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
        <h1 className="text-lg font-semibold text-navy">
          Notificaciones
          {unread.data && unread.data.unread > 0 && (
            <span className="ml-2 rounded-full bg-danger px-2 py-0.5 text-xs font-medium text-white">
              {unread.data.unread} sin leer
            </span>
          )}
        </h1>
        <div className="flex gap-2">
          <label className="flex items-center gap-2 text-sm text-ink">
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
        <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700">{action.ok}</p>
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
                onClick={() => markRead(n)}
                className={`w-full rounded-xl border p-3 text-left transition ${
                  n.read_at
                    ? 'border-slate-200 bg-white opacity-70'
                    : 'border-brand/30 bg-blue-50 hover:border-brand'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium text-navy">{n.title}</span>
                  <span className="shrink-0 text-xs text-slate2">{fmtDateTime(n.created_at)}</span>
                </div>
                <p className="mt-1 text-sm text-ink">{n.body}</p>
                <p className="mt-1 text-xs text-slate2">
                  {n.kind}
                  {n.entity && <> · {n.entity}{n.entity_id ? ` ${n.entity_id.slice(0, 8)}` : ''}</>}
                </p>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}