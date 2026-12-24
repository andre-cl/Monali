import { useQueries, useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { api } from '../api/client'
import { useUnlocked } from '../app/session'
import { versionQuery, type ResultOut } from '../assessments/types'
import { keyring } from '../crypto/keyring'
import type { SignedGrant } from '../crypto/trust'
import { useLabel } from '../notes/label'
import { decryptResult, decryptSection, openRecordKeys, openRemoteResult, resultRecordKeyId } from '../records/client'
import { keyOf } from '../records/useRecord'
import { formatMonthYear, formatNumber } from '../ui/format'
import { Empty, Field, LoadError, Notice, Skeleton } from '../ui/forms'
import { contarDiagnosticos, evolucionPromedio, type Diagnostico, type Puntajes } from './clinico'
import { Grafica } from './Graficas'

// Widgets clínicos (fase 11g): /api/panel/clinico trae los sobres de mis expedientes y aquí se
// descifran y se cuentan. Un sobre que no abre (llave rotada sin entrega) se omite, como en la exportación.

interface Expediente {
  uid: string
  llaves: (SignedGrant & { version: number })[]
  diagnosticos: { version: number; sobre: string } | null
  resultados: ResultOut[]
}

const intenta = <T,>(fn: () => T): T | null => {
  try {
    return fn()
  } catch {
    return null
  }
}

/** Recorre las páginas de /api/panel/clinico (200 expedientes cada una) y las junta. */
async function todasLasPaginas() {
  const expedientes: Expediente[] = []
  for (let despues: number | null = 0; despues !== null; ) {
    const page: { expedientes: Expediente[]; siguiente: number | null } = await api(`/api/panel/clinico?despues=${despues}`)
    expedientes.push(...page.expedientes)
    despues = page.siguiente
  }
  return { expedientes }
}

function useClinico() {
  const unlocked = useUnlocked()
  const query = useQuery({ queryKey: ['panel-clinico'], queryFn: todasLasPaginas })
  const datos = useMemo(() => {
    const me = keyring.current()
    if (!query.data || !me || !unlocked) return null
    const diagnosticos: Diagnostico[][] = []
    const puntajes: (Puntajes & { version: number })[] = []
    for (const exp of query.data.expedientes) {
      const keys = intenta(() => openRecordKeys(exp.llaves, me, me.trust)) ?? new Map<string, Uint8Array>()
      const dx = exp.diagnosticos
      const k = dx && keyOf(keys, dx.sobre)
      const abierto = k && intenta(() => decryptSection<{ diagnosticos?: Diagnostico[] }>(k, exp.uid, 'diagnosticos', dx.version, dx.sobre))
      if (abierto) diagnosticos.push(abierto.diagnosticos ?? [])
      for (const r of exp.resultados) {
        const key = keys.get(resultRecordKeyId(r.sobre))
        const open = r.origen === 'remota' ? openRemoteResult : decryptResult
        const c = key && intenta(() => open(key, exp.uid, r.uid, r.sobre))
        if (c) puntajes.push({ prueba: r.prueba, version: r.version_prueba, fecha: r.fecha, puntajes: c.puntajes })
      }
    }
    return { diagnosticos, puntajes }
  }, [query.data, unlocked])
  return { query, datos, unlocked }
}

function Alertas() {
  const { t } = useTranslation()
  const tablero = useQuery({ queryKey: ['tablero'], queryFn: () => api<{ alertas: unknown[] }>('/api/tablero') })
  if (tablero.isError) return <LoadError error={tablero.error} onRetry={() => void tablero.refetch()} />
  if (!tablero.data) return <Skeleton rows={1} />
  return (
    <>
      <p className="widget-valor">{formatNumber(tablero.data.alertas.length)}</p>
      <p className="widget-comparacion" title={t('panel.alertasDetalle')}>
        {t('panel.alertasDetalle')}
      </p>
    </>
  )
}

function Diagnosticos({ titulo, lista }: { titulo: string; lista: Diagnostico[][] }) {
  const { t } = useTranslation()
  return (
    <Grafica
      titulo={titulo}
      tipo="barras"
      columna={t('panel.diagnostico')}
      series={[t('panel.expedientes')]}
      filas={contarDiagnosticos(lista).map((d) => ({ etiqueta: `${d.codigo} ${d.descripcion}`, valores: [d.n] }))}
      formato={(v) => formatNumber(v)}
      archivo="monali-diagnosticos-frecuentes"
    />
  )
}

function Evolucion({ puntajes }: { puntajes: (Puntajes & { version: number })[] }) {
  const { t } = useTranslation()
  const label = useLabel()
  // Los nombres de la prueba y sus escalas salen de la versión más reciente aplicada.
  const ultima = new Map<number, number>()
  for (const p of puntajes) ultima.set(p.prueba, Math.max(p.version, ultima.get(p.prueba) ?? 0))
  const pruebas = [...ultima.entries()]
  const defs = useQueries({ queries: pruebas.map(([id, v]) => versionQuery(id, v)) })
  const defOf = (id: number) => defs[pruebas.findIndex(([x]) => x === id)]?.data
  const [q, setQ] = useState('')
  const series = evolucionPromedio(puntajes)
  if (series.length === 0) return <Empty>{t('panel.sinDatos')}</Empty>
  // Sin acentos ni mayúsculas: «phq» encuentra «PHQ-9», «ansiedad» encuentra «Ansiedad».
  const plano = (s: string) => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
  const graficas = series.flatMap((s) => {
    const def = defOf(s.prueba)
    const key = `${s.prueba}:${s.escala}`
    if (!def) return [<Skeleton key={key} rows={2} />]
    const escala = def.escalas?.find((e) => e.id === s.escala)
    const titulo = escala ? `${label(def.nombre)} · ${label(escala.nombre)}` : label(def.nombre)
    if (!plano(titulo).includes(plano(q.trim()))) return []
    return [
      <Grafica
        key={key}
        titulo={titulo}
        tipo="lineas"
        columna={t('panel.mes')}
        series={[t('panel.promedio')]}
        filas={s.meses.map((m) => ({ etiqueta: formatMonthYear(`${m.mes}-01T12:00:00`), valores: [m.promedio] }))}
        formato={(v) => formatNumber(v, { maximumFractionDigits: 1 })}
        archivo={`monali-evolucion-${def.clave}-${s.escala}`}
        conTitulo
      />,
    ]
  })
  return (
    <>
      <div className="buscador" role="search">
        <Field label={t('panel.buscarPrueba')} type="search" value={q} onChange={setQ} autoComplete="off" />
      </div>
      {graficas.length ? <div className="grafica-lista">{graficas}</div> : <Empty>{t('panel.sinCoincidencias')}</Empty>}
    </>
  )
}

/** Un widget clínico. Cuenta solo los expedientes de los que tengo llave, de todos los meses. */
export function WidgetClinico({ id }: { id: string }) {
  return id === 'alertas_activas' ? <Alertas /> : <Estadistica id={id} />
}

function Estadistica({ id }: { id: string }) {
  const { t } = useTranslation()
  const { query, datos, unlocked } = useClinico()
  if (!unlocked) return <Notice kind="info">{t('panel.bloqueado')}</Notice>
  if (query.isError) return <LoadError error={query.error} onRetry={() => void query.refetch()} />
  if (!datos) return <Skeleton rows={3} />
  return (
    <>
      <p className="widget-comparacion">{t('panel.alcanceClinico')}</p>
      {id === 'diagnosticos_frecuentes' ? <Diagnosticos titulo={t(`panel.widgets.${id}`)} lista={datos.diagnosticos} /> : <Evolucion puntajes={datos.puntajes} />}
    </>
  )
}
