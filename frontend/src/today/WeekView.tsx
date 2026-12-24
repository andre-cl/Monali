import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

import { api } from '../api/client'
import '../agenda/agenda.css'
import { AppointmentPanel } from '../agenda/AppointmentPanel'
import { useLocations, useTherapists, useTypes, type Appointment } from '../agenda/data'
import { addDays, dayIn, dayLabel, weekStartOf } from '../agenda/dates'
import { Floating } from '../ui/Floating'
import { formatTime } from '../ui/format'
import { Skeleton } from '../ui/forms'

/** Lo que queda de la semana (de hoy al último día de la semana), cada día compacto hasta abrirlo: Mi día cabe en una pantalla. */
export function WeekView({ tz }: { tz: string }) {
  const { t, i18n } = useTranslation()
  const locale = i18n.language === 'en' ? 'en' : 'es-MX'
  const today = dayIn(new Date(), tz)
  const from = weekStartOf(today)
  const to = addDays(from, 7)
  // Misma llave que la vista semana de la agenda sin filtro: comparten caché.
  const appointments = useQuery({
    queryKey: ['citas', from, to, null],
    queryFn: () => api<Appointment[]>(`/api/agenda/citas?desde=${from}&hasta=${to}`),
  })
  const [open, setOpen] = useState<Appointment | null>(null)
  const types = useTypes()
  const therapists = useTherapists()
  const locations = useLocations()
  const days = Array.from({ length: 7 }, (_, i) => addDays(from, i)).filter((d) => d >= today)
  const byDay = new Map(days.map((d) => [d, (appointments.data ?? []).filter((a) => a.estado !== 'cancelada' && dayIn(a.inicio, tz) === d)]))

  return (
    <section aria-labelledby="semana-actual">
      <h2 id="semana-actual">{t('miDia.semana')}</h2>
      {appointments.isPending ? (
        <Skeleton rows={3} />
      ) : appointments.isError ? (
        <p role="alert">{t('app.error')}</p>
      ) : (
        <ul className="semana-lista">
          {days.map((d) => {
            const list = byDay.get(d)!
            const label = dayLabel(d, locale, { weekday: 'short', day: 'numeric' })
            return (
              <li key={d} className="semana-dia" data-hoy={d === today || undefined}>
                {list.length === 0 ? (
                  <p className="semana-renglon">
                    <span>{label}</span>
                    <span className="detalle">{t('agenda.libre')}</span>
                  </p>
                ) : (
                  <details>
                    <summary className="semana-renglon">
                      <span>{label}</span>
                      <span className="detalle">{t('agenda.sesiones', { count: list.length })}</span>
                    </summary>
                    <ul className="citas">
                      {list.map((a) => (
                        <li key={a.uid} aria-current={a.uid === open?.uid ? 'true' : undefined}>
                          <button type="button" className="cita" onClick={() => setOpen(a)}>
                            <span className="cita-hora">{formatTime(a.inicio, tz)}</span>
                            <span className="cita-paciente">{a.paciente_nombre}</span>
                          </button>
                        </li>
                      ))}
                    </ul>
                    <p>
                      <Link to={`/agenda?fecha=${d}`}>{t('miDia.verDia')}</Link>
                    </p>
                  </details>
                )}
              </li>
            )
          })}
        </ul>
      )}
      {/* La sesión se atiende sin salir de Mi día: el mismo panel que en la agenda, flotando. */}
      <Floating open={open !== null} onClose={() => setOpen(null)} aria-labelledby="contexto-titulo">
        {open && (
          <AppointmentPanel
            appointment={(appointments.data ?? []).find((a) => a.uid === open.uid) ?? open}
            type={types.data?.find((x) => x.id === open.tipo)}
            therapist={therapists.data?.find((x) => x.id === open.terapeuta)?.nombre}
            locations={locations.data ?? []}
            timeZone={tz}
          />
        )}
      </Floating>
    </section>
  )
}
