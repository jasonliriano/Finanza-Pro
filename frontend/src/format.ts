/**
 * Formateo de dinero/tasas para display.
 *
 * REGLA DE ORO del proyecto: el dinero viaja como string decimal y NUNCA se
 * convierte a float. Aquí todo el formateo (agrupación, redondeo de display)
 * se hace con aritmética de enteros sobre dígitos, sin pasar por Number.
 */

const MONEY_RE = /^\d+(\.\d{1,6})?$/

export function isMoneyString(v: unknown): v is string {
  return typeof v === 'string' && MONEY_RE.test(v)
}

/** Incrementa la posición i de una secuencia de dígitos (MSB primero) con acarreo. */
function incAt(digits: number[], i: number): number[] {
  const d = digits.slice()
  let k = i
  while (k >= 0) {
    if (d[k] < 9) {
      d[k] += 1
      return d
    }
    d[k] = 0
    k -= 1
  }
  d.unshift(1)
  return d
}

/**
 * Redondea un string decimal a `decimals` cifras (medio-arriba sobre el dígito
 * siguiente), usando acarreo entero. Solo para DISPLAY: los cálculos y el
 * envío al backend usan el string original.
 */
export function roundDecimal(s: string, decimals: number): string {
  const [intRaw, fracRaw = ''] = s.split('.')
  const frac = fracRaw.padEnd(decimals + 1, '0')
  const intDigits = intRaw.split('').map(Number)
  const fracDigits = frac.split('').map(Number)
  let all = intDigits.concat(fracDigits)
  const roundDigit = frac.charCodeAt(decimals) - 48
  if (roundDigit >= 5) {
    all = incAt(all, intDigits.length + decimals - 1)
  }
  if (decimals <= 0) {
    let intPart = all
    while (intPart.length > 1 && intPart[0] === 0) intPart = intPart.slice(1)
    return intPart.join('')
  }
  const intLen = all.length - decimals
  let intPart = all.slice(0, intLen)
  while (intPart.length > 1 && intPart[0] === 0) intPart = intPart.slice(1)
  const fracPart = all.slice(intLen).join('')
  return `${intPart.join('')}.${fracPart}`
}

/** Agrupa miles con comas: "1234567" → "1,234,567". */
export function groupInt(intStr: string): string {
  return intStr.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
}

/** Dinero para display: redondea a `decimals` cifras y agrupa miles. */
export function fmtMoney(value: string | null | undefined, decimals = 2): string {
  if (value === null || value === undefined || value === '') return '—'
  const rounded = roundDecimal(value, decimals)
  const [int, frac] = rounded.split('.')
  return frac !== undefined ? `${groupInt(int)}.${frac}` : groupInt(int)
}

/** Tasa para display: conserva las cifras del string original (hasta 6). */
export function fmtRate(value: string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—'
  const [int, frac] = value.split('.')
  return frac !== undefined ? `${groupInt(int)}.${frac}` : groupInt(int)
}

export function fmtInt(n: number | null | undefined): string {
  if (n === null || n === undefined) return '—'
  return groupInt(String(n))
}

/** Fecha ISO (YYYY-MM-DD…) → YYYY-MM-DD para tabla. */
export function fmtDate(iso: string | null | undefined): string {
  return iso ? iso.slice(0, 10) : '—'
}

/** DateTime ISO del backend (naive UTC) → "YYYY-MM-DD HH:MM UTC". */
export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  return `${iso.slice(0, 10)} ${iso.slice(11, 16)} UTC`
}

/** IDs cortos para mostrar (los reales van en links/queries). */
export function shortId(id: string | null | undefined, len = 8): string {
  return id ? id.slice(0, len) : '—'
}

/** Valida un input de dinero decimal antes de enviarlo (mismo patrón del backend). */
export function isValidMoneyInput(s: string): boolean {
  return /^\d+(\.\d{1,6})?$/.test(s)
}

/** Fecha de hoy local en formato YYYY-MM-DD (para inputs type="date"). */
export function today(): string {
  return new Date().toISOString().slice(0, 10)
}