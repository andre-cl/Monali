// @vitest-environment node
import { describe, expect, it } from 'vitest'

import { addItem, forSave, fromDefinition, newKey, setText } from './builder'
import type { AssessmentDefinition } from './score'

const withGlobal: AssessmentDefinition = {
  clave: 'copia',
  nombre: 'Copia',
  licencia: { tipo: 'dominio_publico', fuente: 'F', version_es: 'V', url: 'U' },
  opciones: [
    { valor: 0, etiqueta: 'No' },
    { valor: 1, etiqueta: 'Sí' },
  ],
  reactivos: [
    { id: 'r1', texto: 'Uno', invertido: true },
    { id: 'r2', texto: 'Dos', opciones: [{ valor: 0, etiqueta: 'A' }, { valor: 4, etiqueta: 'B' }] },
  ],
  escalas: [{ id: 'total', nombre: 'Total' }],
}

describe('constructor de pruebas', () => {
  it('cada pregunta lleva sus opciones: las comunes se copian y lo demás se conserva', () => {
    const d = fromDefinition(withGlobal)
    expect(d.opciones).toBeUndefined()
    expect(d.reactivos[0].opciones).toEqual(withGlobal.opciones)
    expect(d.reactivos[0].invertido).toBe(true)
    expect(d.reactivos[1].opciones).toEqual(withGlobal.reactivos[1].opciones)
    expect(d.licencia).toEqual(withGlobal.licencia)
  })

  it('una pregunta nueva toma un id que no choca', () => {
    const d = addItem(fromDefinition(withGlobal))
    expect(d.reactivos.map((r) => r.id)).toEqual(['r1', 'r2', 'p1'])
    expect(addItem(d).reactivos.at(-1)!.id).toBe('p2')
  })

  it('al guardar: sin escalas ni alertas vacías, casillas numeradas y texto sin opciones', () => {
    const d: AssessmentDefinition = {
      clave: 'x',
      nombre: 'X',
      descripcion: '',
      reactivos: [
        { id: 'p1', texto: 'Casillas', tipo: 'casillas', opciones: [{ valor: 7, etiqueta: 'A' }, { valor: 7, etiqueta: 'B' }] },
        { id: 'p2', texto: 'Texto', tipo: 'texto', opciones: [{ valor: 0, etiqueta: 'sobra' }] },
      ],
      escalas: [],
      alertas: [],
    }
    expect(forSave(d)).toEqual({
      clave: 'x',
      nombre: 'X',
      reactivos: [
        { id: 'p1', texto: 'Casillas', tipo: 'casillas', opciones: [{ valor: 1, etiqueta: 'A' }, { valor: 2, etiqueta: 'B' }] },
        { id: 'p2', texto: 'Texto', tipo: 'texto' },
      ],
    })
  })

  it('la clave sale del nombre y cumple el identificador del esquema', () => {
    const key = newKey('¿Ánimo semanal? 2026')
    expect(key).toMatch(/^animo_semanal_2026_[a-f0-9]{4}$/)
    expect(newKey('123')).toMatch(/^[a-z][a-z0-9_]{0,39}$/)
    expect(newKey('x'.repeat(80)).length).toBeLessThanOrEqual(40)
  })
})

describe('setText: editar no borra los otros idiomas', () => {
  it('en un texto por idioma cambia solo el de la interfaz', () => {
    expect(setText({ es: 'Total', en: 'Total' }, 'Suma', 'es-MX')).toEqual({ es: 'Suma', en: 'Total' })
    expect(setText({ es: 'Total', en: 'Total' }, 'Sum', 'en')).toEqual({ es: 'Total', en: 'Sum' })
  })

  it('un texto simple o vacío sigue siendo texto', () => {
    expect(setText('Hola', 'Adiós', 'es-MX')).toBe('Adiós')
    expect(setText(undefined, 'Nuevo', 'en')).toBe('Nuevo')
  })
})
