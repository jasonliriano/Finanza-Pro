/**
 * Acceso del portal cliente (puerto :3001, modo client): inicio de sesión
 * (con paso 2FA opcional) y auto-registro con código de invitación generado
 * por la empresa desde el panel proveedor. Tras autenticar se navega a "/"
 * (reemplazando el historial).
 */
import { useState } from 'react'
import type { FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { ApiError } from '../api/client'
import { Button, ErrorBox, Field, Input } from '../components/ui'
import { IconBanknote, IconLock } from '../components/icons'

export default function PortalLoginPage() {
  const { login, login2fa, portalRegister } = useAuth()
  const navigate = useNavigate()

  const [mode, setMode] = useState<'login' | '2fa' | 'register'>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [totpCode, setTotpCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  // Auto-registro de cliente con código de invitación
  const [regCode, setRegCode] = useState('')
  const [regEmail, setRegEmail] = useState('')
  const [regPassword, setRegPassword] = useState('')
  const [regFullName, setRegFullName] = useState('')

  async function submitLogin(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setBusy(true)
    try {
      const res = await login(email, password)
      if (res === 'needs_2fa') {
        setMode('2fa')
        setTotpCode('')
      } else {
        navigate('/', { replace: true })
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  async function submit2fa(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setBusy(true)
    try {
      await login2fa(email, password, totpCode)
      navigate('/', { replace: true })
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  async function submitRegister(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setBusy(true)
    try {
      await portalRegister({
        code: regCode.trim(),
        email: regEmail.trim(),
        password: regPassword,
        full_name: regFullName.trim(),
      })
      navigate('/', { replace: true })
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-paper px-4 dark:bg-ink">
      <div className="w-full max-w-md">
        <div className="mb-6 text-center">
          <span className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-xl bg-navy text-mint">
            <IconBanknote className="h-6 w-6" />
          </span>
          <h1 className="text-xl font-bold text-navy dark:text-slate-100">Finanza Pro</h1>
          <p className="text-sm text-slate2">Portal del cliente</p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-700 dark:bg-slate-800">
          {mode === 'login' && (
            <form onSubmit={submitLogin} className="space-y-4">
              <ErrorBox message={error} />
              <Field label="Correo electrónico">
                <Input
                  type="email" required autoComplete="username" value={email}
                  onChange={(e) => setEmail(e.target.value)} placeholder="cliente@correo.do"
                />
              </Field>
              <Field label="Contraseña">
                <Input
                  type="password" required autoComplete="current-password" value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </Field>
              <Button type="submit" busy={busy} className="w-full">
                <IconLock className="h-4 w-4" /> Iniciar sesión
              </Button>
              <button
                type="button"
                className="w-full text-center text-sm text-brand hover:underline"
                onClick={() => { setMode('register'); setError(null) }}
              >
                ¿Primera vez? Regístrese con su código de invitación
              </button>
            </form>
          )}

          {mode === '2fa' && (
            <form onSubmit={submit2fa} className="space-y-4">
              <ErrorBox message={error} />
              <p className="text-sm text-slate2">
                Introduzca el código de 6 dígitos de su aplicación autenticadora.
              </p>
              <Field label="Código TOTP">
                <Input
                  inputMode="numeric" pattern="\d{6}" maxLength={6} required
                  value={totpCode}
                  onChange={(e) => setTotpCode(e.target.value.replace(/\D/g, ''))}
                  placeholder="000000"
                  className="text-center font-mono text-lg tracking-[0.4em]"
                  autoFocus
                />
              </Field>
              <Button type="submit" busy={busy} className="w-full">Verificar</Button>
              <button
                type="button"
                className="w-full text-center text-sm text-slate2 hover:underline"
                onClick={() => { setMode('login'); setError(null) }}
              >
                Volver
              </button>
            </form>
          )}

          {mode === 'register' && (
            <form onSubmit={submitRegister} className="space-y-4">
              <ErrorBox message={error} />
              <p className="text-sm text-slate2">
                El código de invitación se lo facilita la financiera con la que va a
                solicitar su préstamo.
              </p>
              <Field label="Código de invitación" hint="Requerido">
                <Input
                  required value={regCode} autoComplete="off"
                  onChange={(e) => setRegCode(e.target.value)}
                  className="font-mono"
                />
              </Field>
              <Field label="Nombre completo">
                <Input required value={regFullName} onChange={(e) => setRegFullName(e.target.value)} />
              </Field>
              <Field label="Correo electrónico">
                <Input type="email" required value={regEmail} onChange={(e) => setRegEmail(e.target.value)} />
              </Field>
              <Field label="Contraseña" hint="Mínimo 8 caracteres">
                <Input
                  type="password" required minLength={8} value={regPassword}
                  onChange={(e) => setRegPassword(e.target.value)}
                />
              </Field>
              <Button type="submit" busy={busy} className="w-full">Crear cuenta</Button>
              <button
                type="button"
                className="w-full text-center text-sm text-slate2 hover:underline"
                onClick={() => { setMode('login'); setError(null) }}
              >
                Volver al inicio de sesión
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  )
}