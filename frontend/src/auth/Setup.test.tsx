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

describe('asistente de primer arranque', () => {
  it('elige modo, cifrado y país, y luego crea la cuenta', async () => {
    const posts: unknown[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      if (String(input).endsWith('/api/setup') && init?.method === 'POST') posts.push(JSON.parse(String(init.body)))
      const body = { pendiente: true, paises: ['mx'], pais_predeterminado: 'mx' }
      return new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } })
    })
    render(<App initialPath="/bienvenida" />)
    fireEvent.change(await screen.findByLabelText(/Token de instalación/), { target: { value: 'abc' } })
    fireEvent.change(screen.getByLabelText(/Nombre del consultorio/), { target: { value: 'Clínica Sur' } })
    fireEvent.click(screen.getByRole('radio', { name: /Varias personas/ }))
    fireEvent.click(screen.getByRole('radio', { name: /De extremo a extremo/ }))
    expect(screen.getByRole('button', { name: /País/ }).textContent).toContain('México')
    expect(screen.getByRole('checkbox', { name: /segundo factor/ })).toHaveProperty('checked', true)
    expect(screen.getByRole('button', { name: 'Restaurar un respaldo' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }))

    fireEvent.change(await screen.findByLabelText(/^Tu nombre/), { target: { value: 'Ana Rui' } })
    // Varias personas: quien instala puede no atender pacientes, así que la cédula es opcional.
    expect(screen.getByLabelText(/^Cédula profesional/)).toHaveProperty('required', false)
    fireEvent.change(screen.getByLabelText(/Correo/), { target: { value: 'ana@ejemplo.mx' } })
    fireEvent.change(screen.getByLabelText(/^Contraseña nueva/), { target: { value: 'una-clave-larga-de-prueba' } })
    fireEvent.change(screen.getByLabelText(/^Repite/), { target: { value: 'una-clave-larga-de-prueba' } })
    const create = screen.getByRole('button', { name: 'Crear' })
    await waitFor(() => expect(create).toHaveProperty('disabled', false))
    fireEvent.click(create)

    // Antes de crear: revisar nombre y cédula, que ya no cambiarán. «Modificar» regresa con lo escrito.
    expect(await screen.findByText(/no se podrán cambiar después/)).toBeTruthy()
    expect(screen.getByText('Ana Rui')).toBeTruthy()
    expect(posts).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: 'Modificar' }))
    const name = await screen.findByLabelText(/^Tu nombre/)
    expect(name).toHaveProperty('value', 'Ana Rui')
    fireEvent.change(name, { target: { value: 'Ana Ruiz' } })
    fireEvent.change(screen.getByLabelText(/^Cédula profesional/), { target: { value: '1234567' } })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Crear' })).toHaveProperty('disabled', false))
    fireEvent.click(screen.getByRole('button', { name: 'Crear' }))
    expect(await screen.findByText('Ana Ruiz')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Son correctos' }))
    await screen.findByText('Guarda tu llave de recuperación')
    expect(posts).toEqual([
      expect.objectContaining({
        token: 'abc', organizacion: 'Clínica Sur', modo: 'multi', cifrado: 'e2e', pais: 'mx', requiere_2fa: true,
        nombre: 'Ana Ruiz', cedula: '1234567',
      }),
    ])
  })

  it('deja el segundo factor opcional si se desmarca', async () => {
    const posts: unknown[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      if (String(input).endsWith('/api/setup') && init?.method === 'POST') posts.push(JSON.parse(String(init.body)))
      const body = { pendiente: true, paises: ['mx'], pais_predeterminado: 'mx' }
      return new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } })
    })
    render(<App initialPath="/bienvenida" />)
    fireEvent.change(await screen.findByLabelText(/Token de instalación/), { target: { value: 'abc' } })
    fireEvent.change(screen.getByLabelText(/Nombre del consultorio/), { target: { value: 'Clínica Sur' } })
    fireEvent.click(screen.getByRole('checkbox', { name: /segundo factor/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }))
    fireEvent.change(await screen.findByLabelText(/^Tu nombre/), { target: { value: 'Ana Ruiz' } })
    // Consultorio de una persona: quien instala atiende, así que la cédula es obligatoria.
    expect(screen.getByLabelText(/^Cédula profesional/)).toHaveProperty('required', true)
    fireEvent.change(screen.getByLabelText(/^Cédula profesional/), { target: { value: '1234567' } })
    fireEvent.change(screen.getByLabelText(/Correo/), { target: { value: 'ana@ejemplo.mx' } })
    fireEvent.change(screen.getByLabelText(/^Contraseña nueva/), { target: { value: 'una-clave-larga-de-prueba' } })
    fireEvent.change(screen.getByLabelText(/^Repite/), { target: { value: 'una-clave-larga-de-prueba' } })
    const create = screen.getByRole('button', { name: 'Crear' })
    await waitFor(() => expect(create).toHaveProperty('disabled', false))
    fireEvent.click(create)
    fireEvent.click(await screen.findByRole('button', { name: 'Son correctos' }))
    await screen.findByText('Guarda tu llave de recuperación')
    expect(posts).toEqual([expect.objectContaining({ requiere_2fa: false, modo: 'mono', cedula: '1234567' })])
  })
})
