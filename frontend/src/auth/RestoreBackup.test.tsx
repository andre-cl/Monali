import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'

const NOMBRE = 'monali-20261122-100000-000000.monali-respaldo'

const serve = (restaurar: { status: number; body: unknown }) => {
  const posts: [string, unknown][] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    let body: unknown = {}
    let status = 200
    if (url.endsWith('/api/setup')) body = { pendiente: true }
    else if (url.endsWith('/api/respaldos/bienvenida')) {
      posts.push([url, JSON.parse(String(init?.body))])
      body = { destino: 'file:///data/respaldos', archivos: [{ nombre: NOMBRE, tamano: 10, fecha: '2026-11-22T16:00:00Z' }], error: '' }
    } else if (url.endsWith('/api/respaldos/bienvenida/restaurar')) {
      posts.push([url, JSON.parse(String(init?.body))])
      ;({ status, body } = restaurar)
    }
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  })
  render(<App initialPath="/bienvenida" />)
  return posts
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const restore = async () => {
  fireEvent.click(await screen.findByRole('button', { name: 'Restaurar un respaldo' }))
  fireEvent.change(screen.getByLabelText(/Token de instalación/), { target: { value: ' abc ' } })
  fireEvent.click(screen.getByRole('button', { name: 'Buscar respaldos' }))
  expect((await screen.findAllByText(new RegExp(NOMBRE))).length).toBeGreaterThan(0)
  fireEvent.change(screen.getByLabelText('Frase de respaldo'), { target: { value: 'una-frase-larga-de-prueba' } })
  fireEvent.click(screen.getByRole('button', { name: 'Restaurar' }))
}

describe('Restaurar en el primer arranque', () => {
  it('busca con el token, elige el más reciente y restaura', async () => {
    const posts = serve({ status: 200, body: {} })
    await restore()
    await waitFor(() => expect(posts.at(-1)).toEqual(['/api/respaldos/bienvenida/restaurar', { token: 'abc', nombre: NOMBRE, frase: 'una-frase-larga-de-prueba' }]))
    expect(await screen.findByRole('link', { name: 'Olvidé mi contraseña' })).toBeTruthy() // llegó a /entrar
  })

  it('muestra el error de frase incorrecta', async () => {
    serve({ status: 422, body: { code: 'frase', detail: 'La frase no es correcta o el archivo está dañado.' } })
    await restore()
    expect(await screen.findByText('La frase no es correcta o el archivo está dañado.')).toBeTruthy()
  })
})
