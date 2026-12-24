import { addDays, weekStartOf } from '../agenda/dates'

/** Semanas (desde el día de inicio de Preferencias) que cubren el mes de `month` ('AAAA-MM'); null fuera del mes. */
export function monthGrid(month: string): (string | null)[][] {
  const first = `${month}-01`
  const weeks: (string | null)[][] = []
  for (let start = weekStartOf(first); start.slice(0, 7) <= month; start = addDays(start, 7)) {
    weeks.push(Array.from({ length: 7 }, (_, i) => addDays(start, i)).map((d) => (d.startsWith(month) ? d : null)))
  }
  return weeks
}

export const nextMonth = (month: string, n: number) => {
  const d = new Date(`${month}-15T12:00:00Z`)
  d.setUTCMonth(d.getUTCMonth() + n)
  return d.toISOString().slice(0, 7)
}

/** Por sala: cuántas sesiones y cuántos minutos ocupados en el rango pedido. */
export function roomTotals(occupancy: { sala: number; inicio: string; fin: string }[]) {
  const totals = new Map<number, { sesiones: number; minutos: number }>()
  for (const o of occupancy) {
    const t = totals.get(o.sala) ?? { sesiones: 0, minutos: 0 }
    totals.set(o.sala, { sesiones: t.sesiones + 1, minutos: t.minutos + (Date.parse(o.fin) - Date.parse(o.inicio)) / 60000 })
  }
  return totals
}

type Span = { inicio: number; fin: number } // minutos desde medianoche

/** Carril de cada cita en su columna: las que se traslapan van lado a lado y su grupo comparte ancho. */
export function lanes(items: Span[]) {
  const out = items.map(() => ({ carril: 0, carriles: 1 }))
  const order = items.map((_, i) => i).sort((a, b) => items[a].inicio - items[b].inicio)
  let group: number[] = []
  let ends: number[] = [] // dónde termina lo último de cada carril del grupo
  const close = () => group.forEach((i) => (out[i].carriles = ends.length))
  for (const i of order) {
    const { inicio, fin } = items[i]
    if (group.length && inicio >= Math.max(...ends)) {
      close()
      group = []
      ends = []
    }
    const free = ends.findIndex((end) => end <= inicio)
    const carril = free === -1 ? ends.length : free
    ends[carril] = fin
    out[i].carril = carril
    group.push(i)
  }
  close()
  return out
}

/** Horas enteras [primera, última] que muestra la rejilla: la jornada por omisión, ampliada para que quepa toda cita. */
export const hourRange = (items: Span[], [first, last]: [number, number]): [number, number] => [
  Math.min(first, ...items.map((s) => Math.floor(s.inicio / 60))),
  Math.max(last, ...items.map((s) => Math.ceil(s.fin / 60))),
]
