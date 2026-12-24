import { useQueries, useQuery } from '@tanstack/react-query'
import { Button } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { api } from '../api/client'
import { useLabel } from '../notes/label'
import { downloadAttachment } from '../records/attachments'
import { decryptResult, openRemoteResult, resultRecordKeyId } from '../records/client'
import { formatDate } from '../ui/format'
import { EvolutionChart, type Point } from './EvolutionChart'
import { RemoteLinks } from './RemoteLinks'
import { versionQuery, type ResultOut } from './types'
import './assessments.css'
import { Empty } from '../ui/forms'

interface Props {
  uid: string
  keys: Map<string, Uint8Array>
  /** Los adjuntos del expediente: de ahí sale el sobre del nombre del escaneo de una prueba en papel. */
  adjuntos: { uid: string; meta: string }[]
  /** Puede revocar los links pendientes (los manda la cita de prueba, en Mi día). */
  canWrite: boolean
}

/** Pestaña Pruebas del expediente: solo lo ya aplicado (fase 8d). Aplicar una prueba es
 * una cita: se hace desde Mi día. */
export function AssessmentsPanel({ uid, keys, adjuntos, canWrite }: Props) {
  const { t } = useTranslation()
  // staleTime 0: un resultado remoto llega en cualquier momento; al volver a la pestaña se pide otra vez.
  const results = useQuery({ queryKey: ['resultados', uid], queryFn: () => api<ResultOut[]>(`/api/expedientes/${uid}/pruebas`), staleTime: 0 })
  const groups = new Map<number, ResultOut[]>()
  for (const r of results.data ?? []) groups.set(r.prueba, [...(groups.get(r.prueba) ?? []), r])

  return (
    <div className="panel">
      <p className="detalle">{t('pruebas.comoAplicar')}</p>
      {canWrite && <RemoteLinks uid={uid} />}
      {results.data?.length === 0 && <Empty>{t('pruebas.sinResultados')}</Empty>}
      {[...groups.values()].map((group) => (
        <TestHistory key={group[0].prueba} uid={uid} keys={keys} adjuntos={adjuntos} results={group} />
      ))}
    </div>
  )
}

/** Historial y gráfica de una prueba. Cada resultado se lee con la versión con que se aplicó;
 * las bandas salen de la versión más reciente aplicada. */
function TestHistory({ uid, keys, adjuntos, results }: { uid: string; keys: Map<string, Uint8Array>; adjuntos: Props['adjuntos']; results: ResultOut[] }) {
  const { t } = useTranslation()
  const label = useLabel()
  const versions = [...new Set(results.map((r) => r.version_prueba))]
  const defs = useQueries({ queries: versions.map((v) => versionQuery(results[0].prueba, v)) })
  const defOf = (v: number) => defs[versions.indexOf(v)]?.data
  const current = defOf(results[results.length - 1].version_prueba)
  if (!current) return null

  const opened = results.map((r) => {
    const key = keys.get(resultRecordKeyId(r.sobre))
    const open = r.origen === 'remota' ? openRemoteResult : decryptResult
    return { r, content: key ? open(key, uid, r.uid, r.sobre) : null }
  })
  const pointsOf = (scale: string): Point[] =>
    opened.flatMap(({ r, content }) => {
      const s = content?.puntajes[scale]
      return s ? [{ fecha: r.fecha, puntaje: s.puntaje, corte: s.corte }] : []
    })

  return (
    <section className="historial-prueba" aria-labelledby={`prueba-${results[0].prueba}`}>
      <h2 id={`prueba-${results[0].prueba}`}>{label(current.nombre)}</h2>
      {(current.escalas ?? [])
        .filter((s) => s.cortes?.length)
        .map((s) => (
          <EvolutionChart key={s.id} title={label(s.nombre)} cuts={s.cortes!} points={pointsOf(s.id)} />
        ))}
      <ol className="lista-simple">
        {[...opened].reverse().map(({ r, content }) => {
          const def = defOf(r.version_prueba)
          return (
            <li key={r.uid}>
              <span>
                <strong>{formatDate(r.fecha)}</strong>
                <span className="detalle">
                  {def?.escalas
                    ?.filter((s) => content?.puntajes[s.id])
                    .map((s) => {
                      const p = content!.puntajes[s.id]
                      const cut = p.corte === null ? '' : ` (${label(s.cortes?.[p.corte]?.etiqueta)})`
                      return ` · ${label(s.nombre)}: ${p.puntaje}${cut}`
                    })
                    .join('')}
                  {r.origen === 'remota' ? ` · ${t('pruebas.remota')}` : ''}
                  {r.origen === 'papel' ? ` · ${t('pruebas.enPapel')}` : ''}
                </span>
                {def?.reactivos
                  .filter((item) => item.tipo === 'texto' && typeof content?.respuestas[item.id] === 'string' && content.respuestas[item.id])
                  .map((item) => (
                    <span key={item.id} className="respuesta-texto">
                      <strong>{label(item.texto)}:</strong> {content!.respuestas[item.id] as string}
                    </span>
                  ))}
              </span>
              {r.adjunto && adjuntos.some((a) => a.uid === r.adjunto) && (
                <Button className="boton-secundario" onPress={() => void downloadAttachment(keys, uid, adjuntos.find((a) => a.uid === r.adjunto)!)}>
                  {t('pruebas.verArchivo')}
                  <span className="sr-only"> {formatDate(r.fecha)}</span>
                </Button>
              )}
              {r.con_alerta && (
                <span className="etiqueta-estado" data-tono="alerta">
                  {t('pruebas.alerta', {
                    reactivos: (content?.alertas ?? []).map((id) => def?.reactivos.findIndex((x) => x.id === id) ?? -1).map((i) => i + 1).join(', '),
                  })}
                </span>
              )}
            </li>
          )
        })}
      </ol>
    </section>
  )
}
