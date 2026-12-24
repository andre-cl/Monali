import type { Appointment as AgendaAppointment } from '../agenda/data'

/** La cita de la agenda, más lo que Mi día añade para los roles clínicos. */
export interface Appointment extends AgendaAppointment {
  expedientes?: string[]
  nota?: { uid: string; expediente: string; firmada: boolean } | null
  /** Fase 8d: la prueba que aplica su tipo y, si ya se aplicó, el uid del resultado. */
  prueba?: { id: number; version: number } | null
  resultado?: string | null
}

export type Moment = 'pasada' | 'ahora' | 'siguiente' | 'despues'
const OFF = new Set(['cancelada', 'no_asistio'])
/** Sigue en pie: ni cancelada ni «no asistió». */
export const isLive = (c: Appointment) => !OFF.has(c.estado)

/** Dónde está cada cita respecto a ahora; solo una es «ahora» o «siguiente». */
export function moments(citas: Appointment[], now: number): Moment[] {
  let mark = citas.findIndex((c) => isLive(c) && Date.parse(c.inicio) <= now && now < Date.parse(c.fin))
  const current = mark >= 0
  if (!current) mark = citas.findIndex((c) => isLive(c) && Date.parse(c.inicio) > now)
  return citas.map((c, i) => (i === mark ? (current ? 'ahora' : 'siguiente') : Date.parse(c.fin) <= now ? 'pasada' : 'despues'))
}

/** Cuánto falta para que empiece (o, si ya empezó, para que termine), en minutos redondeados hacia arriba. */
export function until(cita: Appointment, now: number): { key: 'faltan' | 'termina'; minutes: number } {
  const start = Date.parse(cita.inicio)
  const started = start <= now
  const ms = (started ? Date.parse(cita.fin) : start) - now
  return { key: started ? 'termina' : 'faltan', minutes: Math.max(1, Math.ceil(ms / 60_000)) }
}

/** El expediente más reciente del paciente (la nota nueva va ahí); null si aún no tiene. */
export const latestRecord = (records: { uid: string; creado: string }[]) =>
  records.reduce<{ uid: string; creado: string } | null>((best, r) => (best && best.creado >= r.creado ? best : r), null)?.uid ?? null

/** El botón de una cita de prueba: con sala se sube el escaneo; sin sala, link o aplicar
 * en la llamada; ya aplicada, ver el resultado. Null si no es de prueba o no hay expediente. */
export function testAction(c: Appointment): { kind: 'papel' | 'linea' | 'resultado'; to: string } | null {
  const record = c.expedientes?.[0]
  if (!c.prueba || !record) return null
  if (c.resultado) return { kind: 'resultado', to: `/expedientes/${record}` }
  const kind = c.sala ? 'papel' : 'linea'
  return { kind, to: `/expedientes/${record}/pruebas/aplicar?prueba=${c.prueba.id}&cita=${c.uid}&modo=${kind}` }
}
