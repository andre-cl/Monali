// El acomodo de Inicio: cajas en una cuadrícula de 12 columnas. Las mismas reglas que
// valida /api/panel; aquí solo para que el editor no proponga lo que el servidor rechazaría.

export const COLUMNAS = 12
/** Inicio mide una pantalla de escritorio, sin scroll: las filas se estiran al alto (Inicio.css). */
export const FILAS = 12
const MIN = 2

export interface Caja {
  id: string
  x: number
  y: number
  w: number
  h: number
  /** El periodo de los widgets que filtran; sin él, este mes. */
  periodo?: Periodo
  atras?: number
  /** De qué cita sale «Para la siguiente sesión»; sin él, la próxima de hoy. */
  alcance?: Alcance
}

export type Alcance = 'hoy' | 'proxima'

export type Periodo = 'mes' | 'semana'

export type Esquina = 'nw' | 'ne' | 'sw' | 'se'

const limitar = (v: number, min: number, max: number) => Math.min(Math.max(v, min), max)

const chocan = (a: Caja, b: Caja) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h

/** ¿Entra la caja sin salirse ni encimarse con las demás? (Con su propio id, se ignora a sí misma.) */
export const cabe = (acomodo: Caja[], c: Caja) =>
  c.x >= 0 && c.y >= 0 && c.x + c.w <= COLUMNAS && acomodo.every((o) => o.id === c.id || !chocan(o, c))

export const mover = (c: Caja, dx: number, dy: number): Caja => ({ ...c, x: limitar(c.x + dx, 0, COLUMNAS - c.w), y: limitar(c.y + dy, 0, FILAS - c.h) })

/** Arrastrar una esquina: el lado opuesto se queda quieto; nunca menos de 2×2 ni fuera de la cuadrícula. */
export function redimensionar(c: Caja, esquina: Esquina, dx: number, dy: number): Caja {
  let [izq, der, arriba, abajo] = [c.x, c.x + c.w, c.y, c.y + c.h]
  if (esquina.includes('w')) izq = limitar(izq + dx, 0, der - MIN)
  else der = limitar(der + dx, izq + MIN, COLUMNAS)
  if (esquina.includes('n')) arriba = limitar(arriba + dy, 0, abajo - MIN)
  else abajo = limitar(abajo + dy, arriba + MIN, FILAS)
  return { ...c, x: izq, y: arriba, w: der - izq, h: abajo - arriba }
}

/** El primer lugar libre, de arriba abajo y de izquierda a derecha. Siempre hay uno: abajo de todo, aunque
 *  sea bajo FILAS (Estadísticas desplaza; el editor de Inicio revisa que quepa). */
export function primerHueco(acomodo: Caja[], id: string, w: number, h: number): Caja {
  for (let y = 0; ; y++) {
    for (let x = 0; x + w <= COLUMNAS; x++) {
      const c = { id, x, y, w, h }
      if (cabe(acomodo, c)) return c
    }
  }
}

/** Orden de lectura: el de la pantalla, para el teclado, el lector y el celular. */
export const enOrden = (acomodo: Caja[]) => [...acomodo].sort((a, b) => a.y - b.y || a.x - b.x)

export interface Historial {
  pasado: Caja[][]
  presente: Caja[]
  futuro: Caja[][]
}

export const historial = (presente: Caja[]): Historial => ({ pasado: [], presente, futuro: [] })

export const aplicar = (h: Historial, nuevo: Caja[]): Historial => ({ pasado: [...h.pasado, h.presente], presente: nuevo, futuro: [] })

export const deshacer = (h: Historial): Historial =>
  h.pasado.length ? { pasado: h.pasado.slice(0, -1), presente: h.pasado.at(-1)!, futuro: [h.presente, ...h.futuro] } : h

export const rehacer = (h: Historial): Historial =>
  h.futuro.length ? { pasado: [...h.pasado, h.presente], presente: h.futuro[0], futuro: h.futuro.slice(1) } : h
