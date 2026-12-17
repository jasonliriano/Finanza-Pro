/**
 * Portal cliente — simulador de préstamo (POST /api/portal/simulate): el cliente
 * solo introduce monto y número de cuotas; la tasa fija, método, periodicidad,
 * redondeo y mora/gracia los aporta el servidor desde CompanyFinancialSettings.
 * Sin persistencia: no crea solicitud ni préstamo, solo muestra la tabla.
 */
import { useState } from 'react'
import { api } from '../api/client'
import type { SimulateOut } from '../api/types'
import { useAction } from '../hooks'
import { fmtMoney, fmtRate, fmtInt, isValidMoneyInput } from '../format'
import { Button, Card, ErrorBox, Field, Input, OkBox, Table, Td } from '../components/ui'
import { IconTrendingUp } from '../components/icons'

export default function PortalSimulatePage() {
  const act = useAction()
  const [amount, setAmount] = useState('')
  const [installments, setInstallments] = useState(12)
  const [result, setResult] = useState<SimulateOut | null>(null)

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold text-navy dark:text-slate-100">Simulador de préstamo</h1>
        <p className="text-sm text-slate2">
          Indique el monto y el número de cuotas. La tasa y las condiciones son las
          vigentes de la financiera.
        </p>
      </div>

      <Card>
        <form className="grid gap-4 p-5 sm:grid-cols-3" onSubmit={(e) => {
          e.preventDefault()
          act.run(async () => {
            if (!isValidMoneyInput(amount.trim())) {
              throw new Error('Monto inválido: use un decimal positivo, p. ej. 50000.00')
            }
            const out = await api<SimulateOut>('/api/portal/simulate', {
              method: 'POST',
              body: { amount: amount.trim(), installments },
            })
            setResult(out)
          })
        }}>
          {act.error && (
            <div className="sm:col-span-3">
              <ErrorBox message={act.error} />
            </div>
          )}
          <Field label="Monto solicitado" hint="Formato decimal, p. ej. 50000.00">
            <Input required value={amount}
              onChange={(e) => setAmount(e.target.value)} placeholder="50000.00" />
          </Field>
          <Field label="Número de cuotas" hint="1 a 1200">
            <Input type="number" min={1} max={1200} required value={installments}
              onChange={(e) => setInstallments(Number(e.target.value) || 1)} />
          </Field>
          <div className="flex items-end">
            <Button type="submit" busy={act.busy} className="w-full">
              <IconTrendingUp className="h-4 w-4" /> Simular
            </Button>
          </div>
        </form>
      </Card>

      <OkBox message={act.ok} />

      {result && (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <SummaryCard label="Monto" value={fmtMoney(result.terms.principal as string)} />
            <SummaryCard label="Tasa anual" value={`${fmtRate(result.terms.annual_rate_pct as string)} %`} />
            <SummaryCard label="Interés total" value={fmtMoney(result.total_interest)} />
            <SummaryCard label="Total a pagar" value={`${fmtMoney(result.total_paid)} ${result.currency}`} />
          </div>

          <div className="rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-800">
            <h2 className="border-b border-slate-100 px-4 py-3 text-sm font-semibold text-navy dark:border-slate-700 dark:text-slate-100">
              Tabla de amortización ({fmtInt(result.terms.installments as number)} cuotas)
            </h2>
            <Table headers={['#', 'Vence', 'Saldo inicial', 'Interés', 'Capital', 'Cuota', 'Saldo final']}>
              {result.lines.map((l) => (
                <tr key={l.number} className="hover:bg-paper/60">
                  <Td>{l.number}</Td>
                  <Td>{l.due_date}</Td>
                  <Td num>{fmtMoney(l.beginning_balance)}</Td>
                  <Td num>{fmtMoney(l.interest)}</Td>
                  <Td num>{fmtMoney(l.principal)}</Td>
                  <Td num>{fmtMoney(l.total_payment)}</Td>
                  <Td num>{fmtMoney(l.ending_balance)}</Td>
                </tr>
              ))}
            </Table>
          </div>
        </>
      )}
    </div>
  )
}

function SummaryCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-3 shadow-sm dark:border-slate-700 dark:bg-slate-800">
      <p className="text-xs text-slate2">{label}</p>
      <p className="mt-1 text-sm font-semibold text-navy dark:text-slate-100">{value}</p>
    </div>
  )
}