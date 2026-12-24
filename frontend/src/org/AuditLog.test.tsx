import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { keyring } from '../crypto/keyring'

const me = (rol: string) => ({ email: 'a@ejemplo.mx', nombre: 'A', rol, requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: true, organizacion: null, bloqueo_minutos: 10, factores: [] })
const EVENTOS = [
  { id: 2, created_at: '2026-03-02T16:00:00Z', actor_id: 7, action: 'agenda.solicitud_aprobar', object_type: 'scheduling.BookingRequest', object_id: '9', ip: null, data: {} },
  { id: 1, created_at: '2026-03-02T15:00:00Z', actor_id: 7, action: 'pacientes.ver', object_type: 'patients.Patient', object_id: '41', ip: null, data: {} },
]

/** La bitácora en Configuración; devuelve las URLs que pidió. */
const serve = (rol: string) => {
  vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
  const urls: string[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input)
    let body: unknown = []
    if (url.endsWith('/api/auth/me')) body = me(rol)
    else if (url.includes('/api/auth/csrf')) body = {}
    else if (url.endsWith('/api/org/miembros')) body = [{ usuario: 7, nombre: 'Ana López', email: 'ana@ejemplo.mx' }]
    else if (url.startsWith('/api/bitacora')) {
      urls.push(url)
      body = url.includes('accion=') ? [] : EVENTOS
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  render(<App initialPath="/agenda?ajustes=bitacora" />)
  return urls
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Bitácora', () => {
  it('nombra cada acción y enlaza la ficha del paciente a quien puede verla', async () => {
    serve('admin')
    expect(await screen.findByText('Aprobó una solicitud de cita')).toBeTruthy()
    const link = screen.getByRole('link', { name: /Abrir la ficha del paciente 41/ })
    expect(link.getAttribute('href')).toBe('/pacientes/41')
  })

  it('el auditor ve el ID sin enlace', async () => {
    serve('auditor')
    expect(await screen.findByText('Abrió la ficha de un paciente')).toBeTruthy()
    expect(screen.queryByRole('link', { name: /Abrir la ficha/ })).toBeNull()
  })

  it('filtra en el servidor, vuelve a la primera página y se pueden quitar los filtros', async () => {
    const urls = serve('admin')
    await screen.findByText('Aprobó una solicitud de cita')
    fireEvent.click(screen.getByRole('button', { name: /Persona/ }))
    fireEvent.click(screen.getByRole('option', { name: 'Ana López' }))
    fireEvent.click(screen.getByRole('button', { name: /Tipo de acción/ }))
    fireEvent.click(screen.getByRole('option', { name: 'Pacientes' }))
    await waitFor(() => expect(urls.at(-1)).toBe('/api/bitacora?limit=50&offset=0&actor=7&accion=pacientes'))
    expect(await screen.findByText('Ningún registro con estos filtros.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Quitar filtros' }))
    // Sin filtros vuelve la lista completa (la primera consulta, ya en caché).
    expect(await screen.findByText('Aprobó una solicitud de cita')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Quitar filtros' })).toBeNull()
  })
})
