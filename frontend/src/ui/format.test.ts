import { afterEach, describe, expect, it } from 'vitest'

import { formatCalendarDay, formatDate, formatMoney, formatTime, zoneLabel } from './format'
import { getPrefs, setPrefs } from './prefs'

describe('zoneLabel: la zona como la entiende una persona, no como un id IANA', () => {
  it('primero el nombre de la hora en el idioma y el desfase; la ciudad del id solo distingue', () => {
    expect(zoneLabel('America/Mexico_City', new Date('2026-11-20T12:00:00Z'))).toBe('hora estándar central (GMT-6) · Mexico City')
  })
  it('sin ciudad (UTC) no se rompe', () => {
    expect(zoneLabel('UTC', new Date('2026-11-20T12:00:00Z'))).toMatch(/ · UTC$/)
  })
})

describe('formatDate', () => {
  it('una fecha sin hora (nacimiento, alta) no se recorre al día anterior en México', () => {
    const tz = process.env.TZ
    process.env.TZ = 'America/Mexico_City'
    try {
      expect(formatDate('1990-03-21')).toMatch(/^21 /)
    } finally {
      process.env.TZ = tz
    }
  })
})

describe('preferencias de formato', () => {
  const at = '2026-03-05T15:30:00'
  afterEach(() => setPrefs({ fecha: 'auto', hora: 'auto', vista: 'corta', diaSemana: 'no' }))

  it.each([
    ['dmy', '05/03/2026'],
    ['mdy', '03/05/2026'],
    ['ymd', '2026-03-05'],
  ] as const)('fecha %s', (fecha, expected) => {
    setPrefs({ fecha, vista: 'numeros' })
    expect(formatDate('2026-03-05')).toBe(expected)
  })

  it.each([
    ['larga', 'no', '5 de marzo de 2026'],
    ['corta', 'no', '5 mar 2026'],
    ['numeros', 'no', '05/03/2026'],
    ['larga', 'largo', 'jueves, 5 de marzo de 2026'],
    ['corta', 'corto', 'jue, 5 mar 2026'],
  ] as const)('fecha mostrada %s, día de la semana %s', (vista, diaSemana, expected) => {
    setPrefs({ vista, diaSemana })
    expect(formatDate('2026-03-05')).toBe(expected)
    expect(formatCalendarDay('2026-03-05')).toBe(expected)
  })

  it('hora en 24 o en 12', () => {
    setPrefs({ hora: '24' })
    expect(formatTime(at)).toBe('15:30')
    setPrefs({ hora: '12' })
    expect(formatTime(at)).toMatch(/^3:30\s?p/)
  })

  it('la hora en la zona de la organización también respeta la preferencia', () => {
    const utc = '2026-03-05T21:30:00Z'
    setPrefs({ hora: '24' })
    expect(formatTime(utc, 'America/Mexico_City')).toBe('15:30')
    setPrefs({ hora: '12' })
    expect(formatTime(utc, 'America/Mexico_City')).toMatch(/^3:30\s?p/)
  })

  it('se guarda en este navegador', () => {
    setPrefs({ hora: '12' })
    expect(getPrefs().hora).toBe('12')
    expect(JSON.parse(localStorage.getItem('monali.preferencias')!).hora).toBe('12')
  })
})

describe('formatMoney', () => {
  it('el monto del backend (texto decimal) como moneda del idioma, igual que el Panel', () => {
    expect(formatMoney('500.00', 'MXN')).toBe('$500.00')
    expect(formatMoney('1234.5', 'MXN')).toBe('$1,234.50')
  })
  it('sin monto, una raya', () => {
    expect(formatMoney(null, 'MXN')).toBe('—')
  })
})
