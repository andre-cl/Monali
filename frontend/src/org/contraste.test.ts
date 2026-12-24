// @vitest-environment node
import { describe, expect, it } from 'vitest'

import vectors from '../../../spec/contrast-vectors.json'
import { TEXTO_SOBRE_MARCA, contraste, cumpleAA } from './contraste'

describe('contraste del color de marca (mismos vectores que Python)', () => {
  it.each(vectors)('$color sobre $fondo', (v) => {
    expect(Math.round(contraste(v.color, v.fondo) * 100) / 100).toBe(v.razon)
    if (v.fondo === TEXTO_SOBRE_MARCA) expect(cumpleAA(v.color)).toBe(v.aa)
  })
})
