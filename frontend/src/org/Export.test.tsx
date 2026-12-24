import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { keyring } from '../crypto/keyring'

const ME = { email: 'a@ejemplo.mx', nombre: 'A', rol: 'admin', requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: true, organizacion: null, bloqueo_minutos: 10, factores: [] }
const fila = (uid: string, aprobada: boolean, solicito = 'A') => ({ uid, tipo: 'abierta', solicito, creada: '2026-11-28T16:00:00Z', caduca: '2026-11-29T16:00:00Z', aprobada })

/** Exportar en multiusuario (12b): devuelve las llamadas POST. */
const serve = (listado: Record<string, unknown>, creada = { uid: 'u1', aprobada: false }) => {
  vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
  const posts: [string, unknown][] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    let body: unknown = []
    if (url.endsWith('/api/auth/me')) body = ME
    else if (url.includes('/api/exportaciones')) {
      if (init?.method === 'POST') {
        posts.push([url, init.body ? JSON.parse(String(init.body)) : null])
        body = url.endsWith('/api/exportaciones') ? creada : {}
      } else body = listado
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  render(<App initialPath="/agenda?ajustes=exportar" />)
  return posts
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Exportar con aprobación', () => {
  it('si queda pendiente lo dice y no baja datos', async () => {
    const posts = serve({ mias: [], por_aprobar: [] })
    fireEvent.click(await screen.findByRole('radio', { name: 'Copia abierta (ZIP)' }))
    fireEvent.click(screen.getByRole('button', { name: 'Exportar' }))
    expect(await screen.findByText(/Otro admin tiene que aprobarla/)).toBeTruthy()
    expect(posts).toEqual([['/api/exportaciones', { tipo: 'abierta' }]])
  })

  it('lista las mías y aprueba las de otros', async () => {
    const posts = serve({ mias: [fila('m1', false), fila('m2', true)], por_aprobar: [fila('p1', false, 'Beto')] })
    expect(await screen.findByText('Esperando aprobación')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Continuar' })).toBeTruthy()
    expect(screen.getByText('Beto')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Aprobar' }))
    await waitFor(() => expect(posts).toEqual([['/api/exportaciones/p1/aprobar', null]]))
    expect(await screen.findByText(/tiene una hora para descargarla/)).toBeTruthy()
  })

  it('continuar fija el tipo y cambia el botón a descargar', async () => {
    serve({ mias: [fila('m2', true)], por_aprobar: [] })
    fireEvent.click(await screen.findByRole('button', { name: 'Continuar' }))
    expect(await screen.findByRole('button', { name: 'Descargar' })).toBeTruthy()
    expect((screen.getByRole('radio', { name: 'Copia abierta (ZIP)' }) as HTMLInputElement).checked).toBe(true)
  })
})
