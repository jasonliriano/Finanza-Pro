/**
 * Portal cliente — solicitud de préstamo (POST /api/portal/applications):
 * requiere sesión (portal_write). El backend fija email (del usuario autenticado),
 * moneda y condiciones financieras: el cliente solo aporta identidad, producto,
 * monto y número de cuotas. Identidad según tipo de documento: cédula exige
 * nombre+apellido; RNC exige nombre comercial.
 */
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import type { PortalApplicationIn } from '../api/types'
import { useAction } from '../hooks'
import { isValidMoneyInput } from '../format'
import { ErrorBox, Field, Input, Select, Textarea, Button } from '../components/ui'
import { IconCheck } from '../components/icons'

export default function PortalApplyPage() {
  const act = useAction()
  const [done, setDone] = useState(false)
  const [form, setForm] = useState<PortalApplicationIn>({
    document_type: 'cedula',
    document_number: '',
    first_name: '',
    last_name: '',
    name: '',
    phone: '',
    product_name: '',
    amount: '',
    installments: 12,
    notes: '',
  })

  const set = <K extends keyof PortalApplicationIn>(k: K, v: PortalApplicationIn[K]) =>
    setForm((f) => ({ ...f, [k]: v }))

  if (done) {
    return (
      <div className="mx-auto max-w-lg">
        <div className="rounded-xl border border-slate-200 bg-white p-6 text-center shadow-sm dark:border-slate-700 dark:bg-slate-800">
          <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-emerald-50 text-mint">
            <IconCheck className="h-6 w-6" />
          </div>
          <h2 className="text-lg font-semibold text-navy dark:text-slate-100">Solicitud enviada</h2>
          <p className="mt-1 text-sm text-slate2">
            Recibimos su solicitud; la financiera la revisará y podrá seguir su estado en
            {' '}
            <Link to="/loans" className="text-brand hover:underline">Mis préstamos</Link>.
          </p>
        </div>
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-lg">
      <div className="rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-800">
        <div className="border-b border-slate-200 px-5 py-4 dark:border-slate-700">
          <h1 className="text-lg font-semibold text-navy dark:text-slate-100">Solicitar préstamo</h1>
          <p className="text-sm text-slate2">
            Las condiciones (tasa, cuotas y método) las define la financiera; solo indicates
            el monto y el plazo.
          </p>
        </div>
        <form className="space-y-4 p-5" onSubmit={(e) => {
          e.preventDefault()
          act.run(async () => {
            // Validación local del dinero: mismo patrón que el backend (evita 422).
            if (!isValidMoneyInput(form.amount.trim())) {
              throw new Error('Monto solicitado inválido: use un decimal positivo, p. ej. 50000.00')
            }
            await api<unknown>('/api/portal/applications', {
              method: 'POST',
              body: {
                ...form,
                document_number: form.document_number.trim(),
                product_name: form.product_name.trim(),
                amount: form.amount.trim(),
                first_name: form.first_name?.trim() || null,
                last_name: form.last_name?.trim() || null,
                name: form.name?.trim() || null,
                phone: form.phone?.trim() || null,
                // El backend acepta cadena vacía → null explícito.
                notes: form.notes?.trim() || null,
              },
            })
            setDone(true)
          })
        }}>
          {act.error && <ErrorBox message={act.error} />}
          <Field label="Tipo de documento">
            <Select value={form.document_type}
              onChange={(e) => set('document_type', e.target.value as 'cedula' | 'rnc')}>
              <option value="cedula">Cédula</option>
              <option value="rnc">RNC (empresa)</option>
            </Select>
          </Field>
          <Field label="Número de documento" hint="Requerido">
            <Input required value={form.document_number}
              onChange={(e) => set('document_number', e.target.value)} />
          </Field>
          {form.document_type === 'cedula' ? (
            <div className="grid grid-cols-2 gap-3">
              <Field label="Nombre" hint="Requerido">
                <Input required value={form.first_name ?? ''}
                  onChange={(e) => set('first_name', e.target.value)} />
              </Field>
              <Field label="Apellido" hint="Requerido">
                <Input required value={form.last_name ?? ''}
                  onChange={(e) => set('last_name', e.target.value)} />
              </Field>
            </div>
          ) : (
            <Field label="Nombre comercial" hint="Requerido">
              <Input required value={form.name ?? ''}
                onChange={(e) => set('name', e.target.value)} />
            </Field>
          )}
          <Field label="Teléfono">
            <Input value={form.phone ?? ''}
              onChange={(e) => set('phone', e.target.value)} />
          </Field>
          <Field label="Producto solicitado" hint="Requerido">
            <Input required value={form.product_name}
              onChange={(e) => set('product_name', e.target.value)} />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Monto solicitado" hint="Formato decimal, p. ej. 50000.00">
              <Input required value={form.amount}
                onChange={(e) => set('amount', e.target.value)} />
            </Field>
            <Field label="Número de cuotas" hint="1 a 1200">
              <Input type="number" min={1} max={1200} value={form.installments}
                onChange={(e) => set('installments', Number(e.target.value) || 1)} />
            </Field>
          </div>
          <Field label="Notas" hint="Opcional">
            <Textarea rows={3} value={form.notes ?? ''}
              onChange={(e) => set('notes', e.target.value)} />
          </Field>
          <Button type="submit" busy={act.busy} className="w-full">
            {act.busy ? 'Enviando…' : 'Enviar solicitud'}
          </Button>
        </form>
      </div>
    </div>
  )
}