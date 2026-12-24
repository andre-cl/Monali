import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { keyring } from '../crypto/keyring'

const ME = { email: 'a@ejemplo.mx', nombre: 'A', rol: 'admin', requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: true, organizacion: null, bloqueo_minutos: 10, factores: [] }
const EJEMPLO = { id: 5, nombres: 'Paciente', apellidos: 'de ejemplo', ejemplo: true, alta: '2026-11-22T16:00:00Z', ultima_atencion: null, archivado: null }

const REAL = { ...EJEMPLO, id: 1, nombres: 'Ana', apellidos: 'Real', ejemplo: false }

/** Admin en `path`. Hay ejemplo desde que se pide hasta que se borra; devuelve las escrituras. */
const serve = ({ real = false, path = '/' } = {}) => {
  vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
  let example = false
  const writes: string[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    let body: unknown = []
    if (url.endsWith('/api/auth/me')) body = ME
    else if (url.includes('/api/auth/csrf') || url.endsWith('/api/org')) body = { zona_horaria: 'America/Mexico_City' }
    else if (url.endsWith('/api/pacientes/ejemplo')) {
      writes.push(`${method} ejemplo`)
      example = method === 'POST'
      body = method === 'POST' ? EJEMPLO : {}
    } else if (/\/api\/pacientes(\?|$)/.test(url))
      body = url.includes('ejemplo=true') ? (example ? [EJEMPLO] : []) : [...(real ? [REAL] : []), ...(example ? [EJEMPLO] : [])]
    else if (url.endsWith('/api/pacientes/5')) body = EJEMPLO
    else if (url.endsWith('/api/mi-dia')) body = { citas: [] }
    else if (url.endsWith('/api/panel')) body = { ofrecidos: [], widgets: [{ id: 'citas_hoy', x: 0, y: 0, w: 8, h: 4 }] }
    return new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } })
  })
  render(<App initialPath={path} />)
  return writes
}

beforeEach(() => {
  localStorage.clear()
  sessionStorage.clear()
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('recorrido guiado', () => {
  it('crea el paciente de ejemplo, recorre los pasos y lo borra al terminar', async () => {
    const writes = serve()
    fireEvent.click(await screen.findByRole('button', { name: 'Empezar el recorrido' }))
    expect(await screen.findByText(/Inicio te muestra/)).toBeTruthy()
    for (let i = 0; i < 6; i++) fireEvent.click(await screen.findByRole('button', { name: 'Siguiente' }, { timeout: 2000 }))
    fireEvent.click(await screen.findByRole('button', { name: 'Terminar y borrar el ejemplo' }))
    await waitFor(() => expect(writes).toEqual(['POST ejemplo', 'DELETE ejemplo']))
    await waitFor(() => expect(screen.queryByRole('dialog', { name: /Recorrido/ })).toBeNull())
  }, 15_000) // en jsdom ningún ancla «se ve»: cada paso espera ~30 cuadros al respaldo (~0.5 s)

  it('cada paso lleva el foco al globo (teclado y lector lo alcanzan)', async () => {
    // El diálogo enfocado se anuncia con su título («Recorrido: paso N de M»).
    const focused = (name: RegExp) => expect(document.activeElement).toBe(screen.getByRole('dialog', { name }))
    serve()
    await waitFor(() => focused(/Recorrido de bienvenida/))
    fireEvent.click(screen.getByRole('button', { name: 'Empezar el recorrido' }))
    await waitFor(() => focused(/paso 1 de/), { timeout: 2000 })
    fireEvent.click(await screen.findByRole('button', { name: 'Siguiente' }, { timeout: 2000 }))
    await waitFor(() => focused(/paso 2 de/), { timeout: 2000 })
  })

  it('«Ahora no» no vuelve a ofrecerlo', async () => {
    const writes = serve()
    fireEvent.click(await screen.findByRole('button', { name: 'Ahora no' }))
    expect(screen.queryByRole('button', { name: 'Empezar el recorrido' })).toBeNull()
    cleanup()
    serve()
    await screen.findByRole('heading', { name: 'Inicio' })
    expect(screen.queryByRole('button', { name: 'Empezar el recorrido' })).toBeNull()
    expect(writes).toEqual([])
  })

  it('se relanza desde Preferencias aunque ya haya pacientes reales', async () => {
    localStorage.setItem('monali.recorrido.descartado', '1')
    const writes = serve({ real: true, path: '/?ajustes=preferencias' })
    fireEvent.click(await screen.findByRole('button', { name: 'Ver el recorrido de nuevo' }))
    expect(await screen.findByText(/Inicio te muestra/)).toBeTruthy()
    expect(writes).toEqual(['POST ejemplo'])
  })
})
