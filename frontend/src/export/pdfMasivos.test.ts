import { describe, expect, it } from 'vitest'

import { asignar } from './pdfMasivos'

const P: { id: number; nombres: string; apellidos: string; pais?: Record<string, string> }[] = [
  { id: 1, nombres: 'José María', apellidos: 'Núñez López', pais: { curp: 'NULJ900307HDFXXX01' } },
  { id: 2, nombres: 'Ana', apellidos: 'Pérez', pais: {} },
  { id: 3, nombres: 'Ana', apellidos: 'Pérez Ruiz' },
]

describe('asignar un PDF por su nombre de archivo', () => {
  it('sin acentos, mayúsculas ni separadores', () => {
    expect(asignar('nunez_lopez-JOSE MARIA estudio 2024.pdf', P)).toBe(1)
  })

  it('por CURP', () => {
    expect(asignar('NULJ900307HDFXXX01.pdf', P)).toBe(1)
  })

  it('si coinciden dos, no asigna', () => {
    expect(asignar('Ana Perez Ruiz.pdf', P)).toBeNull()
  })

  it('si falta una palabra del nombre, no asigna', () => {
    expect(asignar('Jose Nunez.pdf', P)).toBeNull()
  })
})
