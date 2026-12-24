// Subpanels de Inicio (fase 11e). El catálogo y quién ve qué viven en el servidor
// (/api/panel); aquí solo cómo se lee y se muestra cada id.
import { useQuery } from '@tanstack/react-query'
import type { CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'

import { addDays, weekStartOf } from '../agenda/dates'
import { api } from '../api/client'
import { mesMover, mesRango } from '../finance/finanzas'
import { formatCalendarDay, formatMonth } from '../ui/format'
import type { Caja, Periodo } from './acomodo'

/** Lo que trae /api/finanzas/resumen y usan los widgets. */
export interface Resumen {
  moneda: string
  ingresos: { cobrados: string; pendientes: string }
  gastos: string | null
  utilidad: string | null
  citas: { por_estado: Record<string, number>; tasa_no_asistio: number | null }
  pacientes: { nuevos: number; activos: number; inactivos: number }
  ocupacion: { sala: number; horas: number }[]
  por_terapeuta?: { terapeuta: number; cobrados: string; pendientes: string; citas_completadas: number }[]
}

/** /api/finanzas/serie: un renglón por mes, del más viejo al más nuevo. */
export interface Serie {
  moneda: string
  meses: { mes: string; cobrados: string; gastos: string | null; utilidad: string | null; completadas: number; no_asistio: number }[]
}

/** Widgets que son gráfica con su tabla (Graficas.tsx); el resto son números de WIDGETS. */
export const GRAFICAS = ['serie_mensual', 'ocupacion', 'por_terapeuta']

/** Widgets clínicos (Clinicos.tsx, fase 11g): se calculan en el navegador; no dependen del mes. */
export const CLINICOS = ['alertas_activas', 'diagnosticos_frecuentes', 'evolucion_pruebas']

/** Lo ofrecido trae su tamaño por omisión; lo puesto, su caja en la cuadrícula. */
export interface PanelOut {
  ofrecidos: { id: string; w: number; h: number }[]
  widgets: Caja[]
}

export const usePanel = () => useQuery({ queryKey: ['panel'], queryFn: () => api<PanelOut>('/api/panel') })

/** Los bloques de lo que era «Mi día» (today/MyDay.tsx); piden /api/mi-dia. */
export const MI_DIA = ['citas_hoy', 'ya_pasaron', 'semana', 'notas_sin_firmar', 'tareas_vencidas'] as const
export type BloqueMiDia = (typeof MI_DIA)[number]
export const esMiDia = (id: string): id is BloqueMiDia => (MI_DIA as readonly string[]).includes(id)

/** El lugar de la caja en la cuadrícula: variables que Inicio.css usa solo en pantallas anchas. */
export const posicion = (c: Caja) => ({ '--x': c.x + 1, '--y': c.y + 1, '--w': c.w, '--h': c.h }) as CSSProperties

export type Formato = 'dinero' | 'conteo' | 'porcentaje'

const num = (v: string | null) => (v === null ? null : Number(v))

/** id del catálogo → cómo leerlo del resumen. La etiqueta es `panel.widgets.<id>`. */
export const WIDGETS: Record<string, { formato: Formato; leer: (r: Resumen) => number | null }> = {
  cobrado: { formato: 'dinero', leer: (r) => num(r.ingresos.cobrados) },
  pendiente: { formato: 'dinero', leer: (r) => num(r.ingresos.pendientes) },
  gastos: { formato: 'dinero', leer: (r) => num(r.gastos) },
  utilidad: { formato: 'dinero', leer: (r) => num(r.utilidad) },
  citas_completadas: { formato: 'conteo', leer: (r) => r.citas.por_estado.completada ?? 0 },
  no_asistio: { formato: 'porcentaje', leer: (r) => r.citas.tasa_no_asistio },
  pacientes_nuevos: { formato: 'conteo', leer: (r) => r.pacientes.nuevos },
  pacientes_activos: { formato: 'conteo', leer: (r) => r.pacientes.activos },
  // Atendidos alguna vez hasta el fin del mes: los de este mes más los que no volvieron.
  pacientes_total: { formato: 'conteo', leer: (r) => r.pacientes.activos + r.pacientes.inactivos },
}

/** Los ids que este cliente sabe dibujar; lo demás (un id nuevo del servidor) se ignora. */
export const conocido = (id: string) => esMiDia(id) || id in WIDGETS || GRAFICAS.includes(id) || CLINICOS.includes(id) || id === 'siguiente_sesion'

/** ¿Depende del periodo? Entonces lleva su menú ⋮ para elegirlo. */
export const filtra = (id: string) => id in WIDGETS || GRAFICAS.includes(id)

/** Lleva menú ⋮: los que filtran por periodo y «Para la siguiente sesión», que elige su alcance. */
export const conMenu = (id: string) => filtra(id) || id === 'siguiente_sesion'

/** La serie mensual son 12 meses: no se filtra por semana. */
export const porSemana = (id: string) => filtra(id) && id !== 'serie_mensual'

/** Las opciones del menú ⋮ y del editor: este periodo y hasta tres atrás. */
export const PERIODOS = (['mes', 'semana'] as const).flatMap((periodo) => [0, 1, 2, 3].map((atras) => ({ periodo, atras })))

/** Un periodo [desde, hasta) y el inicio del anterior, que termina en `desde`. 'rango' = fechas libres de Estadísticas. */
export interface Rango {
  periodo: Periodo | 'rango'
  desde: string
  hasta: string
  previo: string
}

/** El periodo de la caja contado desde hoy. */
export function rango(c: Caja, hoy = new Date().toLocaleDateString('en-CA')): Rango {
  const atras = c.atras ?? 0
  if (c.periodo === 'semana') {
    const desde = addDays(weekStartOf(hoy), -7 * atras)
    return { periodo: 'semana', desde, hasta: addDays(desde, 7), previo: addDays(desde, -7) }
  }
  const mes = mesMover(hoy.slice(0, 7), -atras)
  return { periodo: 'mes', ...mesRango(mes), previo: `${mesMover(mes, -1)}-01` }
}

const DIA = 86_400_000

/** Del día `desde` al `hastaIncl` (incluido), ambos 'AAAA-MM-DD'. Un mes completo se compara con el mes
 *  anterior; cualquier otro rango, con los mismos días justo antes. */
export function rangoFechas(desde: string, hastaIncl: string): Rango {
  const hasta = addDays(hastaIncl, 1)
  const mes = desde.slice(0, 7)
  if (desde.endsWith('-01') && hasta === mesRango(mes).hasta) return { periodo: 'mes', desde, hasta, previo: `${mesMover(mes, -1)}-01` }
  const dias = Math.round((Date.parse(hasta) - Date.parse(desde)) / DIA) // ambas en UTC: sin horario de verano
  return { periodo: 'rango', desde, hasta, previo: addDays(desde, -dias) }
}

/** «diciembre de 2026», «Semana del 7 dic 2026» o «1 dic – 15 dic 2026» (`hasta` excluido); `previa`, para la comparación. */
export function usePeriodoTexto() {
  const { t } = useTranslation()
  return (periodo: Rango['periodo'], desde: string, hasta: string, previa = false) =>
    periodo === 'mes'
      ? formatMonth(desde.slice(0, 7))
      : periodo === 'rango'
        ? `${formatCalendarDay(desde)} – ${formatCalendarDay(addDays(hasta, -1))}`
        : t(previa ? 'panel.semanaPrevia' : 'panel.semana', { fecha: formatCalendarDay(desde) })
}

export const diferencia = (actual: number | null, anterior: number | null) =>
  actual === null || anterior === null ? null : actual - anterior

/** El tope del eje: el mayor valor de todas las series (1 si todo es cero, para no dividir entre cero). */
export const escala = (filas: (number | null)[][]) => Math.max(1, ...filas.flat().map((v) => v ?? 0))

// Una celda que empieza así es una fórmula al abrir el CSV en una hoja de cálculo.
const FORMULA = /^[=+\-@\t\r]/

/** CSV con comas y CRLF (RFC 4180). Los textos que parecen fórmula llevan un ' delante. */
export function csv(encabezados: string[], filas: (string | number)[][]): string {
  const celda = (v: string | number) => {
    if (typeof v === 'number') return String(v)
    const s = FORMULA.test(v) ? `'${v}` : v
    return /[",\r\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s
  }
  return [encabezados, ...filas].map((f) => f.map(celda).join(',') + '\r\n').join('')
}
