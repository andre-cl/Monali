import { useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

import { api } from '../api/client'
import { AppointmentPanel } from '../agenda/AppointmentPanel'
import { useLocations, useOrg, useTypes } from '../agenda/data'
import { Floating } from '../ui/Floating'
import { formatDate, formatDay, formatMonthYear, formatTime } from '../ui/format'
import { Empty, LoadError, Skeleton } from '../ui/forms'
import '../ui/ui.css'
import './MyDay.css'
import type { BloqueMiDia } from '../dashboard/panel'
import { AppointmentMenu } from './AppointmentMenu'
import { isLive, moments, until, type Appointment } from './moments'
import { scrollHint } from './scrollHint'
import { TestButton } from './TestButton'
import { WeekView } from './WeekView'

interface Day {
  citas: Appointment[]
  alertas?: unknown[] // solo llega a los roles clínicos: es la señal del rol, ya no se muestra
  borradores?: { expediente: string; nota: string; actualizada: string; paciente_nombre: string }[]
  borradores_total?: number
  tareas_vencidas?: { expediente: string; tarea: string; fecha_limite: string; paciente_nombre: string }[]
}

/** La hora, al medio minuto: el «En 25 min» avanza sin recargar. */
function useNow() {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 30_000)
    return () => clearInterval(id)
  }, [])
  return now
}

/** Un bloque de lo que antes era «Mi día». Todos comparten la consulta de /api/mi-dia. */
export function MiDiaBloque({ id }: { id: BloqueMiDia }) {
  const { t } = useTranslation()
  const now = useNow()
  // Siempre fresco al abrirlo: lo que se firmó o agendó hace un momento debe aparecer.
  const day = useQuery({ queryKey: ['mi-dia'], queryFn: () => api<Day>('/api/mi-dia'), staleTime: 0, refetchOnMount: 'always' })
  const org = useOrg()
  const [open, setOpen] = useState<string | null>(null)
  const types = useTypes()
  const rooms = useLocations()
  const typeOf = new Map(types.data?.map((x) => [x.id, x]))
  const roomName = new Map(rooms.data?.flatMap((l) => l.salas).map((s) => [s.id, s.nombre]))

  if (day.isPending) return <Skeleton rows={3} />
  if (day.isError) return <LoadError error={day.error} onRetry={() => void day.refetch()} />
  const d = day.data
  const clinical = d.alertas !== undefined
  const moment = moments(d.citas, now)
  const upcoming = d.citas.map((c, i) => [c, moment[i]] as const).filter(([, m]) => m !== 'pasada')
  const past = d.citas.filter((_, i) => moment[i] === 'pasada')
  const remaining = upcoming.filter(([c]) => isLive(c)).length

  const duration = (minutes: number) =>
    minutes >= 60 ? t('miDia.horasMinutos', { h: Math.floor(minutes / 60), m: minutes % 60 }) : t('miDia.minutos', { m: minutes })

  const details = (c: Appointment) => {
    const type = typeOf.get(c.tipo)
    // La modalidad real de la cita la da la sala: un tipo «ambas» se decide en cada cita.
    const kind = type && t('agenda.tipoOpcion', { nombre: type.nombre, modalidad: t(c.sala ? 'agenda.presencial' : 'agenda.enLinea'), minutos: type.duracion })
    return [kind, c.sala ? roomName.get(c.sala) : null, t(`miDia.estado.${c.estado}`)].filter(Boolean).join(' · ')
  }
  const tz = org.data?.zona_horaria
  // Del día recién leído: tras marcarla, el panel muestra su estado nuevo.
  const opened = d.citas.find((c) => c.uid === open)
  // La hora como en la agenda: en la zona de la organización, no en la del navegador.
  const at = (iso: string) => formatTime(iso, tz || undefined)
  // El botón de la hora se estira sobre toda la fila (MyDay.css): clic en la cita → su panel, flotando sobre Inicio.
  const hours = (c: Appointment) => (
    <button
      type="button"
      className="dia-cita-hora dia-cita-abrir"
      onClick={() => setOpen(c.uid)}
      aria-label={t('miDia.abrirCita', { nombre: c.paciente_nombre, hora: at(c.inicio) })}
    >
      <time className="dia-cita-inicio" dateTime={c.inicio}>
        {at(c.inicio)}
      </time>
      <time className="dia-cita-fin" dateTime={c.fin}>
        –{at(c.fin)}
      </time>
    </button>
  )
  const patientLink = (c: Appointment) => (
    <Link className="dia-cita-paciente" to={c.expedientes?.[0] ? `/expedientes/${c.expedientes[0]}` : `/pacientes/${c.paciente}`}>
      {c.paciente_nombre}
    </Link>
  )
  // Mi nota de hoy en ese expediente; si no hay, escribir una.
  const noteLink = (c: Appointment) => {
    if (c.nota) {
      return (
        <Link className="boton-secundario" to={`/expedientes/${c.nota.expediente}/notas/${c.nota.uid}`}>
          {t(c.nota.firmada ? 'miDia.verNota' : 'miDia.continuarBorrador')}
        </Link>
      )
    }
    // Una cita cancelada o a la que no llegó no pide nota.
    return c.expedientes?.[0] && isLive(c) ? (
      <Link className="boton-secundario" to={`/expedientes/${c.expedientes[0]}/notas/nueva`}>
        {t('miDia.escribirNota')}
      </Link>
    ) : null
  }

  // Un expediente con la forma de una cita: la fecha en lugar de la hora y toda la fila como enlace.
  const recordRow = (key: string, to: string, iso: string, name: string, detail?: string) => (
    <li key={key} className="dia-cita">
      <time className="dia-cita-hora" dateTime={iso}>
        <span className="dia-cita-inicio">{formatDay(iso)}</span>
        <span className="dia-cita-fin">{formatMonthYear(iso)}</span>
      </time>
      <span>
        <Link className="dia-cita-paciente dia-cita-abrir" to={to}>
          {name}
        </Link>
        {detail && <span className="detalle">{detail}</span>}
      </span>
    </li>
  )

  // La cita se atiende sin salir de Inicio: el mismo panel que en la agenda.
  const ventana = (
    <Floating open={opened !== undefined} onClose={() => setOpen(null)} aria-labelledby="contexto-titulo">
      {opened && tz && (
        <AppointmentPanel
          appointment={opened}
          type={types.data?.find((x) => x.id === opened.tipo)}
          therapist={undefined}
          locations={rooms.data ?? []}
          timeZone={tz}
        />
      )}
    </Floating>
  )

  if (id === 'citas_hoy')
    return (
      <section className="plano plano-hoy carta" aria-labelledby="proximas">
        <h2 id="proximas" className="carta-titulo">
          {t('miDia.citasHoy')}
          {remaining > 0 && <span className="dia-contador">{t('miDia.quedan', { count: remaining })}</span>}
        </h2>
        {/* Se desplaza por dentro, bajo su título. Enfocable para el teclado. */}
        <div className="plano-desplaza" ref={scrollHint} tabIndex={0} role="region" aria-labelledby="proximas">
          {upcoming.length === 0 ? (
            <Empty>{d.citas.length === 0 ? t('miDia.sinCitas') : t('miDia.terminado', { count: past.length })}</Empty>
          ) : (
            <ol className="dia">
              {upcoming.map(([c, m]) => {
                const left = m === 'ahora' || m === 'siguiente' ? until(c, now) : null
                return (
                  <li key={c.uid} className="dia-cita" data-momento={m}>
                    {hours(c)}
                    <span>
                      {patientLink(c)}
                      {left && <span className="dia-cita-falta">{t(`miDia.${left.key}`, { tiempo: duration(left.minutes) })}</span>}
                      <span className="detalle">{details(c)}</span>
                    </span>
                    {clinical && <span className="dia-cita-nota">{c.prueba ? <TestButton appointment={c} /> : noteLink(c)}</span>}
                    {tz && <AppointmentMenu appointment={c} timeZone={tz} />}
                  </li>
                )
              })}
            </ol>
          )}
        </div>
        {ventana}
      </section>
    )

  if (id === 'ya_pasaron')
    return (
      <section className="plano plano-pasadas carta" ref={scrollHint} aria-labelledby="pasadas">
        <h2 id="pasadas" className="carta-titulo">
          {t('miDia.pasadas')}
        </h2>
        {past.length === 0 ? (
          <Empty>{t('miDia.sinPasadas')}</Empty>
        ) : (
          <ol className="dia">
            {past.map((c) => (
              <li key={c.uid} className="dia-cita" data-momento="pasada">
                {hours(c)}
                <span>
                  {patientLink(c)}
                  <span className="detalle">{details(c)}</span>
                </span>
                {clinical && <span className="dia-cita-nota">{c.prueba ? <TestButton appointment={c} /> : noteLink(c)}</span>}
                {tz && <AppointmentMenu appointment={c} timeZone={tz} />}
              </li>
            ))}
          </ol>
        )}
        {ventana}
      </section>
    )

  if (id === 'semana')
    return org.data ? (
      <div className="plano plano-semana" ref={scrollHint}>
        <WeekView tz={org.data.zona_horaria} />
      </div>
    ) : null

  if (!clinical) return null
  if (id === 'notas_sin_firmar')
    return (
      <section className="plano plano-expedientes" ref={scrollHint} aria-labelledby="notas-sin-firmar">
        <h2 id="notas-sin-firmar">{t('miDia.borradores')}</h2>
        {d.borradores?.length ? (
          <>
            <ol className="dia">
              {d.borradores.map((b) =>
                recordRow(b.nota, `/expedientes/${b.expediente}/notas/${b.nota}`, b.actualizada, b.paciente_nombre, t('miDia.abrirNota')),
              )}
            </ol>
            {d.borradores_total! > d.borradores.length && <p>{t('miDia.borradoresMas', { n: d.borradores.length, total: d.borradores_total })}</p>}
          </>
        ) : (
          <Empty>{t('miDia.sinBorradores')}</Empty>
        )}
      </section>
    )

  return (
    <section className="plano plano-expedientes" ref={scrollHint} aria-labelledby="tareas-vencidas">
      <h2 id="tareas-vencidas">{t('miDia.vencidas')}</h2>
      {d.tareas_vencidas?.length ? (
        <ol className="dia">
          {d.tareas_vencidas.map((v) =>
            recordRow(v.tarea, `/expedientes/${v.expediente}`, v.fecha_limite, v.paciente_nombre, t('miDia.vence', { fecha: formatDate(v.fecha_limite) })),
          )}
        </ol>
      ) : (
        <Empty>{t('miDia.sinVencidas')}</Empty>
      )}
    </section>
  )
}
