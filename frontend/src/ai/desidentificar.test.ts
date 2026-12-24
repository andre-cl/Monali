// @vitest-environment node
import { describe, expect, it } from 'vitest'

import vectors from '../../../spec/deid-vectors.json'
import { CORREO, desidentificar, reidentificar } from './desidentificar'

describe('desidentificar (mismos vectores que Python)', () => {
  it('usa el mismo patrón de correo que el servidor', () => {
    expect(CORREO).toBe(vectors.correo)
  })

  it.each(vectors.casos)('$texto', (c) => {
    const { texto, mapa } = desidentificar(c.texto, { patrones: vectors.patrones.mx, nombres: c.nombres })
    expect(texto).toBe(c.esperado)
    expect(reidentificar(texto, mapa)).toBe(c.texto)
  })

  it('deja intactas las etiquetas que no están en el mapa', () => {
    expect(reidentificar('[PERSONA_9] dijo', {})).toBe('[PERSONA_9] dijo')
  })
})
