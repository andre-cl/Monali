import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { keyring } from '../crypto/keyring'

const ME = { email: 'a@ejemplo.mx', nombre: 'Dra. Ruiz', rol: 'terapeuta', requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: true, organizacion: null, bloqueo_minutos: 10, factores: [] }
const PACIENTE = { id: 7, nombres: 'Ana', apellidos: 'Prueba', email: 'ana@ejemplo.mx', telefono: '', avisos_off: [], archivado: null, ejemplo: false, alta: '2026-11-20T10:00:00Z' }
const DETALLE = { uid: 'abc', responsable: 1, pacientes: [7], version_llave: 1, rotacion_pendiente: false, creado: '2026-11-20T10:00:00Z', acceso: null, llaves: [], secciones: {}, adjuntos: [] }

const serve = (activos: string[]) => {
  vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
  const patches: unknown[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    let body: unknown = []
    if (url.endsWith('/api/auth/me')) body = ME
    else if (url.includes('/api/auth/csrf')) body = {}
    else if (url.endsWith('/api/avisos/activos')) body = activos
    else if (url.endsWith('/api/expedientes/abc')) body = DETALLE
    else if (url.endsWith('/api/pacientes/7')) {
      if (init?.method === 'PATCH') patches.push(JSON.parse(String(init.body)))
      body = PACIENTE
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  return patches
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Avisos por paciente', () => {
  it('muestra un switch solo por los canales activos y apagarlo lo guarda', async () => {
    const patches = serve(['email', 'telegram'])
    render(<App initialPath="/pacientes/7" />)
    const email = await screen.findByRole('switch', { name: 'Por correo' })
    expect(screen.queryByRole('switch', { name: /WhatsApp/ })).toBeNull()
    expect((email as HTMLInputElement).checked).toBe(true)
    fireEvent.click(email)
    await waitFor(() => expect(patches).toEqual([{ avisos_off: ['email'] }]))
  })

  it('sin canales activos no hay switches', async () => {
    serve([])
    render(<App initialPath="/pacientes/7" />)
    await screen.findByRole('heading', { name: 'Ana Prueba' })
    expect(screen.queryByRole('switch')).toBeNull()
  })

  it('en el expediente, el nombre lleva a la ficha del paciente', async () => {
    serve([])
    render(<App initialPath="/expedientes/abc" />)
    const link = await screen.findByRole('link', { name: 'Ana Prueba' })
    expect(link.getAttribute('href')).toBe('/pacientes/7')
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Expediente de Ana Prueba')
  })
})
