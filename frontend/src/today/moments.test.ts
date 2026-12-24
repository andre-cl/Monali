import { describe, expect, it } from 'vitest'

import type { Status } from '../agenda/data'

import { isLive, latestRecord, moments, testAction, until, type Appointment } from './moments'

const at = (h: number) => new Date(2026, 10, 17, h).toISOString()
const cita = (h: number, estado: Status = 'confirmada'): Appointment => ({
  uid: String(h),
  terapeuta: 1,
  serie: null,
  confirmo_asistencia: null,
  paciente: 1,
  paciente_nombre: 'P',
  liga: '',
  tipo: 1,
  sala: null,
  inicio: at(h),
  fin: at(h + 1),
  estado,
})

describe('moments', () => {
  const day = [cita(9), cita(11), cita(13), cita(15)]

  it('marca la cita en curso como «ahora»', () => {
    expect(moments(day, Date.parse(at(11)) + 60_000)).toEqual(['pasada', 'ahora', 'despues', 'despues'])
  })

  it('entre citas marca la siguiente', () => {
    expect(moments(day, Date.parse(at(12)) + 60_000)).toEqual(['pasada', 'pasada', 'siguiente', 'despues'])
  })

  it('salta las canceladas y no marca nada al final del día', () => {
    const withCancelled = [cita(9), cita(11, 'cancelada'), cita(13)]
    expect(moments(withCancelled, Date.parse(at(10)) + 60_000)).toEqual(['pasada', 'despues', 'siguiente'])
    expect(moments(day, Date.parse(at(20)))).toEqual(['pasada', 'pasada', 'pasada', 'pasada'])
  })
})

describe('isLive', () => {
  it('una cancelada o no asistida no cuenta como pendiente', () => {
    expect([cita(9), cita(10, 'cancelada'), cita(11, 'no_asistio')].filter(isLive)).toHaveLength(1)
  })
})

describe('until', () => {
  it('antes de la cita cuenta hasta el inicio; en curso, hasta el fin', () => {
    expect(until(cita(11), Date.parse(at(9)) + 30_000)).toEqual({ key: 'faltan', minutes: 120 })
    expect(until(cita(11), Date.parse(at(11)) + 20 * 60_000)).toEqual({ key: 'termina', minutes: 40 })
    expect(until(cita(11), Date.parse(at(12)) - 1_000)).toEqual({ key: 'termina', minutes: 1 })
  })
})

describe('latestRecord', () => {
  it('elige el expediente creado más tarde; sin expedientes, null', () => {
    expect(latestRecord([])).toBeNull()
    expect(
      latestRecord([
        { uid: 'a', creado: '2026-01-01T10:00:00Z' },
        { uid: 'b', creado: '2026-03-01T10:00:00Z' },
        { uid: 'c', creado: '2026-02-01T10:00:00Z' },
      ]),
    ).toBe('b')
  })
})

describe('testAction (fase 8d)', () => {
  const prueba = { ...cita(10), expedientes: ['exp'], prueba: { id: 3, version: 2 }, resultado: null }
  const base = '/expedientes/exp/pruebas/aplicar?prueba=3&cita=10'

  it('una cita normal no tiene acción de prueba', () => {
    expect(testAction(cita(10))).toBeNull()
  })

  it('con sala es en papel: subir el escaneo', () => {
    expect(testAction({ ...prueba, sala: 4 })).toEqual({ kind: 'papel', to: `${base}&modo=papel` })
  })

  it('sin sala es en línea: link o aplicar ahora', () => {
    expect(testAction(prueba)).toEqual({ kind: 'linea', to: `${base}&modo=linea` })
  })

  it('ya aplicada: ver el resultado en el expediente', () => {
    expect(testAction({ ...prueba, resultado: 'r' })).toEqual({ kind: 'resultado', to: '/expedientes/exp' })
  })

  it('sin expediente no hay dónde guardarla', () => {
    expect(testAction({ ...prueba, expedientes: [] })).toBeNull()
  })
})
