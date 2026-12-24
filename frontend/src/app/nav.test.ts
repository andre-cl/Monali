import { describe, expect, it } from 'vitest'

import { homeFor, navFor } from './nav'

const rail = (role: Parameters<typeof navFor>[0]) => navFor(role).map((i) => i.to)

describe('navegación por rol', () => {
  it('la recepcionista no ve nada clínico ni plantillas', () => {
    expect(rail('recepcionista')).toEqual(['/', '/agenda', '/pacientes'])
  })

  it('el auditor empieza en Inicio (sus subpaneles de finanzas) , trabaja en la bitácora y ve sus estadísticas', () => {
    expect(rail('auditor')).toEqual(['/', '/bitacora', '/estadisticas'])
    expect(homeFor('auditor')).toBe('/')
  })

  it('el supervisor empieza en los casos compartidos con él (12g)', () => {
    expect(rail('supervisor')).toEqual(['/compartidos', '/plantillas'])
    expect(homeFor('supervisor')).toBe('/compartidos')
  })

  it('el administrador tiene el trabajo en el riel; la configuración va en la ventana', () => {
    expect(rail('admin')).toEqual(['/', '/agenda', '/pacientes', '/compartidos', '/estadisticas'])
    expect(homeFor('admin')).toBe('/')
  })

  it('estadísticas: quien tiene finanzas.ver (admin, terapeuta, auditor)', () => {
    expect(rail('terapeuta')).toContain('/estadisticas')
    expect(rail('recepcionista')).not.toContain('/estadisticas')
    expect(rail('supervisor')).not.toContain('/estadisticas')
  })

  it('Inicio: quien tiene panel.usar (todos menos el supervisor); /panel ya no está en el riel', () => {
    for (const rol of ['admin', 'terapeuta', 'recepcionista', 'auditor'] as const) expect(rail(rol)).toContain('/')
    expect(rail('supervisor')).not.toContain('/')
    expect(rail('admin')).not.toContain('/panel')
  })

  it('casos compartidos: admin y supervisor; el terapeuta los ve en la campana y la ficha', () => {
    expect(rail('terapeuta')).not.toContain('/compartidos')
    expect(rail('recepcionista')).not.toContain('/compartidos')
    expect(rail('auditor')).not.toContain('/compartidos')
  })

  it('en modo de un solo profesionista, Casos compartidos sale del riel', () => {
    expect(navFor('admin', true).map((i) => i.to)).toEqual(['/', '/agenda', '/pacientes', '/estadisticas'])
  })

  it('toda sección del riel tiene ícono, para el riel compacto', () => {
    const all = (['admin', 'terapeuta', 'recepcionista', 'supervisor', 'auditor'] as const).flatMap((r) => navFor(r))
    expect(all.filter((i) => !i.icon)).toEqual([])
  })
})
