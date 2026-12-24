import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { Button, Menu, MenuItem, MenuTrigger, Popover } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { addDays } from '../agenda/dates'
import { roomNames, useLocations, useTherapists } from '../agenda/data'
import { api } from '../api/client'
import { formatMonthYear, formatNumber } from '../ui/format'
import { Empty, LoadError, Skeleton } from '../ui/forms'
import { csv, escala, type Resumen, type Serie } from './panel'

// Gráficas del panel (fase 11f): SVG propio como EvolutionChart (fase 8), cada una con su
// tabla equivalente y su CSV en su menú ⋮. Los valores nunca son negativos (cobrado, gastos, horas): el eje empieza en 0.

interface Fila {
  etiqueta: string
  valores: (number | null)[]
}

const W = 640
const PAD = { left: 84, right: 16, top: 12, bottom: 28 }

function descargar(nombre: string, texto: string) {
  // BOM para que Excel lea los acentos como UTF-8.
  const url = URL.createObjectURL(new Blob(['﻿', texto], { type: 'text/csv;charset=utf-8' }))
  Object.assign(document.createElement('a'), { href: url, download: `${nombre}.csv` }).click()
  URL.revokeObjectURL(url)
}

function Lineas({ filas, formato }: { filas: Fila[]; formato: (v: number) => string }) {
  const H = 240
  const max = escala(filas.map((f) => f.valores))
  const innerW = W - PAD.left - PAD.right
  const innerH = H - PAD.top - PAD.bottom
  const x = (i: number) => PAD.left + (filas.length === 1 ? innerW / 2 : (i / (filas.length - 1)) * innerW)
  const y = (v: number | null) => PAD.top + (1 - (v ?? 0) / max) * innerH
  const cada = Math.ceil(filas.length / 6) // a lo más 6 meses rotulados, para que no se encimen
  const series = filas[0]?.valores.map((_, s) => s) ?? []
  return (
    <>
      <line className="eje-linea" x1={PAD.left} x2={W - PAD.right} y1={y(0)} y2={y(0)} />
      {max > 1 && ( // todo en cero: el tope de 1 es solo para no dividir entre cero, no se rotula
        <text className="eje" x={PAD.left - 6} y={y(max)} textAnchor="end" dominantBaseline="middle">
          {formato(max)}
        </text>
      )}
      <text className="eje" x={PAD.left - 6} y={y(0)} textAnchor="end" dominantBaseline="middle">
        {formato(0)}
      </text>
      {filas.map((f, i) =>
        i === filas.length - 1 || (i % cada === 0 && filas.length - 1 - i >= cada) ? (
          <text key={i} className="eje" x={x(i)} y={H - 8} textAnchor="middle">
            {f.etiqueta}
          </text>
        ) : null,
      )}
      {series.map((s) => (
        <g key={s} className={`serie-${s}`}>
          <polyline className="trazo" points={filas.map((f, i) => `${x(i)},${y(f.valores[s])}`).join(' ')} />
          {filas.map((f, i) =>
            // Círculo para la primera serie, cuadro para la segunda: no depende solo del color.
            s === 0 ? <circle key={i} className="marca" cx={x(i)} cy={y(f.valores[s])} r={4} /> : <rect key={i} className="marca" x={x(i) - 4} y={y(f.valores[s]) - 4} width={8} height={8} />,
          )}
        </g>
      ))}
    </>
  )
}

function Barras({ filas, formato }: { filas: Fila[]; formato: (v: number) => string }) {
  const max = escala(filas.map((f) => f.valores))
  const n = filas[0]?.valores.length ?? 0
  const alto = 18 + n * 16 + 10 // etiqueta encima, una barra por serie y aire
  const ancho = W - 100 // lo que queda a la derecha es para el valor
  return (
    <>
      {filas.map((f, i) => (
        <g key={i} transform={`translate(0 ${i * alto})`}>
          <text className="eje" x={0} y={12}>
            {f.etiqueta}
          </text>
          {f.valores.map((v, s) => (
            <g key={s} className={`serie-${s}`}>
              <rect className="barra" x={0} y={18 + s * 16} width={Math.max(1, ((v ?? 0) / max) * ancho)} height={12} />
              <text className="eje" x={((v ?? 0) / max) * ancho + 6} y={18 + s * 16 + 6} dominantBaseline="middle">
                {v === null ? '—' : formato(v)}
              </text>
            </g>
          ))}
        </g>
      ))}
    </>
  )
}

/** Barras o líneas con la leyenda en texto; su ⋮ la cambia por la misma información en tabla o baja el CSV. */
export function Grafica({
  titulo,
  tipo,
  columna,
  series,
  filas,
  formato,
  archivo,
  conTitulo = false,
}: {
  titulo: string
  tipo: 'barras' | 'lineas'
  columna: string
  series: string[]
  filas: Fila[]
  formato: (v: number) => string
  archivo: string
  /** Visible cuando un widget tiene varias gráficas (evolución por prueba); si no, basta el h2. */
  conTitulo?: boolean
}) {
  const { t } = useTranslation()
  const id = useId()
  const [tabla, setTabla] = useState(false)
  // Todo en cero o vacío no es una gráfica: es un mes sin datos.
  if (!filas.some((f) => f.valores.some((v) => v))) return <Empty>{t('panel.sinDatos')}</Empty>
  const H = tipo === 'lineas' ? 240 : filas.length * (18 + series.length * 16 + 10)
  return (
    <figure className="grafica">
      <div className="grafica-cabeza">
        {conTitulo && <figcaption>{titulo}</figcaption>}
        <MenuTrigger>
          <Button className="widget-menu-boton" aria-label={t('panel.opcionesGrafica', { nombre: titulo })}>
            <span aria-hidden="true">⋮</span>
          </Button>
          <Popover className="nuevo-menu widget-menu" placement="bottom end">
            <Menu
              aria-label={t('panel.opcionesGrafica', { nombre: titulo })}
              onAction={(key) => {
                if (key === 'tabla') setTabla((v) => !v)
                else descargar(archivo, csv([columna, ...series], filas.map((f) => [f.etiqueta, ...f.valores.map((v) => v ?? '')])))
              }}
            >
              <MenuItem id="tabla">{t(tabla ? 'panel.verGrafica' : 'panel.verTabla')}</MenuItem>
              <MenuItem id="csv">{t('panel.csv')}</MenuItem>
            </Menu>
          </Popover>
        </MenuTrigger>
      </div>
      {tabla ? (
        <div className="tabla-desplazable" role="region" aria-label={t('panel.tabla', { nombre: titulo })} tabIndex={0}>
          <table className="tabla">
            <thead>
              <tr>
                <th scope="col">{columna}</th>
                {series.map((s) => (
                  <th key={s} scope="col">
                    {s}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {filas.map((f, i) => (
                <tr key={i}>
                  <th scope="row">{f.etiqueta}</th>
                  {f.valores.map((v, j) => (
                    <td key={j}>{v === null ? '—' : formato(v)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <>
          <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={titulo} aria-describedby={`${id}-desc`}>
            <desc id={`${id}-desc`}>{t('panel.graficaDesc', { n: filas.length })}</desc>
            {tipo === 'lineas' ? <Lineas filas={filas} formato={formato} /> : <Barras filas={filas} formato={formato} />}
          </svg>
          {series.length > 1 && (
            <ul className="leyenda">
              {series.map((s, i) => (
                <li key={s} className={`serie-${i}`}>
                  <span className="muestra" aria-hidden="true" />
                  {s}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </figure>
  )
}

const num = (v: string | null) => (v === null ? null : Number(v))

function SerieMensual({ titulo, mes }: { titulo: string; mes: string }) {
  const { t } = useTranslation()
  const serie = useQuery({
    queryKey: ['serie', mes],
    queryFn: () => api<Serie>(`/api/finanzas/serie?hasta=${mes}&meses=12`),
    placeholderData: keepPreviousData,
    refetchOnMount: 'always', // al volver a Inicio, como el resumen (Subpanel.tsx)
  })
  if (serie.isError) return <LoadError error={serie.error} onRetry={() => void serie.refetch()} />
  if (!serie.data) return <Skeleton rows={3} />
  const { moneda, meses } = serie.data
  return (
    <Grafica
      titulo={titulo}
      tipo="lineas"
      columna={t('panel.mes')}
      series={[t('panel.widgets.cobrado'), t('panel.widgets.gastos')]}
      filas={meses.map((m) => ({ etiqueta: formatMonthYear(`${m.mes}-01T12:00:00`), valores: [num(m.cobrados), num(m.gastos)] }))}
      formato={(v) => formatNumber(v, { style: 'currency', currency: moneda })}
      archivo={`monali-cobrado-y-gastos-${mes}`}
    />
  )
}

function Ocupacion({ titulo, periodo, resumen }: { titulo: string; periodo: string; resumen: Resumen }) {
  const { t } = useTranslation()
  const nombres = roomNames(useLocations().data)
  return (
    <Grafica
      titulo={titulo}
      tipo="barras"
      columna={t('panel.sala')}
      series={[t('panel.horas')]}
      filas={resumen.ocupacion.map((o) => ({ etiqueta: nombres.get(o.sala) ?? '—', valores: [o.horas] }))}
      formato={(v) => t('panel.horasValor', { n: formatNumber(v, { maximumFractionDigits: 1 }) })}
      archivo={`monali-ocupacion-${periodo}`}
    />
  )
}

function PorTerapeuta({ titulo, periodo, resumen }: { titulo: string; periodo: string; resumen: Resumen }) {
  const { t } = useTranslation()
  const nombres = new Map(useTherapists().data?.map((x) => [x.id, x.nombre]))
  return (
    <Grafica
      titulo={titulo}
      tipo="barras"
      columna={t('panel.terapeuta')}
      series={[t('panel.widgets.cobrado'), t('panel.widgets.pendiente')]}
      filas={(resumen.por_terapeuta ?? []).map((p) => ({ etiqueta: nombres.get(p.terapeuta) ?? '—', valores: [num(p.cobrados), num(p.pendientes)] }))}
      formato={(v) => formatNumber(v, { style: 'currency', currency: resumen.moneda })}
      archivo={`monali-por-terapeuta-${periodo}`}
    />
  )
}

/** El widget de gráfica `id` del periodo [desde, hasta) ('AAAA-MM-DD'). `resumen` es el de ese periodo. */
export function WidgetGrafica({ id, desde, hasta, resumen }: { id: string; desde: string; hasta: string; resumen: Resumen | undefined }) {
  const { t } = useTranslation()
  const titulo = t(`panel.widgets.${id}`)
  const ultimo = addDays(hasta, -1)
  // La serie siempre va por mes (porSemana): termina en el mes del último día del periodo.
  if (id === 'serie_mensual') return <SerieMensual titulo={titulo} mes={ultimo.slice(0, 7)} />
  if (!resumen) return <Skeleton rows={3} />
  if (id === 'ocupacion') return <Ocupacion titulo={titulo} periodo={`${desde}_${ultimo}`} resumen={resumen} />
  return <PorTerapeuta titulo={titulo} periodo={`${desde}_${ultimo}`} resumen={resumen} />
}
