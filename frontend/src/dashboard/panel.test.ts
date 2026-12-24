import { afterEach, describe, expect, it } from 'vitest'

import { setPrefs } from '../ui/prefs'

import { csv, diferencia, escala, porSemana, rango, rangoFechas, WIDGETS, type Resumen } from './panel'

const R = (cobrados: string, tasa: number | null): Resumen => ({
  moneda: 'MXN',
  ingresos: { cobrados, pendientes: '0.00' },
  gastos: null,
  utilidad: null,
  citas: { por_estado: { completada: 4 }, tasa_no_asistio: tasa },
  pacientes: { nuevos: 1, activos: 3, inactivos: 0 },
  ocupacion: [],
})

describe('panel', () => {
  it('lee cada widget del resumen; null cuando el servidor no lo da', () => {
    expect(WIDGETS.cobrado.leer(R('1200.50', null))).toBe(1200.5)
    expect(WIDGETS.gastos.leer(R('0', null))).toBeNull()
    expect(WIDGETS.citas_completadas.leer(R('0', null))).toBe(4)
    expect(WIDGETS.no_asistio.leer(R('0', 0.25))).toBe(0.25)
  })

  it('la diferencia contra el mes anterior, o null sin base', () => {
    expect(diferencia(1500, 1200)).toBe(300)
    expect(diferencia(1500, null)).toBeNull()
    expect(diferencia(null, 1200)).toBeNull()
  })

  it('CSV: comillas cuando hacen falta y sin fórmulas que Excel ejecute', () => {
    expect(csv(['Mes', 'Cobrado'], [['nov. 2026', 1800.5], ['Sala "A", 2', -3]])).toBe('Mes,Cobrado\r\nnov. 2026,1800.5\r\n"Sala ""A"", 2",-3\r\n')
    expect(csv(['x'], [['=HYPERLINK("a")'], ['+1'], ['@x'], ['-y']])).toBe('x\r\n"\'=HYPERLINK(""a"")"\r\n\'+1\r\n\'@x\r\n\'-y\r\n')
  })

  it('escala: el máximo de todas las series, nunca cero', () => {
    expect(escala([[1, 5], [3, null]])).toBe(5)
    expect(escala([[0], [null]])).toBe(1)
  })

  describe('rango: el periodo de cada widget, relativo a hoy', () => {
    afterEach(() => setPrefs({ semana: 'lunes' }))
    const caja = { id: 'cobrado', x: 0, y: 0, w: 3, h: 2 }

    it('sin periodo guardado es este mes, y el previo es el mes anterior', () => {
      expect(rango(caja, '2026-12-10')).toEqual({ periodo: 'mes', desde: '2026-12-01', hasta: '2027-01-01', previo: '2026-11-01' })
    })

    it('meses atrás cruzan el año', () => {
      expect(rango({ ...caja, atras: 1 }, '2027-01-15')).toEqual({ periodo: 'mes', desde: '2026-12-01', hasta: '2027-01-01', previo: '2026-11-01' })
    })

    it('semanas: de lunes a lunes (o de domingo, según Preferencias), cruzando mes y año', () => {
      expect(rango({ ...caja, periodo: 'semana' }, '2027-01-02')).toEqual({ periodo: 'semana', desde: '2026-12-28', hasta: '2027-01-04', previo: '2026-12-21' })
      expect(rango({ ...caja, periodo: 'semana', atras: 2 }, '2026-12-10')).toEqual({ periodo: 'semana', desde: '2026-11-23', hasta: '2026-11-30', previo: '2026-11-16' })
      setPrefs({ semana: 'domingo' })
      expect(rango({ ...caja, periodo: 'semana' }, '2026-12-10').desde).toBe('2026-12-06')
    })

    it('la serie mensual no va por semana', () => {
      expect(porSemana('cobrado')).toBe(true)
      expect(porSemana('ocupacion')).toBe(true)
      expect(porSemana('serie_mensual')).toBe(false)
      expect(porSemana('citas_hoy')).toBe(false)
    })
  })

  it('rangoFechas: un mes completo compara contra el mes anterior; otro rango, contra los mismos días justo antes', () => {
    expect(rangoFechas('2026-03-01', '2026-03-31')).toEqual({ periodo: 'mes', desde: '2026-03-01', hasta: '2026-04-01', previo: '2026-02-01' })
    expect(rangoFechas('2026-12-01', '2026-12-15')).toEqual({ periodo: 'rango', desde: '2026-12-01', hasta: '2026-12-16', previo: '2026-11-16' })
    expect(rangoFechas('2026-12-20', '2027-01-05')).toEqual({ periodo: 'rango', desde: '2026-12-20', hasta: '2027-01-06', previo: '2026-12-03' })
    expect(rangoFechas('2026-12-07', '2026-12-07').previo).toBe('2026-12-06')
  })
})
