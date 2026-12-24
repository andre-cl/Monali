import { beforeAll, describe, expect, it } from 'vitest'

import i18n from '../i18n'
import { construir, construirRecibo, nombreArchivo, notaMarkdown } from './datos'
import { muestra } from './muestras'

beforeAll(() => i18n.changeLanguage('es-MX'))

describe('construir', () => {
  it('la nota sola lleva arriba a su autor y su hash', () => {
    const entrada = muestra('nota')
    const datos = construir({ ...entrada, yo: { nombre: 'Otra Persona', cedula: '' } })
    expect(datos.profesionista).toEqual({ nombre: 'Mariana Sintética López', cedula: '1234567' })
    expect(datos.notas).toHaveLength(1)
    expect(datos.notas[0].sha256).toMatch(/^[0-9a-f]{64}$/)
    expect(datos.secciones).toEqual([])
  })

  it('el resumen no lleva el contenido de las notas, solo el índice', () => {
    const datos = construir(muestra('resumen'))
    expect(datos.notas).toEqual([])
    expect(datos.indice).toHaveLength(24)
    expect(datos.secciones.map((s) => s.titulo)).toEqual(['Diagnósticos', 'Medicación'])
  })

  it('traduce los valores de cada tipo de campo y marca las alertas', () => {
    const entrada = muestra('nota')
    entrada.notas[0].contenido.campos.riesgo_suicida = true
    entrada.notas[0].contenido.alertas = ['riesgo_suicida']
    entrada.notas[0].contenido.campos.objetivo = '   '
    const campos = construir(entrada).notas[0].campos
    expect(campos.find((c) => c.etiqueta === 'Riesgo suicida')).toEqual({ etiqueta: 'Riesgo suicida', texto: 'Sí · alerta' })
    expect(campos.find((c) => c.etiqueta === 'Estado de ánimo')).toEqual({ etiqueta: 'Estado de ánimo', texto: '5 / 10' })
    expect(campos.some((c) => c.etiqueta === 'Objetivo')).toBe(false) // vacío no se imprime
  })

  it('la ficha omite lo vacío y el archivo no lleva datos del paciente', () => {
    const entrada = muestra('expediente')
    entrada.pacientes[0] = { ...entrada.pacientes[0], telefono: '', domicilio: undefined }
    const filas = construir(entrada).pacientes[0].filas.map(([k]) => k)
    expect(filas).not.toContain('Teléfono')
    expect(filas).toContain('CURP')
    expect(nombreArchivo('expediente', '2026-06-02T18:30:00Z')).toBe('expediente-2026-06-02.pdf')
  })
})

describe('notaMarkdown', () => {
  it('lleva título, firma, hash y cada campo; el texto enriquecido va tal cual', () => {
    const n = muestra('nota').notas[0]
    n.contenido.campos.subjetivo = 'Duerme **poco**'
    const md = notaMarkdown(n)
    expect(md).toMatch(/^# /)
    expect(md).toContain(`\`${n.nota.sha256}\``)
    expect(md).toContain('Duerme **poco**')
    expect(md).toContain('## Estado de ánimo\n\n5 / 10')
  })
})

describe('construirRecibo', () => {
  const recibo = {
    numero: 7,
    monto: '300.00',
    moneda: 'MXN',
    tipo: 'anticipo' as const,
    metodo: 'transferencia',
    fecha: '2026-11-26T18:00:00Z',
    anulado: false,
    paciente: 'Ana Prueba López',
    concepto: 'Sesión',
    cita: '2026-11-27T16:00:00Z',
  }

  it('lleva solo datos administrativos y la leyenda no fiscal', () => {
    const datos = construirRecibo({ organizacion: 'Consultorio', yo: { nombre: 'Mariana', cedula: '1' }, recibo, ahora: '2026-11-26T18:00:00Z' })
    expect(datos.tipo).toBe('recibo')
    expect(datos.pacientes).toHaveLength(1)
    expect(datos.pacientes[0].nombre).toBe('Ana Prueba López')
    expect(datos.pacientes[0].filas).toContainEqual(['Monto', '300.00 MXN'])
    expect(datos.secciones).toEqual([])
    expect(datos.notas).toEqual([])
    expect(datos.textos.fiscal).toMatch(/No es un comprobante fiscal/)
    expect(datos.textos.anulado).toBe('')
  })

  it('marca el recibo anulado', () => {
    const datos = construirRecibo({ organizacion: 'C', yo: { nombre: 'M', cedula: '' }, recibo: { ...recibo, anulado: true }, ahora: '2026-11-26T18:00:00Z' })
    expect(datos.textos.anulado).toBe('ANULADO')
  })
})

