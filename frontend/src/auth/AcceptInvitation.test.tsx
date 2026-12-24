import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'

vi.mock('./newAccount', () => ({ newBundle: async () => ({ bundle: { acceso: 'x' }, recoveryText: 'ABCDEFGH' }) }))
vi.mock('./password', async (original) => ({
  ...(await original<typeof import('./password')>()),
  checkPassword: async () => ({ ok: true, score: 4, warning: '', suggestions: [] }),
}))

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const invite = (rol: string) => {
  const posts: unknown[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (_input, init) => {
    if (init?.method === 'POST') posts.push(JSON.parse(String(init.body)))
    const body = { email: 'ana@ejemplo.mx', organizacion: 'Clínica Sur', rol, tiene_cuenta: false }
    return new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } })
  })
  render(<App initialPath="/invitacion/abc" />)
  return posts
}

const fill = async (cedula?: string) => {
  fireEvent.change(await screen.findByLabelText(/^Tu nombre/), { target: { value: 'Ana Ruiz' } })
  if (cedula !== undefined) fireEvent.change(screen.getByLabelText(/^Cédula profesional/), { target: { value: cedula } })
  fireEvent.change(screen.getByLabelText(/^Contraseña nueva/), { target: { value: 'una-clave-larga-de-prueba' } })
  fireEvent.change(screen.getByLabelText(/^Repite/), { target: { value: 'una-clave-larga-de-prueba' } })
  const accept = screen.getByRole('button', { name: 'Aceptar invitación' })
  await waitFor(() => expect(accept).toHaveProperty('disabled', false))
  fireEvent.click(accept)
}

describe('aceptar invitación', () => {
  it('terapeuta: pide la cédula y la confirma antes de crear la cuenta', async () => {
    const posts = invite('terapeuta')
    expect(await screen.findByLabelText(/^Cédula profesional/)).toHaveProperty('required', true)
    await fill('1234567')
    expect(await screen.findByText(/no se podrán cambiar después/)).toBeTruthy()
    expect(posts).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: 'Son correctos' }))
    await screen.findByText('Guarda tu llave de recuperación')
    expect(posts).toEqual([expect.objectContaining({ token: 'abc', nombre: 'Ana Ruiz', cedula: '1234567' })])
  })

  it('recepción: la cédula no aplica', async () => {
    const posts = invite('recepcionista')
    await fill()
    expect(screen.queryByLabelText(/^Cédula profesional/)).toBeNull()
    fireEvent.click(await screen.findByRole('button', { name: 'Son correctos' }))
    await screen.findByText('Guarda tu llave de recuperación')
    expect(posts).toEqual([expect.objectContaining({ nombre: 'Ana Ruiz', cedula: '' })])
  })
})
