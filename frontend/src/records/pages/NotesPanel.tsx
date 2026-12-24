import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

import { api } from '../../api/client'
import { formatDay, formatMonthYear, formatTime } from '../../ui/format'
import { decryptNote, noteSignatureStatus, type NoteOut } from '../client'
import { keyOf } from '../useRecord'
import { Empty } from '../../ui/forms'

/** Línea de tiempo: notas firmadas (con su firma verificada) y mis borradores. */
export function NotesPanel({ uid, keys, canWrite }: { uid: string; keys: Map<string, Uint8Array>; canWrite: boolean }) {
  const { t } = useTranslation()
  const notes = useQuery({ queryKey: ['notas', uid], queryFn: () => api<NoteOut[]>(`/api/expedientes/${uid}/notas`) })
  const ordered = [...(notes.data ?? [])].reverse()

  return (
    <div className="panel">
      {canWrite && (
        <Link className="boton" to={`/expedientes/${uid}/notas/nueva`} data-tour="nueva-nota">
          {t('expediente.notas.nueva')}
        </Link>
      )}
      {ordered.length === 0 && <Empty>{t('expediente.notas.sinNotas')}</Empty>}
      <ol className="notas-lista">
        {ordered.map((note) => {
          const key = keyOf(keys, note.sobre)
          const content = key ? decryptNote(key, uid, note.uid, note.rev, note.sobre) : null
          const first = Object.values(content?.campos ?? {}).find((v) => typeof v === 'string' && v.trim()) as string | undefined
          const status = note.firmada ? noteSignatureStatus(note, uid) : null
          // La firmada se fecha cuando se firmó; el borrador, por su último guardado.
          const when = note.fecha_firma ?? note.actualizada
          return (
            <li key={note.uid} className="nota-plano" data-firmada={note.firmada}>
              <time className="nota-fecha" dateTime={when}>
                <span className="nota-dia">{formatDay(when)}</span>
                <span>{formatMonthYear(when)}</span>
                <span>{formatTime(when)}</span>
              </time>
              <div className="nota-cuerpo">
                <div className="linea-meta">
                  <span className="nota-estado">{t(note.firmada ? 'expediente.notas.firmada' : 'expediente.notas.borrador')}</span>
                  {note.con_alerta && (
                    <span className="etiqueta-estado" data-tono="alerta">
                      {t('expediente.notas.alerta')}
                    </span>
                  )}
                  {status === 'ok' && <span className="etiqueta-estado">{t('expediente.notas.firmaOk')}</span>}
                  {status === 'mala' && (
                    <span className="etiqueta-estado" data-tono="alerta">
                      {t('expediente.notas.firmaMala')}
                    </span>
                  )}
                  {status === 'sin' && <span className="detalle">{t('expediente.notas.sinFirma')}</span>}
                  {note.anexos.length > 0 && <span className="detalle">{t('expediente.notas.anexos', { n: note.anexos.length })}</span>}
                  {note.adjuntos.length > 0 && <span className="detalle">{t('expediente.notas.adjuntos', { n: note.adjuntos.length })}</span>}
                </div>
                <p className="nota-resumen">{first ? first.slice(0, 220) : '—'}</p>
                {/* El enlace cubre todo el plano (::after en record.css): se pulsa la nota entera. */}
                <Link className="nota-abrir" to={`/expedientes/${uid}/notas/${note.uid}`}>
                  {t('expediente.notas.abrir')}
                </Link>
              </div>
            </li>
          )
        })}
      </ol>
    </div>
  )
}
