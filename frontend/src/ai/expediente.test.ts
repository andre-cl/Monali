import { describe, expect, it } from 'vitest'

import { armarTexto, LIMITE } from './expediente'

const secciones = { historia: { texto: 'Motivo: ansiedad.' }, medicacion: { texto: 'Sertralina 50 mg.' } }
const notas = ['# Nota 1\n\nPrimera sesión.', '# Nota 2\n\nSegunda.', '# Nota 3\n\nTercera.', '# Nota 4\n\n4.', '# Nota 5\n\n5.', '# Nota 6\n\nSexta.']

describe('armarTexto', () => {
  it('el TL;DR lleva la ficha y solo las últimas 5 notas', () => {
    const texto = armarTexto('tldr', secciones, notas)
    expect(texto).toContain('Motivo: ansiedad.')
    expect(texto).toContain('Sertralina 50 mg.')
    expect(texto).not.toContain('Primera sesión.')
    expect(texto).toContain('Sexta.')
  })

  it('la pregunta va primero y las demás funciones llevan todas las notas', () => {
    const texto = armarTexto('pregunta', secciones, notas, '¿Cómo duerme?')
    expect(texto.startsWith('¿Cómo duerme?')).toBe(true)
    expect(texto).toContain('Primera sesión.')
  })

  it('recorta quitando las notas más antiguas', () => {
    const largas = Array.from({ length: 10 }, (_, i) => `# Nota ${i}\n\n${'x'.repeat(LIMITE / 4)}`)
    const texto = armarTexto('historial', {}, largas)
    expect(texto.length).toBeLessThanOrEqual(LIMITE)
    expect(texto).toContain('# Nota 9')
    expect(texto).not.toContain('# Nota 0')
  })
})
