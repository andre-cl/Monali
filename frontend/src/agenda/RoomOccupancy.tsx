import type { CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'

import { formatTime } from '../ui/format'
import { Empty } from '../ui/forms'
import { hourRange, roomTotals } from './calendar'
import { dayIn, dayLabel, minutesIn } from './dates'

type Busy = { sala: number; inicio: string; fin: string }

/** Qué salas están ocupadas y cuándo, sin decir quién. Un día: rejilla de horario con una columna
    por sala. Una semana: tabla sala × día con las horas ocupadas. Si no cabe, se desliza de lado. */
export function RoomOccupancy({ rooms, occupancy, days, tz }: { rooms: Map<number, string>; occupancy: Busy[]; days: string[]; tz: string }) {
  const { t, i18n } = useTranslation()
  const locale = i18n.language === 'en' ? 'en' : 'es-MX'
  const title = <h2 id="salas-titulo">{t('agenda.salas')}</h2>
  if (rooms.size === 0)
    return (
      <>
        {title}
        <Empty>{t('agenda.sinSalas')}</Empty>
      </>
    )

  if (days.length > 1) {
    const hours = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 })
    const perDay = days.map((d) => roomTotals(occupancy.filter((o) => dayIn(o.inicio, tz) === d)))
    return (
      <>
        {title}
        <div className="salas-desplazable" role="region" aria-labelledby="salas-titulo" tabIndex={0}>
          <table className="salas-semana">
            <caption>{t('agenda.horasOcupadas')}</caption>
            <thead>
              <tr>
                <td />
                {days.map((d) => (
                  <th key={d} scope="col" abbr={dayLabel(d, locale, { weekday: 'long' })}>
                    {dayLabel(d, locale, { weekday: 'narrow' })}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {[...rooms].map(([id, name]) => (
                <tr key={id}>
                  <th scope="row" title={name}>
                    {name}
                  </th>
                  {perDay.map((totals, i) => {
                    const minutos = totals.get(id)?.minutos ?? 0
                    return (
                      <td key={days[i]} data-carga={minutos === 0 ? undefined : minutos >= 240 ? 'alta' : 'baja'}>
                        {minutos === 0 ? '—' : hours.format(minutos / 60)}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </>
    )
  }

  const spans = occupancy.filter((o) => dayIn(o.inicio, tz) === days[0]).map((o) => {
    const inicio = minutesIn(o.inicio, tz)
    const fin = minutesIn(o.fin, tz)
    return { ...o, span: { inicio, fin: fin <= inicio ? 24 * 60 : fin } } // la que acaba a medianoche
  })
  const [first, last] = hourRange(
    spans.map((s) => s.span),
    [8, 20],
  )
  return (
    <>
      {title}
      <div className="salas-desplazable" role="region" aria-labelledby="salas-titulo" tabIndex={0}>
        <div
          className="salas-dia"
          data-largo={spans.some((s) => formatTime(s.inicio, tz).length > 5) || undefined} // «10:00 a.m.» pide más ancho que «10:00»
          style={{ '--salas': rooms.size, '--horas': last - first } as CSSProperties}>
          <ol className="salas-horas" aria-hidden="true">
            {Array.from({ length: last - first }, (_, i) => (
              <li key={i}>{`${String(first + i).padStart(2, '0')}:00`}</li>
            ))}
          </ol>
          {[...rooms].map(([id, name]) => {
            const busy = spans.filter((s) => s.sala === id)
            return (
              <section key={id} aria-labelledby={`sala-${id}`}>
                <h3 id={`sala-${id}`} title={name}>
                  <span>{name}</span>
                </h3>
                <ul>
                  {busy.length === 0 && <li className="sr-only">{t('agenda.salaLibre')}</li>}
                  {busy.map((s) => (
                    <li
                      key={s.inicio}
                      title={`${formatTime(s.inicio, tz)}–${formatTime(s.fin, tz)}`}
                      style={{ '--inicio': s.span.inicio - first * 60, '--duracion': s.span.fin - s.span.inicio } as CSSProperties}>
                      <span>{formatTime(s.inicio, tz)}–</span>
                      <span>{formatTime(s.fin, tz)}</span>
                    </li>
                  ))}
                </ul>
              </section>
            )
          })}
        </div>
      </div>
    </>
  )
}
