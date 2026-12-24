import { describe, expect, it } from 'vitest'

import { setPrefs } from '../ui/prefs'

import { hourRange, lanes, monthGrid, nextMonth, roomTotals } from './calendar'

describe('monthGrid', () => {
  it('noviembre 2026 empieza en domingo y ocupa seis semanas', () => {
    const weeks = monthGrid('2026-11')
    expect(weeks).toHaveLength(6)
    expect(weeks[0]).toEqual([null, null, null, null, null, null, '2026-11-01'])
    expect(weeks[5][0]).toBe('2026-11-30')
    expect(weeks[5].slice(1).every((d) => d === null)).toBe(true)
  })

  it('febrero 2027 (empieza en lunes) ocupa cuatro semanas', () => {
    expect(monthGrid('2027-02')).toHaveLength(4)
  })

  it('con la semana en domingo, noviembre 2026 ocupa cinco semanas', () => {
    setPrefs({ semana: 'domingo' })
    try {
      const weeks = monthGrid('2026-11')
      expect(weeks).toHaveLength(5)
      expect(weeks[0][0]).toBe('2026-11-01')
    } finally {
      setPrefs({ semana: 'lunes' })
    }
  })
})

describe('nextMonth', () => {
  it('cruza el año', () => {
    expect(nextMonth('2026-12', 1)).toBe('2027-01')
    expect(nextMonth('2026-01', -1)).toBe('2025-12')
  })
})

describe('roomTotals', () => {
  it('suma sesiones y minutos por sala', () => {
    const totals = roomTotals([
      { sala: 1, inicio: '2026-11-16T16:00:00Z', fin: '2026-11-16T17:00:00Z' },
      { sala: 2, inicio: '2026-11-17T16:00:00Z', fin: '2026-11-17T16:30:00Z' },
      { sala: 1, inicio: '2026-11-18T16:00:00Z', fin: '2026-11-18T17:30:00Z' },
    ])
    expect(totals.get(1)).toEqual({ sesiones: 2, minutos: 150 })
    expect(totals.get(2)).toEqual({ sesiones: 1, minutos: 30 })
    expect(totals.get(3)).toBeUndefined()
  })
})

describe('lanes', () => {
  it('sin traslape, cada cita ocupa todo el ancho', () => {
    expect(lanes([{ inicio: 540, fin: 590 }, { inicio: 600, fin: 650 }])).toEqual([
      { carril: 0, carriles: 1 },
      { carril: 0, carriles: 1 },
    ])
  })

  it('dos a la misma hora van lado a lado, en cualquier orden de entrada', () => {
    expect(lanes([{ inicio: 600, fin: 650 }, { inicio: 540, fin: 590 }, { inicio: 540, fin: 590 }])).toEqual([
      { carril: 0, carriles: 1 },
      { carril: 0, carriles: 2 },
      { carril: 1, carriles: 2 },
    ])
  })

  it('en una cadena A–B–C, C reusa el carril de A y el grupo mide dos', () => {
    expect(lanes([{ inicio: 540, fin: 600 }, { inicio: 570, fin: 630 }, { inicio: 600, fin: 660 }])).toEqual([
      { carril: 0, carriles: 2 },
      { carril: 1, carriles: 2 },
      { carril: 0, carriles: 2 },
    ])
  })
})

describe('hourRange', () => {
  it('sin citas, la jornada por omisión', () => {
    expect(hourRange([], [8, 20])).toEqual([8, 20])
  })

  it('crece hasta la hora entera que cubre cada cita', () => {
    expect(hourRange([{ inicio: 450, fin: 500 }, { inicio: 1170, fin: 1210 }], [8, 20])).toEqual([7, 21])
  })
})
