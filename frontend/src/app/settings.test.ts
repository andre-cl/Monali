import { describe, expect, it } from 'vitest'

import { SECTIONS, sectionFor, sectionsFor } from './settings'

const ids = (role: Parameters<typeof sectionsFor>[0]) => sectionsFor(role).map((s) => s.id)

describe('secciones de la configuración por rol', () => {
  it('la recepcionista no ve horario, tipos, plantillas ni bitácora', () => {
    expect(ids('recepcionista')).toEqual(['preferencias', 'cuenta', 'inicio', 'organizacion', 'acerca'])
  })

  it('el terapeuta configura su horario y sus pruebas, pero no los tipos de cita', () => {
    expect(ids('terapeuta')).toContain('horario')
    expect(ids('terapeuta')).toContain('pruebas')
    expect(ids('terapeuta')).not.toContain('tipos')
    expect(ids('terapeuta')).not.toContain('reservas')
  })

  it('el administrador ve todo, con horario, tipos de cita y reservas separados', () => {
    expect(ids('admin')).toEqual(['preferencias', 'cuenta', 'inicio', 'horario', 'tipos', 'reservas', 'plantillas', 'pruebas', 'organizacion', 'avisos', 'ia', 'bitacora', 'respaldos', 'exportar', 'importar', 'acerca'])
  })

  it('editar Inicio: todos menos el supervisor, que no tiene Inicio', () => {
    expect(ids('auditor')).toContain('inicio')
    expect(ids('supervisor')).not.toContain('inicio')
  })

  it('el auditor ve la bitácora; el supervisor, las plantillas', () => {
    expect(ids('auditor')).toContain('bitacora')
    expect(ids('supervisor')).toContain('plantillas')
    expect(ids('auditor')).not.toContain('respaldos')
  })

  it('exportan el admin y el terapeuta; ni la recepcionista, ni el supervisor, ni el auditor', () => {
    expect(ids('terapeuta')).toContain('exportar')
    for (const rol of ['recepcionista', 'supervisor', 'auditor'] as const) expect(ids(rol)).not.toContain('exportar')
    for (const rol of ['terapeuta', 'recepcionista', 'supervisor', 'auditor'] as const) expect(ids(rol)).not.toContain('importar')
  })

  it('una sección desconocida o ajena al rol abre Preferencias', () => {
    expect(sectionFor('recepcionista', 'tipos')).toBe('preferencias')
    expect(sectionFor('admin', 'nada')).toBe('preferencias')
    expect(sectionFor('admin', 'tipos')).toBe('tipos')
    expect(sectionFor('admin', 'reservas')).toBe('reservas')
  })

  it('Secciones en grupos seguidos (cada grupo aparece una sola vez), Acerca al final y sin grupo', () => {
    const grupos = SECTIONS.map((s) => s.grupo).filter((g, i, all) => g !== all[i - 1])
    expect(grupos).toEqual(['ajustes.grupos.tu', 'ajustes.grupos.consulta', 'ajustes.grupos.organizacion', 'ajustes.grupos.datos', undefined])
  })
})
