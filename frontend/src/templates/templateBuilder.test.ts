// @vitest-environment node
import { describe, expect, it } from 'vitest'

import type { TemplateDefinition } from '../records/client'
import { addField, addOption, forSave, retype } from './templateBuilder'

describe('constructor de plantillas', () => {
  it('agrega campos y opciones con identificadores válidos y sin repetir', () => {
    const d = addField(addField({ clave: 'x', nombre: 'X', campos: [] }))
    expect(d.campos.map((c) => c.id)).toEqual(['c1', 'c2'])
    expect(d.campos[0]).toEqual({ id: 'c1', tipo: 'texto_corto', etiqueta: '' })
    const f = addOption(addOption(retype(d.campos[0], 'seleccion')))
    expect(f.opciones?.map((o) => o.valor)).toEqual(['o1', 'o2', 'o3'])
  })

  it('al cambiar de tipo pone lo que ese tipo exige', () => {
    const base = { id: 'c1', tipo: 'texto_corto' as const, etiqueta: 'A' }
    expect(retype(base, 'escala')).toMatchObject({ tipo: 'escala', min: 0, max: 10 })
    expect(retype(base, 'seleccion').opciones).toHaveLength(1)
  })

  it('al guardar quita lo vacío y lo que no aplica al tipo (el esquema lo rechazaría)', () => {
    const d = {
      clave: 'x',
      nombre: 'X',
      descripcion: '',
      campos: [
        { id: 'a', tipo: 'texto_corto', etiqueta: 'A', ayuda: '', obligatorio: false, opciones: [{ valor: 'o1', etiqueta: 'u' }], min: 0, alerta: { igual: true } },
        { id: 'b', tipo: 'si_no', etiqueta: 'B', obligatorio: true, alerta: { igual: true } },
        { id: 'c', tipo: 'seleccion', etiqueta: 'C', opciones: [{ valor: 'o1', etiqueta: 'u' }], alerta: { igual: 'nada' } },
        { id: 'd', tipo: 'escala', etiqueta: 'D', min: 0, max: 10, alerta: { al_menos: 7, a_lo_mas: undefined } },
        { id: 'e', tipo: 'numero', etiqueta: 'E', alerta: {} },
      ],
    } as TemplateDefinition & { descripcion: string }
    expect(forSave(d)).toEqual({
      clave: 'x',
      nombre: 'X',
      campos: [
        { id: 'a', tipo: 'texto_corto', etiqueta: 'A' },
        { id: 'b', tipo: 'si_no', etiqueta: 'B', obligatorio: true, alerta: { igual: true } },
        { id: 'c', tipo: 'seleccion', etiqueta: 'C', opciones: [{ valor: 'o1', etiqueta: 'u' }] },
        { id: 'd', tipo: 'escala', etiqueta: 'D', min: 0, max: 10, alerta: { al_menos: 7 } },
        { id: 'e', tipo: 'numero', etiqueta: 'E' },
      ],
    })
  })
})
