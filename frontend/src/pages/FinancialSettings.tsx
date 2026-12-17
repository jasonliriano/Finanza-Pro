/**
 * Panel proveedor — Configuración financiera (GET/PUT /api/settings/financial):
 * condiciones por defecto de la empresa (método de amortización, redondeo,
 * periodicidad, tasa fija, mora diaria y días de gracia). Solo el rol
 * company_admin entra; el cliente nunca ve ni configura estas condiciones.
 * Los términos de cada préstamo siguen siendo inmutables una vez emitidos.
 */
import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { FinancialSettingsIn, FinancialSettingsOut } from '../api/types'
import { useAction, useFetch } from '../hooks'
import { isValidMoneyInput } from '../format'
import {
  Button, Card, ErrorBox, Field, Input, OkBox, PageHeader, Select,
} from '../components/ui'

const METHODS = ['french', 'german', 'flat_interest_at_maturity', 'bullet'] as const
const ROUND_STRATEGIES = ['half_up', 'half_even', 'down', 'up'] as const
const PERIODICITIES = ['daily', 'weekly', 'biweekly', 'monthly', 'quarterly', 'semiannual', 'annual'] as const

const METHOD_LABELS: Record<string, string> = {
  french: 'Francés (cuota fija)',
  german: 'Alemán (amortización fija)',
  flat_interest_at_maturity: 'Interés simple al vencimiento',
  bullet: 'Bala (ballon)',
}
const ROUND_LABELS: Record<string, string> = {
  half_up: 'Medio arriba',
  half_even: 'Medio par (bancario)',
  down: 'Redondear abajo',
  up: 'Redondear arriba',
}
const PERIODICITY_LABELS: Record<string, string> = {
  daily: 'Diario',
  weekly: 'Semanal',
  biweekly: 'Quincenal',
  monthly: 'Mensual',
  quarterly: 'Trimestral',
  semiannual: 'Semestral',
  annual: 'Anual',
}

export default function FinancialSettingsPage() {
  const settings = useFetch<FinancialSettingsOut>('/api/settings/financial')
  const act = useAction()
  const [form, setForm] = useState<FinancialSettingsIn | null>(null)

  // Precarga el formulario cuando llega la configuración del servidor.
  useEffect(() => {
    if (settings.data && !form) {
      setForm({
        default_method: settings.data.default_method,
        default_round_strategy: settings.data.default_round_strategy,
        default_periodicity: settings.data.default_periodicity,
        fixed_rate_pct: settings.data.fixed_rate_pct,
        late_fee_daily_rate_pct: settings.data.late_fee_daily_rate_pct,
        grace_days: settings.data.grace_days,
      })
    }
  }, [settings.data, form])

  const set = <K extends keyof FinancialSettingsIn>(k: K, v: FinancialSettingsIn[K]) =>
    setForm((f) => (f ? { ...f, [k]: v } : f))

  return (
    <div>
      <PageHeader
        title="Configuración financiera"
        subtitle="Condiciones por defecto para los préstamos y el simulador del portal cliente."
      />

      {settings.error && <ErrorBox message={settings.error} />}
      {act.error && <ErrorBox message={act.error} />}
      {act.ok && <OkBox message={act.ok} />}

      {form ? (
        <Card>
          <form className="space-y-4" onSubmit={(e) => {
            e.preventDefault()
            act.run(async () => {
              // Validación local del dinero: mismo patrón que el backend (evita 422).
              if (!isValidMoneyInput(form.fixed_rate_pct.trim())) {
                throw new Error('Tasa fija inválida: use un decimal, p. ej. 12 o 12.5')
              }
              if (!isValidMoneyInput(form.late_fee_daily_rate_pct.trim())) {
                throw new Error('Tasa de mora diaria inválida: use un decimal, p. ej. 0.05')
              }
              const out = await api<FinancialSettingsOut>('/api/settings/financial', {
                method: 'PUT',
                body: {
                  ...form,
                  fixed_rate_pct: form.fixed_rate_pct.trim(),
                  late_fee_daily_rate_pct: form.late_fee_daily_rate_pct.trim(),
                },
              })
              // Refleja lo que el servidor guardó (canonicaliza decimales).
              setForm({
                default_method: out.default_method,
                default_round_strategy: out.default_round_strategy,
                default_periodicity: out.default_periodicity,
                fixed_rate_pct: out.fixed_rate_pct,
                late_fee_daily_rate_pct: out.late_fee_daily_rate_pct,
                grace_days: out.grace_days,
              })
            })
          }}>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Método de amortización" hint="Por defecto para nuevos préstamos">
                <Select value={form.default_method}
                  onChange={(e) => set('default_method', e.target.value)}>
                  {METHODS.map((m) => <option key={m} value={m}>{METHOD_LABELS[m]}</option>)}
                </Select>
              </Field>
              <Field label="Estrategia de redondeo">
                <Select value={form.default_round_strategy}
                  onChange={(e) => set('default_round_strategy', e.target.value)}>
                  {ROUND_STRATEGIES.map((r) => <option key={r} value={r}>{ROUND_LABELS[r]}</option>)}
                </Select>
              </Field>
            </div>
            <div className="grid gap-4 sm:grid-cols-3">
              <Field label="Periodicidad" hint="Cada cuánto vencen las cuotas">
                <Select value={form.default_periodicity}
                  onChange={(e) => set('default_periodicity', e.target.value)}>
                  {PERIODICITIES.map((p) => <option key={p} value={p}>{PERIODICITY_LABELS[p]}</option>)}
                </Select>
              </Field>
              <Field label="Tasa fija anual %" hint="Decimal, p. ej. 12 o 12.5">
                <Input required value={form.fixed_rate_pct}
                  onChange={(e) => set('fixed_rate_pct', e.target.value)} />
              </Field>
              <Field label="Mora diaria % x día" hint="Decimal, p. ej. 0.05">
                <Input required value={form.late_fee_daily_rate_pct}
                  onChange={(e) => set('late_fee_daily_rate_pct', e.target.value)} />
              </Field>
            </div>
            <div className="grid gap-4 sm:grid-cols-3">
              <Field label="Días de gracia" hint="0 a 3650">
                <Input type="number" min={0} max={3650} required value={form.grace_days}
                  onChange={(e) => set('grace_days', Number(e.target.value) || 0)} />
              </Field>
            </div>
            <div className="flex justify-end">
              <Button type="submit" busy={act.busy}>Guardar configuración</Button>
            </div>
          </form>
        </Card>
      ) : (
        settings.loading && <p className="text-sm text-slate2">Cargando…</p>
      )}
    </div>
  )
}