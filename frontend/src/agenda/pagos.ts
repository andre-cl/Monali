// Anticipos y pagos de una cita (fase 10f). Montos como texto, tal como llegan del servidor.

export const TIPOS = ['anticipo', 'pago'] as const
export const METODOS = ['efectivo', 'transferencia', 'tarjeta', 'otro'] as const
export type Tipo = (typeof TIPOS)[number]

export interface PagoOut {
  uid: string
  numero: number
  monto: string
  tipo: Tipo
  metodo: string
  pagado: string
  anulado: boolean
}

export interface Resumen {
  precio: string
  pagado: string
  saldo: string
  moneda: string
  pagos: PagoOut[]
}

export interface ReciboOut {
  numero: number
  monto: string
  moneda: string
  tipo: Tipo
  metodo: string
  fecha: string
  anulado: boolean
  paciente: string
  concepto: string
  cita: string
}

export const resumenPath = (cita: string) => `/api/agenda/citas/${cita}/pagos`
