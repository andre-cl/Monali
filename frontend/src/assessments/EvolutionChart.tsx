import { useId } from 'react'
import { useTranslation } from 'react-i18next'

import { useLabel } from '../notes/label'
import { formatDate } from '../ui/format'
import type { AssessmentCut } from './score'

export interface Point {
  fecha: string
  puntaje: number
  corte: number | null
}

const W = 640
const H = 240
const PAD = { left: 40, right: 150, top: 12, bottom: 28 }

/** Evolución de una escala: bandas de sus puntos de corte, línea de puntajes y la misma
 * información en una tabla (quien no ve la gráfica no pierde nada). SVG propio, sin biblioteca. */
export function EvolutionChart({ title, cuts, points }: { title: string; cuts: AssessmentCut[]; points: Point[] }) {
  const { t } = useTranslation()
  const label = useLabel()
  const id = useId()
  const min = cuts[0].desde
  const max = cuts[cuts.length - 1].hasta
  const innerW = W - PAD.left - PAD.right
  const innerH = H - PAD.top - PAD.bottom
  const y = (v: number) => PAD.top + ((max - Math.min(max, Math.max(min, v))) / (max - min || 1)) * innerH
  const x = (i: number) => PAD.left + (i / (points.length - 1)) * innerW
  // Los cortes son enteros contiguos: cada banda llega hasta medio punto del siguiente.
  const band = (c: AssessmentCut) => ({ top: y(c.hasta + 0.5), bottom: y(c.desde - 0.5) })
  const cutLabel = (p: Point) => (p.corte === null ? '' : label(cuts[p.corte]?.etiqueta))

  return (
    <figure className="evolucion">
      <figcaption id={`${id}-titulo`}>{title}</figcaption>
      {/* Un solo punto no es una evolución: lo dice, y la tabla de abajo trae el dato. */}
      {points.length < 2 ? (
        <p className="detalle">{t('pruebas.graficaUnPunto')}</p>
      ) : (
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-labelledby={`${id}-titulo ${id}-desc`}>
          <desc id={`${id}-desc`}>{t('pruebas.graficaDesc', { n: points.length })}</desc>
          {cuts.map((c, i) => {
            const b = band(c)
            return (
              <g key={i}>
                <rect className="banda" x={PAD.left} y={b.top} width={innerW} height={b.bottom - b.top} style={{ fillOpacity: 0.06 + (0.3 * i) / Math.max(1, cuts.length - 1) }} />
                <text className="banda-etiqueta" x={W - PAD.right + 8} y={(b.top + b.bottom) / 2} dominantBaseline="middle">
                  {label(c.etiqueta)}
                </text>
                <text className="eje" x={PAD.left - 6} y={y(c.desde)} textAnchor="end" dominantBaseline="middle">
                  {c.desde}
                </text>
              </g>
            )
          })}
          <text className="eje" x={PAD.left - 6} y={y(max)} textAnchor="end" dominantBaseline="middle">
            {max}
          </text>
          <text className="eje" x={x(0)} y={H - 8} textAnchor="start">
            {formatDate(points[0].fecha)}
          </text>
          <text className="eje" x={x(points.length - 1)} y={H - 8} textAnchor="end">
            {formatDate(points[points.length - 1].fecha)}
          </text>
          <polyline className="linea" points={points.map((p, i) => `${x(i)},${y(p.puntaje)}`).join(' ')} />
          {points.map((p, i) => (
            <circle key={i} className="punto" cx={x(i)} cy={y(p.puntaje)} r={5}>
              <title>{`${formatDate(p.fecha)}: ${p.puntaje} · ${cutLabel(p)}`}</title>
            </circle>
          ))}
        </svg>
      )}
      <div className="tabla-desplazable" role="region" aria-label={t('pruebas.tabla', { escala: title })} tabIndex={0}>
        <table className="tabla">
          <thead>
            <tr>
              <th scope="col">{t('pruebas.fecha')}</th>
              <th scope="col">{t('pruebas.puntaje')}</th>
              <th scope="col">{t('pruebas.interpretacion')}</th>
            </tr>
          </thead>
          <tbody>
            {points.map((p, i) => (
              <tr key={i}>
                <td>{formatDate(p.fecha)}</td>
                <td>{p.puntaje}</td>
                <td>{cutLabel(p)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  )
}
