// @vitest-environment jsdom
import { WebAuthnError } from '@simplewebauthn/browser'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { Avisos } from '../ui/RegionAvisos'
import type { Me } from '../app/session'
import { Account } from './Account'

vi.mock('../crypto/keyring', () => ({ keyring: { fingerprint: () => 'AAAA BBBB' } }))
vi.mock('./ChangePassword', () => ({ ChangePassword: () => null }))
vi.mock('./Sessions', () => ({ Sessions: () => null }))
const startRegistration = vi.hoisted(() => vi.fn())
vi.mock('@simplewebauthn/browser', async (original) => ({
  ...(await original<typeof import('@simplewebauthn/browser')>()),
  startRegistration,
}))

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const ME: Me = {
  email: 'ana@ejemplo.mx',
  nombre: 'Ana',
  cedula: '',
  cedulas: [],
  cedula_documentos: 'todas',
  requiere_2fa: false,
  segundo_factor_activo: true,
  puede_inscribir_2fa: true,
  organizacion: null,
  rol: null,
  bloqueo_minutos: 10,
  factores: [{ id: 'accounts.totpdevice/1', tipo: 'totpdevice', nombre: 'Celular' }],
}

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

describe('Mi cuenta', () => {
  it('pide el segundo factor antes de quitar uno y reintenta (ASVS B-07)', async () => {
    let fresh = false
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      if (url === '/api/auth/me') return json(200, ME)
      if (url === '/api/auth/2fa/verificar') return ((fresh = true), json(200, ME))
      if (url === '/api/auth/2fa/quitar')
        return fresh ? json(200, {}) : json(403, { code: 'reautenticar', detail: 'Confirma con tu segundo factor.' })
      return json(200, {})
    })
    const client = new QueryClient()
    client.setQueryData(['me'], ME)
    render(
      <QueryClientProvider client={client}>
        <Avisos />
        <Account />
      </QueryClientProvider>,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Quitar' }))
    fireEvent.click(screen.getAllByRole('button', { name: 'Quitar' })[0])
    const code = await screen.findByLabelText(/Código/)
    fireEvent.change(code, { target: { value: '123 456' } })
    fireEvent.click(screen.getByRole('button', { name: 'Verificar' }))
    await waitFor(() =>
      expect(fetchMock.mock.calls.filter(([url]) => url === '/api/auth/2fa/quitar')).toHaveLength(2),
    )
    const verify = fetchMock.mock.calls.find(([url]) => url === '/api/auth/2fa/verificar')
    expect(verify?.[1]?.body).toBe('{"codigo":"123456"}')
    await waitFor(() => expect(screen.queryByLabelText(/Código/)).toBeNull())
  })

  const addPasskey = () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => json(200, url === '/api/auth/me' ? ME : { challenge: 'x' }))
    const client = new QueryClient()
    client.setQueryData(['me'], ME)
    render(
      <QueryClientProvider client={client}>
        <Avisos />
        <Account />
      </QueryClientProvider>,
    )
    fireEvent.click(screen.getByRole('button', { name: /Agregar llave de acceso/ }))
  }

  it('si el navegador no crea la passkey, lo dice en vez de culpar al servidor', async () => {
    startRegistration.mockRejectedValue(new DOMException('cancelada', 'NotAllowedError'))
    addPasskey()
    expect(await screen.findByText(/Tu navegador no creó la llave de acceso/)).toBeTruthy()
    expect(screen.queryByText(/hablar con el servidor/)).toBeNull()
  })

  it('avisa si esa passkey ya estaba registrada', async () => {
    startRegistration.mockRejectedValue(
      new WebAuthnError({ message: 'ya', code: 'ERROR_AUTHENTICATOR_PREVIOUSLY_REGISTERED', cause: new Error() }),
    )
    addPasskey()
    expect(await screen.findByText(/ya está registrada/)).toBeTruthy()
  })

  const renderWith = (me: Me, answer: (url: string, body: unknown) => Me) => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) =>
      json(200, answer(String(url), init?.body ? JSON.parse(String(init.body)) : null)),
    )
    const client = new QueryClient()
    client.setQueryData(['me'], me)
    render(
      <QueryClientProvider client={client}>
        <Avisos />
        <Account />
      </QueryClientProvider>,
    )
    return () => fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST').map(([url, init]) => [url, JSON.parse(String(init?.body))])
  }

  const FIJO: Me = { ...ME, nombre: 'Ana Ruiz', cedula: '1234567', cedulas: [{ grado: 'licenciatura', numero: '1234567' }] }

  it('nombre y cédula ya registrados no se pueden editar', () => {
    renderWith(FIJO, () => FIJO)
    expect(screen.getByText(/quedaron fijos/)).toBeTruthy()
    expect(screen.queryByLabelText(/^Nombre completo/)).toBeNull()
    expect(screen.queryByLabelText(/^Cédula profesional/)).toBeNull()
    expect(screen.getAllByText('1234567').length).toBeGreaterThan(0)
  })

  it('la cédula vacía se registra una vez, tras confirmarla', async () => {
    const posts = renderWith(ME, () => FIJO)
    expect(screen.queryByLabelText(/^Nombre completo/)).toBeNull() // el nombre ya está fijo
    fireEvent.change(screen.getByLabelText(/^Cédula profesional/), { target: { value: '1234567' } })
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    expect(await screen.findByText(/no se podrán cambiar después/)).toBeTruthy()
    expect(posts()).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: 'Son correctos' }))
    await waitFor(() => expect(posts()).toEqual([['/api/auth/perfil', { nombre: 'Ana', cedula: '1234567' }]]))
    expect(await screen.findByText(/quedaron fijos/)).toBeTruthy()
  })

  it('agrega una cédula de posgrado tras confirmarla y elige cuál sale en documentos', async () => {
    const CON_MAESTRIA: Me = { ...FIJO, cedulas: [...FIJO.cedulas, { grado: 'maestria', numero: '7654321' }] }
    const posts = renderWith(FIJO, () => CON_MAESTRIA)
    fireEvent.click(screen.getByRole('button', { name: /Grado/ }))
    fireEvent.click(screen.getByRole('option', { name: 'Maestría' }))
    fireEvent.change(screen.getByLabelText(/^Número de cédula/), { target: { value: '7654321' } })
    fireEvent.click(screen.getByRole('button', { name: 'Agregar cédula' }))
    expect(await screen.findByText('Maestría', { selector: 'dd' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Son correctos' }))
    await waitFor(() => expect(posts()).toEqual([['/api/auth/cedulas', { grado: 'maestria', numero: '7654321' }]]))
    fireEvent.click(await screen.findByRole('button', { name: /Cédula en documentos/ }))
    fireEvent.click(screen.getByRole('option', { name: 'La de mayor grado' }))
    await waitFor(() => expect(posts()[1]).toEqual(['/api/auth/cedulas/documentos', { modo: 'mayor' }]))
  })
})
