/**
 * Panel proveedor — Códigos de invitación (Fase 24): generación y revocación
 * de códigos para el auto-registro de clientes en el portal (:3001). Solo el
 * rol company_admin. El código es aleatorio (secrets.token_urlsafe en el
 * servidor): no es derivable ni enumerable; viaja tal cual a quien debe
 * registrarse.
 */
import { useState } from 'react'
import { api } from '../api/client'
import type { InviteCodeOut } from '../api/types'
import { useAction, useFetch } from '../hooks'
import { fmtDateTime, shortId } from '../format'
import {
  Badge, Button, Card, EmptyState, ErrorBox, Field, Input, OkBox,
  PageHeader, Table, Td, useConfirm,
} from '../components/ui'
import { IconTicket, IconPlus, IconTrash } from '../components/icons'

export default function InviteCodesPage() {
  const codes = useFetch<InviteCodeOut[]>('/api/invite-codes?limit=200')
  const act = useAction()
  const confirm = useConfirm()
  const [maxUses, setMaxUses] = useState(1)
  const [expiresAt, setExpiresAt] = useState('')
  const [lastCode, setLastCode] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)

  async function copyCode(code: string) {
    try {
      await navigator.clipboard?.writeText(code)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      /* clipboard bloqueado: el código sigue visible en la tabla */
    }
  }

  return (
    <div>
      <PageHeader
        title="Códigos de invitación"
        subtitle="Permiten el auto-registro de clientes en el portal (puerto 3001). Compártalos solo con quien deb registrarse."
        actions={
          <span className="text-sm text-slate2">
            {codes.data
              ? (codes.total !== null
                ? `${codes.data.length} de ${codes.total} código(s)`
                : `${codes.data.length} código(s)`)
              : 'Cargando…'}
          </span>
        }
      />

      {codes.error && <ErrorBox message={codes.error} />}
      {act.error && <ErrorBox message={act.error} />}

      <Card title={<span className="flex items-center gap-2"><IconTicket className="h-4 w-4" /> Generar código</span>}>
        <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => {
          e.preventDefault()
          act.run(async () => {
            const out = await api<InviteCodeOut>('/api/invite-codes', {
              method: 'POST',
              body: {
                max_uses: maxUses,
                // Fecha local → fin del día en UTC para que caduque al final del día.
                expires_at: expiresAt ? `${expiresAt}T23:59:59` : null,
              },
            })
            setLastCode(out.code)
            setMaxUses(1)
            setExpiresAt('')
            codes.reload()
          })
        }}>
          <Field label="Usos máximos" hint="1 a 100000">
            <Input type="number" min={1} max={100000} required value={maxUses}
              onChange={(e) => setMaxUses(Number(e.target.value) || 1)} className="w-32" />
          </Field>
          <Field label="Caduca el" hint="Opcional (fecha futura)">
            <Input type="date" value={expiresAt}
              onChange={(e) => setExpiresAt(e.target.value)} className="w-44" />
          </Field>
          <Button type="submit" busy={act.busy}>
            <IconPlus className="h-4 w-4" /> Generar
          </Button>
        </form>
        {lastCode && (
          <OkBox message={`Código generado: ${lastCode}`} />
        )}
      </Card>

      <div className="mt-4">
        {codes.data && codes.data.length === 0 && (
          <EmptyState>Aún no hay códigos de invitación. Genere uno para habilitar el auto-registro en el portal.</EmptyState>
        )}
        {codes.data && codes.data.length > 0 && (
          <Table headers={['Código', 'Usos', 'Caduca', 'Creado', 'Estado', '']}>
            {codes.data.map((c) => (
              <tr key={c.id} className="hover:bg-paper/60">
                <Td className="font-mono text-[13px]">
                  <button
                    type="button"
                    className="text-left hover:text-brand"
                    title="Copiar código"
                    onClick={() => void copyCode(c.code)}
                  >
                    {c.code}
                  </button>
                </Td>
                <Td num>{c.uses} / {c.max_uses}</Td>
                <Td>{c.expires_at ? fmtDateTime(c.expires_at) : '—'}</Td>
                <Td>{fmtDateTime(c.created_at)}</Td>
                <Td>
                  <Badge value={c.is_active ? 'active' : 'revoked'} />
                </Td>
                <Td>
                  {c.is_active && (
                    <Button
                      variant="danger"
                      onClick={() => confirm.ask({
                        title: 'Revocar código',
                        message: `¿Revocar el código ${shortId(c.id)}? Los registros posteriores con este código fallarán.`,
                        confirmLabel: 'Revocar',
                        danger: true,
                        onConfirm: async () => {
                          await api<InviteCodeOut>(`/api/invite-codes/${encodeURIComponent(c.id)}/revoke`, { method: 'POST' })
                          codes.reload()
                        },
                      })}
                    >
                      <IconTrash className="h-4 w-4" /> Revocar
                    </Button>
                  )}
                </Td>
              </tr>
            ))}
          </Table>
        )}
      </div>

      {confirm.dialog}
      {copied && (
        <span className="sr-only" role="status">Código copiado</span>
      )}
    </div>
  )
}