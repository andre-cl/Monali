import { describe, expect, it } from 'vitest'

import { splitAuditData } from './auditData'

describe('splitAuditData: lo legible a la vista, los identificadores aparte', () => {
  it('separa hashes, uuids y llaves de lo que una persona lee', () => {
    const { shown, technical } = splitAuditData({
      resultados: 37,
      busqueda: false,
      nota: '8a5ebc9b-1c2d-4e5f-8a9b-0c1d2e3f4a5b',
      sha256: 'a'.repeat(64),
      key_id: 'r1-abc',
      usuario: 4,
    })
    expect(shown).toEqual([
      ['resultados', 37],
      ['busqueda', false],
      ['usuario', 4],
    ])
    expect(technical.map(([k]) => k)).toEqual(['nota', 'sha256', 'key_id'])
  })

  it('sin datos, ambas listas vacías', () => {
    expect(splitAuditData({})).toEqual({ shown: [], technical: [] })
  })
})
