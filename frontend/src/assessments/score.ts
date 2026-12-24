/** Calificación de pruebas psicológicas. Corre en el navegador porque las respuestas viajan
 * cifradas y el servidor no las lee. Casos verificados: spec/assessment-vectors.json. */

type Text = string | Record<string, string>

export interface AssessmentOption {
  valor: number
  etiqueta: Text
}
export interface AssessmentItem {
  id: string
  texto: Text
  /** Por omisión `opcion` (con puntaje). `texto` y `casillas` no se califican y son opcionales. */
  tipo?: 'opcion' | 'texto' | 'casillas'
  invertido?: boolean
  opciones?: AssessmentOption[]
}
export interface AssessmentCut {
  desde: number
  hasta: number
  etiqueta: Text
}
export interface AssessmentScale {
  id: string
  nombre: Text
  reactivos?: string[]
  cortes?: AssessmentCut[]
}
export interface AssessmentDefinition {
  clave: string
  nombre: Text
  descripcion?: Text
  instrucciones?: Text
  /** Obligatoria solo en las incluidas; una prueba propia no la lleva. */
  licencia?: { tipo: string; fuente: string; version_es: string; url: string; aviso?: Text }
  opciones?: AssessmentOption[]
  reactivos: AssessmentItem[]
  escalas?: AssessmentScale[]
  alertas?: { reactivo: string; al_menos: number }[]
}
/** Opción: su valor. Casillas: los valores marcados. Texto: lo escrito. */
export type Answers = Record<string, number | number[] | string>
export interface ScoreResult {
  /** `corte`: índice del punto de corte en que cae el puntaje, o null si la escala no tiene cortes. */
  escalas: Record<string, { puntaje: number; corte: number | null }>
  /** Ids de los reactivos que activaron una alerta. */
  alertas: string[]
}

export class AnswerError extends Error {
  readonly item: string
  constructor(item: string) {
    super(item)
    this.name = 'AnswerError'
    this.item = item
  }
}

/** Puntaje de cada escala (suma; un reactivo invertido cuenta max+min−valor) y alertas.
 * Rechaza respuestas incompletas, de más o fuera de las opciones del reactivo. */
export function score(definition: AssessmentDefinition, answers: Answers): ScoreResult {
  const known = new Set(definition.reactivos.map((r) => r.id))
  const extra = Object.keys(answers).find((k) => !known.has(k))
  if (extra) throw new AnswerError(extra)
  const points = new Map<string, number>()
  for (const item of definition.reactivos) {
    const v = answers[item.id]
    if (item.tipo === 'texto') {
      if (v !== undefined && typeof v !== 'string') throw new AnswerError(item.id)
      continue
    }
    const values = (item.opciones ?? (item.tipo === 'casillas' ? [] : (definition.opciones ?? []))).map((o) => o.valor)
    if (item.tipo === 'casillas') {
      if (v !== undefined && !(Array.isArray(v) && v.every((x) => values.includes(x)))) throw new AnswerError(item.id)
      continue
    }
    if (typeof v !== 'number' || !values.includes(v)) throw new AnswerError(item.id)
    points.set(item.id, item.invertido ? Math.max(...values) + Math.min(...values) - v : v)
  }
  const escalas: ScoreResult['escalas'] = {}
  for (const scale of definition.escalas ?? []) {
    const puntaje = (scale.reactivos ?? [...points.keys()]).reduce((sum, id) => sum + points.get(id)!, 0)
    const corte = scale.cortes ? scale.cortes.findIndex((c) => puntaje >= c.desde && puntaje <= c.hasta) : null
    escalas[scale.id] = { puntaje, corte }
  }
  const alertas = (definition.alertas ?? []).filter((a) => points.has(a.reactivo) && (answers[a.reactivo] as number) >= a.al_menos).map((a) => a.reactivo)
  return { escalas, alertas }
}
