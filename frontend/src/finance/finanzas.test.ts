import { describe, expect, it } from 'vitest'

import { mesMover, mesRango } from './finanzas'

describe('periodo de un mes', () => {
  it('va del 1º del mes al 1º del siguiente', () => {
    expect(mesRango('2026-11')).toEqual({ desde: '2026-11-01', hasta: '2026-12-01' })
  })

  it('diciembre cierra en enero del año siguiente', () => {
    expect(mesRango('2026-12')).toEqual({ desde: '2026-12-01', hasta: '2027-01-01' })
  })
})

describe('mover de mes', () => {
  it('cruza el año en ambos sentidos', () => {
    expect(mesMover('2026-12', 1)).toBe('2027-01')
    expect(mesMover('2027-01', -1)).toBe('2026-12')
    expect(mesMover('2026-05', 0)).toBe('2026-05')
  })
})
