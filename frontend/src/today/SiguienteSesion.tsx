import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

import { useOrg } from '../agenda/data'
import { api } from '../api/client'
import { useUnlocked } from '../app/session'
import type { Caja } from '../dashboard/acomodo'
import { decryptSection } from '../records/client'
import { keyOf, useRecord } from '../records/useRecord'
import { formatDateTime, formatTime } from '../ui/format'
import { Empty, LoadError, Notice, Skeleton } from '../ui/forms'
import type { Appointment } from './moments'

/** «Para la siguiente sesión» del paciente de mi siguiente cita: la próxima de hoy o, con
 * `alcance: 'proxima'`, la próxima de cualquier día. El servidor da la cita; aquí se descifra. */
export function WidgetSiguienteSesion({ caja }: { caja: Caja }) {
  const { t } = useTranslation()
  const alcance = caja.alcance ?? 'hoy'
  // Siempre fresco, como Mi día: lo recién agendado o anotado debe aparecer.
  const query = useQuery({
    queryKey: ['siguiente', alcance],
    queryFn: () => api<{ cita: Appointment | null }>(`/api/mi-dia/siguiente?alcance=${alcance}`),
    refetchOnMount: 'always',
  })
  const tz = useOrg().data?.zona_horaria || undefined
  if (query.isPending) return <Skeleton rows={2} />
  if (query.isError) return <LoadError error={query.error} onRetry={() => void query.refetch()} />
  const cita = query.data.cita
  if (!cita) return <Empty>{t(alcance === 'hoy' ? 'miDia.sinSiguiente' : 'miDia.sinProxima')}</Empty>
  const expediente = cita.expedientes?.[0]
  return (
    <>
      <p className="linea-meta">
        <strong>{cita.paciente_nombre}</strong>
        <span className="detalle">{alcance === 'hoy' ? formatTime(cita.inicio, tz) : formatDateTime(cita.inicio, tz)}</span>
      </p>
      {expediente ? <Anotado uid={expediente} /> : <p className="detalle">{t('miDia.sinExpediente')}</p>}
    </>
  )
}

function Anotado({ uid }: { uid: string }) {
  const { t } = useTranslation()
  const unlocked = useUnlocked()
  const { detail, keys } = useRecord(uid)
  if (detail.isPending) return <Skeleton rows={2} />
  if (detail.isError) return <LoadError error={detail.error} onRetry={() => void detail.refetch()} />
  const entry = detail.data.secciones.siguiente_sesion
  const key = entry && keyOf(keys, entry.sobre)
  let texto = ''
  if (key) {
    const data = decryptSection<Record<string, unknown>>(key, uid, 'siguiente_sesion', entry.version, entry.sobre)
    // Lo escrito con otra forma (seed): sus valores de texto, seguidos (como el Resumen del expediente).
    texto = typeof data.texto === 'string' ? data.texto : Object.values(data).filter((v) => typeof v === 'string').join(' · ')
  }
  return (
    <>
      {entry && !unlocked ? (
        <Notice kind="info">{t('miDia.bloqueadoSiguiente')}</Notice>
      ) : entry && !key ? (
        <p>—</p>
      ) : texto.trim() ? (
        <p className="resumen-texto">{texto}</p>
      ) : (
        <p className="detalle">{t('miDia.sinNotaSiguiente')}</p>
      )}
      <Link to={`/expedientes/${uid}`}>{t('miDia.abrirExpediente')}</Link>
    </>
  )
}
