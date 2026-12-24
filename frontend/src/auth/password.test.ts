// @vitest-environment node
import { describe, expect, it } from 'vitest'

import { MIN_LENGTH, checkPassword } from './password'

describe('contraseña fuerte (el servidor nunca la ve: la revisa el navegador)', () => {
  it.each(['contraseña', 'monali2026', 'Qwerty123456!', 'ana.prueba@ejemplo.mx'])('rechaza «%s»', async (pw) => {
    const result = await checkPassword(pw, ['ana.prueba@ejemplo.mx', 'Ana Prueba'])
    expect(result.ok).toBe(false)
  })

  it('pide al menos 12 caracteres aunque la puntuación sea alta', async () => {
    expect((await checkPassword('xR7#qL!2vB', [])).ok).toBe(false)
    expect(MIN_LENGTH).toBe(12)
  })

  it('acepta una frase larga y poco común', async () => {
    const result = await checkPassword('girasol tranvía cuaderno lluvia 41', [])
    expect(result.ok).toBe(true)
    expect(result.score).toBeGreaterThanOrEqual(3)
  })

  it('da sugerencias en español para una débil', async () => {
    const result = await checkPassword('mariposa', [], 'es-MX')
    expect(result.warning || result.suggestions.join(' ')).toMatch(/[a-záéíóú]/i)
  })
})
