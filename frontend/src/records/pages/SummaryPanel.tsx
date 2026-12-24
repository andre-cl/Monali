import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { Button } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

import { api } from '../../api/client'
import type { ResultOut } from '../../assessments/types'
import { formatDate } from '../../ui/format'
import { attachmentMeta } from '../attachments'
import { decryptNote, decryptSection, decryptTask, noteSignatureStatus, type NoteOut } from '../client'
import { keyOf, type RecordDetail } from '../useRecord'
import type { ConsentOut } from './ConsentsPanel'

const CUT = 220

interface Props {
  detail: RecordDetail
  keys: Map<string, Uint8Array>
  canWrite: boolean
  onOpen: (tab: string) => void
}

/** Pestaña Resumen: lo último de cada categoría. Las queries son las de cada pestaña (mismo caché);
 * el título de cada bloque abre su pestaña. */
export function SummaryPanel({ detail, keys, canWrite, onOpen }: Props) {
  const { t } = useTranslation()
  const uid = detail.uid
  const notes = useQuery({ queryKey: ['notas', uid], queryFn: () => api<NoteOut[]>(`/api/expedientes/${uid}/notas`) })
  const tasks = useQuery({ queryKey: ['tareas', uid], queryFn: () => api<{ uid: string; rev: number; sobre: string; estado: string; fecha_limite: string | null }[]>(`/api/expedientes/${uid}/tareas`) })
  const results = useQuery({ queryKey: ['resultados', uid], queryFn: () => api<ResultOut[]>(`/api/expedientes/${uid}/pruebas`), staleTime: 0 })
  const consents = useQuery({ queryKey: ['consentimientos', uid], queryFn: () => api<ConsentOut[]>(`/api/expedientes/${uid}/consentimientos`), staleTime: 0 })

  const block = (id: string, body: ReactNode) => (
    <section key={id} className="resumen-bloque" aria-labelledby={`resumen-${id}`}>
      <h2 id={`resumen-${id}`}>
        <Button className="resumen-titulo" onPress={() => onOpen(id)}>
          {t(`expediente.pestanas.${id}`)}
        </Button>
      </h2>
      {body}
    </section>
  )
  const empty = <p className="detalle">{t('expediente.vacio')}</p>
  const clip = (s: string) => <p className="resumen-texto">{s.length > CUT ? `${s.slice(0, CUT)}…` : s}</p>

  const note = notes.data?.at(-1)
  const noteKey = note && keyOf(keys, note.sobre)
  const noteText = noteKey ? Object.values(decryptNote(noteKey, uid, note.uid, note.rev, note.sobre).campos ?? {}).find((v) => typeof v === 'string' && v.trim()) : undefined

  const pending = (tasks.data ?? []).filter((x) => x.estado === 'pendiente')
  const task = pending.at(-1)
  const taskKey = task && keyOf(keys, task.sobre)

  const result = results.data?.at(-1)
  const consent = [...(consents.data ?? [])].sort((a, b) => a.firmado.localeCompare(b.firmado)).at(-1)
  const files = detail.adjuntos.filter((a) => !a.archivado).sort((a, b) => a.fecha.localeCompare(b.fecha))
  const file = files.at(-1)

  const section = (s: string) => {
    const entry = detail.secciones[s]
    const key = entry && keyOf(keys, entry.sobre)
    if (!entry) return empty
    if (!key) return <p>—</p>
    const data = decryptSection<Record<string, unknown>>(key, uid, s, entry.version, entry.sobre)
    if (s === 'diagnosticos') {
      const list = (data.diagnosticos as { codigo: string; descripcion: string }[] | undefined) ?? []
      return list.length ? (
        // Con scroll propio: tabIndex para alcanzarlo con teclado; el nombre es el del título del bloque.
        <ul className="lista-simple resumen-diagnosticos" tabIndex={0} aria-labelledby="resumen-diagnosticos">
          {list.map((d) => (
            <li key={d.codigo}>
              <strong>{d.codigo}</strong> {d.descripcion}
            </li>
          ))}
        </ul>
      ) : (
        empty
      )
    }
    // Lo escrito con otra forma (seed): sus valores de texto, seguidos.
    const text = typeof data.texto === 'string' ? data.texto : Object.values(data).filter((v) => typeof v === 'string').join(' · ')
    return (
      <>
        {text.trim() ? clip(text) : empty}
        <p className="detalle">{t('expediente.resumen.actualizado', { fecha: formatDate(entry.fecha) })}</p>
      </>
    )
  }

  return (
    <div className="panel resumen">
      {canWrite && (
        <Link className="boton" to={`/expedientes/${uid}/notas/nueva`} data-tour="nueva-nota">
          {t('expediente.notas.nueva')}
        </Link>
      )}
      <div className="resumen-rejilla">
        {block(
          'notas',
          note ? (
            <>
              <p className="linea-meta">
                <span>
                  {t(note.firmada ? 'expediente.notas.firmada' : 'expediente.notas.borrador')} · {formatDate(note.fecha_firma ?? note.actualizada)}
                </span>
                {note.con_alerta && (
                  <span className="etiqueta-estado" data-tono="alerta">
                    {t('expediente.notas.alerta')}
                  </span>
                )}
                {/* La firma se verifica aquí también: el resumen no puede ser más confiado que la lista. */}
                {note.firmada &&
                  {
                    ok: <span className="etiqueta-estado">{t('expediente.notas.firmaOk')}</span>,
                    mala: (
                      <span className="etiqueta-estado" data-tono="alerta">
                        {t('expediente.notas.firmaMala')}
                      </span>
                    ),
                    sin: <span className="detalle">{t('expediente.notas.sinFirma')}</span>,
                  }[noteSignatureStatus(note, uid)]}
              </p>
              {clip(typeof noteText === 'string' ? noteText : '—')}
              <Link to={`/expedientes/${uid}/notas/${note.uid}`}>{t('expediente.notas.abrir')}</Link>
            </>
          ) : (
            <p className="detalle">{t('expediente.notas.sinNotas')}</p>
          ),
        )}
        {block(
          'pruebas',
          result ? (
            <p>
              <strong>{result.clave}</strong> · {formatDate(result.fecha)}{' '}
              {result.con_alerta && (
                <span className="etiqueta-estado" data-tono="alerta">
                  {t('expediente.notas.alerta')}
                </span>
              )}
            </p>
          ) : (
            empty
          ),
        )}
        {block('siguiente_sesion', section('siguiente_sesion'))}
        {block(
          'consentimientos',
          consent ? (
            <p>
              <strong>{t(`expediente.consentimientos.tipos.${consent.tipo}`)}</strong> · {formatDate(consent.firmado)} ·{' '}
              {consent.revocado ? t('expediente.consentimientos.revocado', { fecha: formatDate(consent.revocado) }) : t('expediente.consentimientos.vigente')}
            </p>
          ) : (
            <p className="detalle">{t('expediente.consentimientos.ninguno')}</p>
          ),
        )}
        {block('contactos_emergencia', section('contactos_emergencia'))}
        {block(
          'tareas',
          task ? (
            <>
              {clip(taskKey ? decryptTask(taskKey, uid, task.uid, task.rev, task.sobre) : '—')}
              <p className="detalle">{t('expediente.resumen.pendientes', { count: pending.length })}</p>
            </>
          ) : (
            empty
          ),
        )}
        {block(
          'adjuntos',
          file ? (
            <>
              <p>{attachmentMeta(keys, uid, file)?.nombre ?? '—'}</p>
              <p className="detalle">
                {formatDate(file.fecha)} · {t('expediente.resumen.adjuntos', { count: files.length })}
              </p>
            </>
          ) : (
            empty
          ),
        )}
        {block('historia', section('historia'))}
        {block('diagnosticos', section('diagnosticos'))}
        {block('medicacion', section('medicacion'))}
      </div>
    </div>
  )
}
