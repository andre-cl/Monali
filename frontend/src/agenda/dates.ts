import { formatCalendarDay, formatTime } from '../ui/format'
import { getPrefs } from '../ui/prefs'

/** Fechas de la agenda como 'AAAA-MM-DD' en la zona de la organización (el servidor lee así desde/hasta). */

const utcNoon = (day: string) => new Date(`${day}T12:00:00Z`)

export const addDays = (day: string, n: number) => {
  const d = utcNoon(day)
  d.setUTCDate(d.getUTCDate() + n)
  return d.toISOString().slice(0, 10)
}

/** Cuerpo del POST de una excepción: un solo día termina el mismo día; todo el día, a las 00:00 del siguiente. */
export function exceptionBody(exc: { tipo: string; desdeFecha: string; desdeHora: string; hastaFecha: string; hastaHora: string; todoElDia: boolean; rango: boolean }) {
  const hastaFecha = exc.rango ? exc.hastaFecha : exc.desdeFecha
  return exc.tipo === 'bloqueo' && exc.todoElDia
    ? { tipo: exc.tipo, desde: `${exc.desdeFecha}T00:00`, hasta: `${addDays(hastaFecha, 1)}T00:00` }
    : { tipo: exc.tipo, desde: `${exc.desdeFecha}T${exc.desdeHora}`, hasta: `${hastaFecha}T${exc.hastaHora}` }
}

/** Primer día de la semana que contiene `day`: lunes o domingo según Preferencias. */
export const weekStartOf = (day: string) =>
  addDays(day, -((utcNoon(day).getUTCDay() + (getPrefs().semana === 'domingo' ? 0 : 6)) % 7))

export const dayIn = (iso: string | Date, timeZone: string) =>
  new Intl.DateTimeFormat('en-CA', { timeZone, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(iso))

/** «HH:MM» en 24 h para leer y para los campos de hora; en pantalla va `formatTime`, que respeta la preferencia. */
export const timeIn = (iso: string | Date, timeZone: string) =>
  new Intl.DateTimeFormat('en-GB', { timeZone, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).format(new Date(iso))

/** Para mostrar un día de calendario (no un instante): se formatea en UTC para que no se corra. */
export const dayLabel = (day: string, locale: string, options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat(locale, { ...options, timeZone: 'UTC' }).format(utcNoon(day))

/** Rango de días de calendario («16–22 de noviembre»); Intl decide cómo juntarlo según el idioma. */
export const dayRangeLabel = (from: string, to: string, locale: string) =>
  new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'long', timeZone: 'UTC' }).formatRange(utcNoon(from), utcNoon(to))

export type Repeat = 'no' | 'semanal' | 'quincenal' | 'mensual'

export const repeatRule = (repeat: Repeat, count: number) =>
  repeat === 'no'
    ? null
    : `FREQ=${repeat === 'mensual' ? 'MONTHLY' : 'WEEKLY'}${repeat === 'quincenal' ? ';INTERVAL=2' : ''};COUNT=${count}`

/** «lunes 7 dic · 10:00» en la zona de la clínica (página pública de reserva). */
export const whenIn = (iso: string, tz: string) => `${formatCalendarDay(dayIn(iso, tz))} · ${formatTime(iso, tz)}`

/** Minutos desde medianoche en la zona de la clínica: posición en las rejillas de horario. */
export const minutesIn = (iso: string, timeZone: string) => {
  const [h, m] = timeIn(iso, timeZone).split(':').map(Number)
  return h * 60 + m
}
