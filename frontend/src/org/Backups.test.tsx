import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { keyring } from '../crypto/keyring'

const ME = { email: 'a@ejemplo.mx', nombre: 'A', rol: 'admin', requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: true, organizacion: null, bloqueo_minutos: 10, factores: [] }
const ARCHIVO = { nombre: 'monali-20261122-100000-000000.monali-respaldo', tamano: 2_500_000, fecha: '2026-11-22T16:00:00Z' }

/** Admin en Respaldos; devuelve las llamadas POST. */
const serve = (estado: Record<string, unknown>) => {
  vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
  const posts: [string, unknown][] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    let body: unknown = []
    let status = 200
    if (url.endsWith('/api/auth/me')) body = ME
    else if (url.includes('/api/auth/csrf')) body = {}
    else if (url.includes('/api/respaldos')) {
      if (init?.method === 'POST') {
        posts.push([url, init.body ? JSON.parse(String(init.body)) : null])
        status = url.endsWith('/api/respaldos') ? 202 : 200
        body = {}
      } else body = estado
    }
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  })
  render(<App initialPath="/agenda?ajustes=respaldos" />)
  return posts
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Respaldos', () => {
  it('sin destino lo dice y no deja respaldar', async () => {
    serve({ destino: '', llave: false, archivos: [], error: '' })
    expect(await screen.findByText(/no hay un destino/i)).toBeTruthy()
    expect((screen.getByRole('button', { name: 'Respaldar ahora' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('guarda la frase solo si las dos coinciden', async () => {
    const posts = serve({ destino: 'file:///data/respaldos', llave: false, archivos: [], error: '' })
    fireEvent.change(await screen.findByLabelText('Frase de respaldo'), { target: { value: 'una-frase-larga-de-prueba' } })
    fireEvent.change(screen.getByLabelText('Repite la frase'), { target: { value: 'otra' } })
    fireEvent.click(screen.getByRole('button', { name: 'Guardar frase' }))
    expect(await screen.findByText('Las frases no coinciden.')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Repite la frase'), { target: { value: 'una-frase-larga-de-prueba' } })
    fireEvent.click(screen.getByRole('button', { name: 'Guardar frase' }))
    await waitFor(() => expect(posts).toEqual([['/api/respaldos/frase', { frase: 'una-frase-larga-de-prueba' }]]))
  })

  it('lista los respaldos y respalda ahora', async () => {
    const posts = serve({ destino: 'file:///data/respaldos', llave: true, archivos: [ARCHIVO], error: '' })
    expect(await screen.findByText(ARCHIVO.nombre)).toBeTruthy()
    expect(screen.getByText(/2[.,]5 MB/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Respaldar ahora' }))
    await waitFor(() => expect(posts.map(([url]) => url)).toEqual(['/api/respaldos']))
    expect(await screen.findByText(/en unos minutos/)).toBeTruthy()
  })
})
