/**
 * Mi cuenta: cambio de contraseña (revoca todos los refresh tokens → obliga
 * a re-iniciar sesión) y alta de 2FA TOTP en dos pasos:
 *   1) POST /api/auth/2fa/enable/start {password} → {secret, provisioning_uri}
 *   2) POST /api/auth/2fa/enable/confirm {password, totp_code} → 204
 */
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import type { TwoFactorSetup } from '../api/types'
import { useAction } from '../hooks'
import { useAuth as useAuthCtx } from '../auth/AuthContext'
import { Button, Card, ErrorBox, Field, Input, OkBox } from '../components/ui'
import { IconCopy, IconLock, IconShield } from '../components/icons'

export default function SettingsPage() {
  const { user, logout } = useAuthCtx()
  const navigate = useNavigate()

  return (
    <div className="space-y-4">
      <h1 className="text-lg font-semibold text-navy">Mi cuenta</h1>

      <Card>
        <div className="p-4">
          <h2 className="mb-1 flex items-center gap-2 text-sm font-semibold text-navy">
            <IconLock className="h-4 w-4" />Cambiar contraseña
          </h2>
          <p className="mb-3 text-xs text-slate2">
            Al cambiarla se revocan todas las sesiones activas (refresh tokens);
            deberá iniciar sesión de nuevo.
          </p>
          <PasswordChangeForm onChanged={async () => {
            await logout()
            navigate('/login', { replace: true })
          }} />
        </div>
      </Card>

      <Card>
        <div className="p-4">
          <h2 className="mb-1 flex items-center gap-2 text-sm font-semibold text-navy">
            <IconShield className="h-4 w-4" />Verificación en dos pasos (TOTP)
          </h2>
          {user?.totp_enabled ? (
            <p className="text-sm text-mint">
              2FA activada para {user.email}. Use un código de 6 dígitos de su
              aplicación autenticadora al iniciar sesión.
            </p>
          ) : (
            <>
              <p className="mb-3 text-xs text-slate2">
                Proteja su cuenta con un código de 6 dígitos generado por una
                aplicación autenticadora (Google Authenticator, Authy, etc.).
              </p>
              <TwoFactorEnroll />
            </>
          )}
        </div>
      </Card>
    </div>
  )
}

function PasswordChangeForm({ onChanged }: { onChanged: () => Promise<void> }) {
  const action = useAction()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [done, setDone] = useState(false)

  async function submit() {
    if (next.length < 8 || next !== confirm) { action.reset(); return }
    await action.run(async () => {
      await api('/api/auth/change-password', {
        method: 'POST',
        body: { current_password: current, new_password: next },
      })
      setDone(true)
      await onChanged()
    })
  }

  if (done) {
    return <p className="text-sm text-mint">Contraseña actualizada.</p>
  }

  return (
    <div className="max-w-sm space-y-3">
      {action.error && <ErrorBox message={action.error} />}
      <Field label="Contraseña actual">
        <Input type="password" value={current} onChange={(e) => setCurrent(e.target.value)}
          autoComplete="current-password" />
      </Field>
      <Field label="Nueva contraseña" hint="Mínimo 8 caracteres.">
        <Input type="password" value={next} onChange={(e) => setNext(e.target.value)}
          autoComplete="new-password" />
      </Field>
      <Field label="Confirmar nueva contraseña">
        <Input type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)}
          autoComplete="new-password" />
      </Field>
      <Button busy={action.busy} onClick={submit}
        disabled={current.length === 0 || next.length < 8 || next !== confirm}>
        Cambiar contraseña
      </Button>
    </div>
  )
}

function TwoFactorEnroll() {
  const action = useAction()
  const [setup, setSetup] = useState<TwoFactorSetup | null>(null)
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [enabled, setEnabled] = useState(false)

  async function start() {
    await action.run(async () => {
      const s = await api<TwoFactorSetup>('/api/auth/2fa/enable/start', {
        method: 'POST',
        body: { password },
      })
      setSetup(s)
      setPassword('')
      return 'Introduzca el secreto en su app y confirme con un código.'
    })
  }

  async function confirm() {
    if (!/^\d{6}$/.test(code)) { action.reset(); return }
    await action.run(async () => {
      await api('/api/auth/2fa/enable/confirm', {
        method: 'POST',
        body: { password, totp_code: code },
      })
      setEnabled(true)
    })
  }

  if (enabled) {
    return (
      <OkBox message="2FA activada correctamente. Recuerde su código ante un fallo de la app." />
    )
  }

  return (
    <div className="max-w-md space-y-3">
      {action.error && <ErrorBox message={action.error} />}
      {!setup ? (
        <>
          <Field label="Su contraseña" hint="Requerida para iniciar el alta de 2FA.">
            <Input type="password" value={password} onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password" />
          </Field>
          <Button busy={action.busy} onClick={start} disabled={password.length === 0}>
            Iniciar alta de 2FA
          </Button>
        </>
      ) : (
        <>
          <div className="rounded-lg border border-slate-200 bg-paper p-3">
            <p className="text-xs text-slate2">Secreto Base32 (cópielo en su app):</p>
            <div className="mt-1 flex items-center gap-2">
              <code className="flex-1 break-all font-mono text-sm text-navy">{setup.secret}</code>
              <Button variant="ghost" onClick={() => {
                void navigator.clipboard?.writeText(setup.secret)
              }}>
                <IconCopy className="h-4 w-4" />
              </Button>
            </div>
            <p className="mt-2 text-xs text-slate2">URI de aprovisionamiento:</p>
            <code className="break-all font-mono text-[11px] text-slate2">
              {setup.provisioning_uri}
            </code>
          </div>
          <Field label="Código de 6 dígitos" hint="Introduzca el código que muestra su app.">
            <Input value={code} inputMode="numeric" maxLength={6}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))} />
          </Field>
          <div className="flex gap-2">
            <Field label="Su contraseña" hint="Requerida para confirmar.">
              <Input type="password" value={password} onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password" />
            </Field>
          </div>
          <div className="flex gap-2">
            <Button busy={action.busy} onClick={confirm}
              disabled={code.length !== 6 || password.length === 0}>
              Confirmar y activar
            </Button>
            <Button variant="secondary" onClick={() => { setSetup(null); setCode('') }}>
              Cancelar
            </Button>
          </div>
        </>
      )}
    </div>
  )
}