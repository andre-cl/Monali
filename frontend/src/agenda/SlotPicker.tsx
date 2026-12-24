import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { api } from '../api/client'
import { formatCalendarDay, formatTime } from '../ui/format'
import { monthGrid, nextMonth } from './calendar'
import { addDays, dayIn, dayLabel, weekStartOf } from './dates'
import { Empty } from '../ui/forms'

interface Props {
  base: string // /api/public/v1/<dirección>
  tz: string
  last: string // último día que se puede reservar (ventana de la organización)
  type: number
  therapist: number
  slot: string
  onSlot: (slot: string) => void
}

/** Huecos libres de la API pública: primero el mes (solo los días con horarios se pueden elegir),
 * luego las horas de ese día. Lo usan pedir y reprogramar. */
export function SlotPicker({ base, tz, last, type, therapist, slot, onSlot }: Props) {
  const { t, i18n } = useTranslation()
  const locale = i18n.language === 'en' ? 'en' : 'es-MX'
  const today = dayIn(new Date(), tz)
  const [month, setMonth] = useState(today.slice(0, 7))
  const [day, setDay] = useState<string | null>(slot ? dayIn(slot, tz) : null)
  const heading = useRef<HTMLHeadingElement>(null)
  const from = `${month}-01`
  const slots = useQuery({
    // Un mes cabe en una petición: la API acepta hasta 31 días.
    queryKey: ['reservas-huecos', base, type, therapist, from],
    queryFn: () => api<string[]>(`${base}/huecos?terapeuta=${therapist}&tipo=${type}&desde=${from}&hasta=${addDays(`${nextMonth(month, 1)}-01`, -1)}`),
    placeholderData: keepPreviousData,
  })
  const byDay = new Map<string, string[]>()
  for (const s of slots.data ?? []) byDay.set(dayIn(s, tz), [...(byDay.get(dayIn(s, tz)) ?? []), s])
  const firstDay = weekStartOf(from)

  // Tras cambiar de vista, el foco va al encabezado nuevo: el botón que se pulsó ya no existe.
  const moved = useRef(false)
  useEffect(() => {
    if (moved.current) heading.current?.focus()
    moved.current = true
  }, [day])

  const pick = (next: string | null) => {
    setDay(next)
    onSlot('')
  }

  if (day) {
    return (
      <section className="reserva-huecos" aria-labelledby="reserva-dia">
        <h2 id="reserva-dia" ref={heading} tabIndex={-1}>
          {formatCalendarDay(day)}
        </h2>
        <div className="reserva-horas">
          {(byDay.get(day) ?? []).map((s) => (
            <button key={s} type="button" className="boton-secundario" aria-pressed={s === slot} onClick={() => onSlot(s)}>
              {formatTime(s, tz)}
            </button>
          ))}
        </div>
        <button type="button" className="boton-texto" onClick={() => pick(null)}>
          {t('reservas.cambiarFecha')}
        </button>
      </section>
    )
  }

  return (
    <section className="mes reserva-dias" aria-labelledby="reserva-mes" aria-busy={slots.isFetching}>
      <h2 id="reserva-mes" ref={heading} tabIndex={-1}>
        {t('reservas.eligeDia')}
      </h2>
      <div className="mes-cabeza">
        <button
          type="button"
          className="mes-flecha"
          disabled={month <= today.slice(0, 7)}
          onClick={() => setMonth(nextMonth(month, -1))}
          aria-label={t('agenda.mesAnterior')}
        >
          ‹
        </button>
        <span className="mes-nombre" aria-live="polite">
          {dayLabel(from, locale, { month: 'long', year: 'numeric' })}
        </span>
        <button
          type="button"
          className="mes-flecha"
          disabled={month >= last.slice(0, 7)}
          onClick={() => setMonth(nextMonth(month, 1))}
          aria-label={t('agenda.mesSiguiente')}
        >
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
          {monthGrid(month).map((week) => (
            <tr key={week.find(Boolean)}>
              {week.map((d, i) =>
                d ? (
                  <td key={d}>
                    <button
                      type="button"
                      className="mes-dia"
                      disabled={!byDay.has(d)}
                      aria-current={d === today ? 'date' : undefined}
                      aria-label={dayLabel(d, locale, { weekday: 'long', day: 'numeric', month: 'long' })}
                      onClick={() => pick(d)}
                    >
                      {Number(d.slice(8))}
                    </button>
                  </td>
                ) : (
                  <td key={i} />
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
      {slots.isSuccess && byDay.size === 0 && <Empty>{t('reservas.sinHuecos')}</Empty>}
    </section>
  )
}
