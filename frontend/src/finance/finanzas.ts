// Gastos y resumen del mes (fase 11d; API de las fases 11b y 11c). Montos como texto, tal como llegan.

export const CATEGORIAS = ['renta', 'servicios', 'nomina', 'material', 'honorarios', 'impuestos', 'otro'] as const
export type Categoria = (typeof CATEGORIAS)[number]

export interface GastoOut {
  uid: string
  concepto: string
  categoria: Categoria
  monto: string
  fecha: string
  terapeuta: number | null
  sala: number | null
  mensual: boolean
  hasta: string | null
}

export type GastoIn = Omit<GastoOut, 'uid'>

export interface GastosOut {
  moneda: string
  gastos: GastoOut[]
}

/** 'AAAA-MM' → [1º del mes, 1º del siguiente), como lo piden los endpoints. */
export const mesRango = (mes: string) => ({ desde: `${mes}-01`, hasta: `${mesMover(mes, 1)}-01` })

/** 'AAAA-MM' `delta` meses antes o después. */
export function mesMover(mes: string, delta: number) {
  const [y, m] = mes.split('-').map(Number)
  const n = y * 12 + (m - 1) + delta
  return `${Math.floor(n / 12)}-${String((n % 12) + 1).padStart(2, '0')}`
}

/** El mes de hoy en el navegador, 'AAAA-MM'. */
export const mesActual = () => new Date().toLocaleDateString('en-CA').slice(0, 7)
