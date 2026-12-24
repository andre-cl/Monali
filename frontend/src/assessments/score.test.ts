// @vitest-environment node
/** Puerta de la fase 8: cada prueba incluida se califica bien en los casos verificados a mano
 * de spec/assessment-vectors.json (pytest revisa que estén y que las definiciones sean las vigentes). */
import { describe, expect, it } from 'vitest'

import vectors from '../../../spec/assessment-vectors.json'
import { AnswerError, score, type Answers, type AssessmentDefinition } from './score'

const definitions = vectors.definiciones as unknown as Record<string, AssessmentDefinition>

describe('score', () => {
  it.each(vectors.casos.map((c, i) => [`${c.prueba} #${i}`, c] as const))('%s', (_name, c) => {
    expect(score(definitions[c.prueba], c.respuestas as Answers)).toEqual(c.esperado)
  })

  it.each(vectors.errores.map((e) => [e.reactivo, e] as const))('rechaza respuestas inválidas en %s', (item, e) => {
    const call = () => score(definitions[e.prueba], e.respuestas as Answers)
    expect(call).toThrow(AnswerError)
    try {
      call()
    } catch (error) {
      expect((error as AnswerError).item).toBe(item)
    }
  })
})

// Fase 8d: texto libre y casillas no se califican; son opcionales.
const mixed: AssessmentDefinition = {
  clave: 'entrevista',
  nombre: 'Entrevista',
  reactivos: [
    { id: 'animo', texto: 'Ánimo', opciones: [{ valor: 0, etiqueta: 'Mal' }, { valor: 2, etiqueta: 'Bien' }] },
    { id: 'motivo', texto: 'Motivo', tipo: 'texto' },
    { id: 'apoyo', texto: 'Apoyo', tipo: 'casillas', opciones: [{ valor: 1, etiqueta: 'Familia' }, { valor: 2, etiqueta: 'Amistades' }] },
  ],
  escalas: [{ id: 'total', nombre: 'Total' }],
}

describe('score con reactivos sin puntaje', () => {
  it('suma solo los de opción y acepta texto y casillas', () => {
    expect(score(mixed, { animo: 2, motivo: 'Insomnio', apoyo: [1, 2] })).toEqual({ escalas: { total: { puntaje: 2, corte: null } }, alertas: [] })
  })

  it('texto y casillas pueden quedar vacíos', () => {
    expect(score(mixed, { animo: 0 }).escalas.total.puntaje).toBe(0)
  })

  it('rechaza una casilla que no existe o un texto que no es texto', () => {
    expect(() => score(mixed, { animo: 0, apoyo: [3] })).toThrow(AnswerError)
    expect(() => score(mixed, { animo: 0, motivo: 4 })).toThrow(AnswerError)
  })

  it('una prueba sin escalas no tiene puntajes', () => {
    expect(score({ ...mixed, escalas: undefined }, { animo: 2 })).toEqual({ escalas: {}, alertas: [] })
  })
})
