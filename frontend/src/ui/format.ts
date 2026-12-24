import i18n from '../i18n'
import { getPrefs } from './prefs'

const locale = () => (i18n.language === 'en' ? 'en' : 'es-MX')

// «AAAA-MM-DD» solo, JS lo lee como medianoche UTC: en México eso es el día anterior. Con hora, se lee local.
const parseDay = (iso: string) => new Date(/^\d{4}-\d{2}-\d{2}$/.test(iso) ? `${iso}T00:00` : iso)

const NUMERIC = { day: '2-digit', month: '2-digit', year: 'numeric' } as const
// Cada orden numérico lo da el Intl de un idioma que ya lo usa: es-MX día/mes, en-US mes/día, en-CA año-mes-día.
const DATE_FORMATS = { dmy: 'es-MX', mdy: 'en-US', ymd: 'en-CA' } as const

/** Locale cuyo orden numérico es el elegido al escribir fechas; «auto» = el del idioma. */
export const dateInputLocale = () => {
  const { fecha } = getPrefs()
  return fecha === 'auto' ? locale() : DATE_FORMATS[fecha]
}

/** Formateador de fecha (y hora, si se pide) según las preferencias de este navegador. */
function dateFormat(time: Intl.DateTimeFormatOptions | null, timeZone?: string): (at: Date) => string {
  const { vista, diaSemana, hora } = getPrefs()
  const hour12 = hora === 'auto' ? undefined : hora === '12'
  const withTime = time ? { ...time, hour12 } : {}
  const weekday = diaSemana === 'no' ? {} : { weekday: diaSemana === 'largo' ? 'long' : 'short' } as const
  if (vista === 'numeros') {
    const numeric = new Intl.DateTimeFormat(dateInputLocale(), { ...weekday, ...NUMERIC, ...withTime, timeZone })
    return (at) => numeric.format(at)
  }
  const month = vista === 'larga' ? 'long' : 'short'
  const text = new Intl.DateTimeFormat(locale(), { ...weekday, day: 'numeric', month, year: 'numeric', ...withTime, timeZone })
  // Con día de la semana, es-MX abreviado sale «jue, 5 de mar de 2026»; el mes abreviado va sin «de»: «jue, 5 mar 2026».
  return vista === 'corta' ? (at) => text.format(at).replaceAll(' de ', ' ') : (at) => text.format(at)
}

export const formatDate = (iso: string | null | undefined) => (iso ? dateFormat(null)(parseDay(iso)) : '—')

/** Un día de calendario de la agenda ('AAAA-MM-DD', no un instante): en UTC para que no se corra. */
export const formatCalendarDay = (day: string) => dateFormat(null, 'UTC')(new Date(`${day}T12:00:00Z`))

/** La hora de un instante según la preferencia 12/24 h; con `timeZone`, en la zona de la organización. */
export const formatTime = (iso: string | Date, timeZone?: string) => {
  const { hora } = getPrefs()
  return new Intl.DateTimeFormat(locale(), { hour: 'numeric', minute: '2-digit', hour12: hora === 'auto' ? undefined : hora === '12', timeZone }).format(new Date(iso))
}

/** «2.5 MB» en el idioma de la interfaz. */
export const formatSize = (bytes: number) =>
  new Intl.NumberFormat(locale(), { style: 'unit', unit: 'megabyte', maximumFractionDigits: 1 }).format(bytes / 1e6)

export const formatDateTime = (iso: string, timeZone?: string) =>
  dateFormat({ hour: 'numeric', minute: '2-digit' }, timeZone)(new Date(iso))

/** La fecha de una nota en partes: el día como ancla y, debajo, mes y año. */
export const formatDay = (iso: string) => new Intl.DateTimeFormat(locale(), { day: 'numeric' }).format(new Date(iso))

export const formatMonthYear = (iso: string) =>
  new Intl.DateTimeFormat(locale(), { month: 'short', year: 'numeric' }).format(new Date(iso))

/** «noviembre de 2026» para un mes 'AAAA-MM' (en UTC para que no se corra al mes anterior). */
export const formatMonth = (mes: string) =>
  new Intl.DateTimeFormat(locale(), { month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${mes}-01T12:00:00Z`))

/** «hora estándar central (GMT-6) · Mexico City»: el nombre de la hora y su desfase; la ciudad del id IANA (sin traducir) solo distingue zonas con el mismo nombre. */
export function zoneLabel(zone: string, at = new Date()): string {
  const part = (timeZoneName: 'longGeneric' | 'shortOffset') =>
    new Intl.DateTimeFormat(locale(), { timeZone: zone, timeZoneName }).formatToParts(at).find((p) => p.type === 'timeZoneName')?.value ?? ''
  const city = zone.split('/').pop()!.replaceAll('_', ' ')
  return `${part('longGeneric')} (${part('shortOffset')}) · ${city}`
}

/** Un número con el Intl del idioma: moneda, porcentaje, con signo… */
export const formatNumber = (v: number, options?: Intl.NumberFormatOptions) => new Intl.NumberFormat(locale(), options).format(v)

/** Un monto del backend (texto decimal) en la moneda de la organización: «$500.00». */
export const formatMoney = (v: string | number | null | undefined, moneda: string) =>
  v == null || !moneda ? '—' : formatNumber(Number(v), { style: 'currency', currency: moneda })
