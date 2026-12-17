/**
 * Página de acceso: inicio de sesión (con paso 2FA opcional) y registro de
 * empresa nueva. Tras autenticar se navega a "/" (reemplazando el historial).
 */
import { useState } from 'react'
import type { FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { ApiError } from '../api/client'
import { Button, ErrorBox, Field, Input } from '../components/ui'
import { IconBanknote, IconLock } from '../components/icons'

export default function LoginPage() {
  const { login, login2fa, registerCompany } = useAuth()
  const navigate = useNavigate()

  const [mode, setMode] = useState<'login' | '2fa' | 'register'>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [totpCode, setTotpCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  // Registro de empresa
  const [regName, setRegName] = useState('')
  const [regRnc, setRegRnc] = useState('')
  const [regCurrency, setRegCurrency] = useState('DOP')
  const [regAdminName, setRegAdminName] = useState('')
  const [regAdminEmail, setRegAdminEmail] = useState('')
  const [regAdminPass, setRegAdminPass] = useState('')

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
      await registerCompany({
        name: regName,
        rnc: regRnc || null,
        currency: regCurrency.toUpperCase(),
        admin_email: regAdminEmail,
        admin_password: regAdminPass,
        admin_full_name: regAdminName,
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
          <p className="text-sm text-slate2">Gestión de préstamos para financieras</p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-700 dark:bg-slate-800">
          {mode === 'login' && (
            <form onSubmit={submitLogin} className="space-y-4">
              <ErrorBox message={error} />
              <Field label="Correo electrónico">
                <Input
                  type="email" required autoComplete="username" value={email}
                  onChange={(e) => setEmail(e.target.value)} placeholder="admin@empresa.do"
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
                ¿Primera vez? Registrar empresa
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
              <Field label="Nombre de la empresa">
                <Input required value={regName} onChange={(e) => setRegName(e.target.value)} />
              </Field>
              <Field label="RNC (opcional)">
                <Input value={regRnc} onChange={(e) => setRegRnc(e.target.value)} />
              </Field>
              <Field label="Moneda (ISO 4217)">
                <Input
                  value={regCurrency} maxLength={3}
                  onChange={(e) => setRegCurrency(e.target.value.toUpperCase())}
                />
              </Field>
              <Field label="Nombre del administrador">
                <Input required value={regAdminName} onChange={(e) => setRegAdminName(e.target.value)} />
              </Field>
              <Field label="Correo del administrador">
                <Input type="email" required value={regAdminEmail} onChange={(e) => setRegAdminEmail(e.target.value)} />
              </Field>
              <Field label="Contraseña del administrador" hint="Mínimo 8 caracteres">
                <Input
                  type="password" required minLength={8} value={regAdminPass}
                  onChange={(e) => setRegAdminPass(e.target.value)}
                />
              </Field>
              <Button type="submit" busy={busy} className="w-full">Crear empresa</Button>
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