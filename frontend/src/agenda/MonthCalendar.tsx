import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'

import { api } from '../api/client'
import { monthGrid, nextMonth } from './calendar'
import { type Appointment } from './data'
import { addDays, dayIn, dayLabel, weekStartOf } from './dates'

/** El mes con cuántas sesiones hay cada día; elegir un día lleva la agenda a esa fecha. */
/** `range`: los días que muestra la agenda (desde inclusivo, hasta exclusivo); se marcan todos. */
export function MonthCalendar({ tz, range, onPick }: { tz: string; range: [string, string]; onPick: (day: string | null) => void }) {
  const { t, i18n } = useTranslation()
  const locale = i18n.language === 'en' ? 'en' : 'es-MX'
  const today = dayIn(new Date(), tz)
  const [month, setMonth] = useState(range[0].slice(0, 7))
  const from = `${month}-01`
  const to = `${nextMonth(month, 1)}-01`
  const appointments = useQuery({
    queryKey: ['citas', from, to, null],
    queryFn: () => api<Appointment[]>(`/api/agenda/citas?desde=${from}&hasta=${to}`),
  })

  const byDay = new Map<string, Appointment[]>()
  for (const a of appointments.data ?? []) {
    if (a.estado === 'cancelada') continue
    const d = dayIn(a.inicio, tz)
    byDay.set(d, [...(byDay.get(d) ?? []), a])
  }
  const weeks = monthGrid(month)
  const firstDay = weekStartOf(from)
  const show = (next: string) => {
    setMonth(next)
    onPick(null)
  }
  const year = Number(month.slice(0, 4))
  const thisYear = Number(today.slice(0, 4))
  // De cinco años atrás a diez adelante, para que el desplegable sea corto; si las flechas salen del rango, ese año también se lista.
  const years = [...new Set([...Array.from({ length: 16 }, (_, i) => thisYear - 5 + i), year])].sort((a, b) => a - b)

  return (
    <section className="mes" aria-labelledby="calendario">
      <h2 id="calendario">{t('agenda.calendario')}</h2>
      <div className="mes-cabeza">
        <button type="button" className="mes-flecha" onClick={() => show(nextMonth(month, -1))} aria-label={t('agenda.mesAnterior')}>
          ‹
        </button>
        <select
          className="mes-elegir"
          aria-label={t('agenda.mes')}
          value={month.slice(5)}
          onChange={(e) => show(`${year}-${e.target.value}`)}
        >
          {Array.from({ length: 12 }, (_, i) => String(i + 1).padStart(2, '0')).map((m) => (
            <option key={m} value={m}>
              {dayLabel(`2026-${m}-01`, locale, { month: 'long' })}
            </option>
          ))}
        </select>
        <select
          className="mes-elegir"
          aria-label={t('agenda.anio')}
          value={year}
          onChange={(e) => show(`${e.target.value}-${month.slice(5)}`)}
        >
          {years.map((y) => (
            <option key={y} value={y}>
              {y}
            </option>
          ))}
        </select>
        <button type="button" className="mes-flecha" onClick={() => show(nextMonth(month, 1))} aria-label={t('agenda.mesSiguiente')}>
          ›
        </button>
      </div>
      <table className="mes-tabla">
        <thead>
          <tr>
            {Array.from({ length: 7 }, (_, i) => {
              const d = addDays(firstDay, i)
              return (
                <th key={d} scope="col" abbr={dayLabel(d, locale, { weekday: 'long' })}>
                  {dayLabel(d, locale, { weekday: 'narrow' })}
                </th>
              )
            })}
          </tr>
        </thead>
        <tbody>
          {weeks.map((week) => (
            <tr key={week.find(Boolean)}>
              {week.map((d, i) => {
                if (!d) return <td key={i} />
                const count = byDay.get(d)?.length ?? 0
                return (
                  <td key={d}>
                    <button
                      type="button"
                      className="mes-dia"
                      aria-pressed={d >= range[0] && d < range[1]}
                      aria-current={d === today ? 'date' : undefined}
                      aria-label={`${dayLabel(d, locale, { day: 'numeric', month: 'long' })}: ${t('agenda.sesiones', { count })}`}
                      onClick={() => onPick(d)}
                    >
                      <span aria-hidden="true">{Number(d.slice(8))}</span>
                      <span className="mes-cuenta" aria-hidden="true">
                        {count > 0 ? count : ''}
                      </span>
                    </button>
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}
