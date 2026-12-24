import { afterEach, describe, expect, it } from 'vitest'

import { setPrefs } from '../ui/prefs'

import { addDays, dayIn, dayRangeLabel, repeatRule, timeIn, weekStartOf } from './dates'

describe('fechas de la agenda (en la zona de la organización)', () => {
  it('suma días sin tropezar con el cambio de horario', () => {
    expect(addDays('2026-11-01', 1)).toBe('2026-11-02')
    expect(addDays('2026-03-08', 1)).toBe('2026-03-09') // DST en EE. UU.
    expect(addDays('2026-12-31', 1)).toBe('2027-01-01')
    expect(addDays('2026-11-02', -7)).toBe('2026-10-26')
  })

  afterEach(() => setPrefs({ semana: 'lunes' }))

  it('la semana empieza en lunes por omisión', () => {
    expect(weekStartOf('2026-11-02')).toBe('2026-11-02') // lunes
    expect(weekStartOf('2026-11-08')).toBe('2026-11-02') // domingo
    expect(weekStartOf('2026-11-04')).toBe('2026-11-02')
  })

  it('o en domingo, si se elige', () => {
    setPrefs({ semana: 'domingo' })
    expect(weekStartOf('2026-11-08')).toBe('2026-11-08') // domingo
    expect(weekStartOf('2026-11-14')).toBe('2026-11-08') // sábado
    expect(weekStartOf('2026-11-09')).toBe('2026-11-08')
  })

  it('día y hora de un instante UTC en la zona de la clínica', () => {
    const late = '2026-11-03T05:30:00Z' // 23:30 del día 2 en Ciudad de México
    expect(dayIn(late, 'America/Mexico_City')).toBe('2026-11-02')
    expect(timeIn(late, 'America/Mexico_City')).toBe('23:30')
    expect(dayIn(late, 'UTC')).toBe('2026-11-03')
  })

  it('regla de repetición para el servidor', () => {
    expect(repeatRule('no', 10)).toBeNull()
    expect(repeatRule('semanal', 10)).toBe('FREQ=WEEKLY;COUNT=10')
    expect(repeatRule('quincenal', 6)).toBe('FREQ=WEEKLY;INTERVAL=2;COUNT=6')
    expect(repeatRule('mensual', 3)).toBe('FREQ=MONTHLY;COUNT=3')
  })

  it('rango de una semana, aunque cruce de mes', () => {
    expect(dayRangeLabel('2026-11-16', '2026-11-22', 'es-MX')).toBe('16–22 de noviembre')
    expect(dayRangeLabel('2026-11-30', '2026-12-06', 'es-MX')).toBe('30 de noviembre\u2009–\u20096 de diciembre')
  })
})
