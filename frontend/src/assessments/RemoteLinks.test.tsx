import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { RemoteLinks } from './RemoteLinks'

// libsodium no acepta los Uint8Array de jsdom; el par del link se prueba en records/client.test.ts.
vi.mock('../records/client', async (original) => ({
  ...(await original<typeof import('../records/client')>()),
  remoteKeypair: () => ({ publicKey: new Uint8Array(32), privateKey: new Uint8Array(32) }),
}))
vi.mock('../crypto/keys', async (original) => ({ ...(await original<typeof import('../crypto/keys')>()), b64e: () => 'AAAA' }))

const R = '00000000-0000-0000-0000-00000000000a'
const TEST = { id: 1, clave: 'phq9', nombre: { es: 'PHQ-9' }, version: 1, activa: true, incluida: true }

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

function serve(created: { url: string; solo_red_local: boolean }) {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    let body: unknown = {}
    if (url.endsWith('/api/pruebas')) body = [TEST]
    else if (url.endsWith('/pruebas/links')) body = init?.method === 'POST' ? created : { activa: true, links: [] }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <RemoteLinks uid={R} latest={{ keyId: 'rec:a:1', key: new Uint8Array(32) }} test={TEST} />
    </QueryClientProvider>,
  )
}

describe('Link remoto', () => {
  it('avisa cuando el link solo abre dentro de la red local', async () => {
    serve({ url: 'http://192.168.1.10/p/abc', solo_red_local: true })
    fireEvent.click(await screen.findByRole('button', { name: 'Enviar link' }))
    expect(await screen.findByDisplayValue('http://192.168.1.10/p/abc')).toBeTruthy()
    expect(screen.getByText(/solo abre dentro de tu red/)).toBeTruthy()
  })

  it('no avisa con una dirección pública', async () => {
    serve({ url: 'https://203.0.113.5/p/abc', solo_red_local: false })
    fireEvent.click(await screen.findByRole('button', { name: 'Enviar link' }))
    expect(await screen.findByDisplayValue('https://203.0.113.5/p/abc')).toBeTruthy()
    expect(screen.queryByText(/solo abre dentro de tu red/)).toBeNull()
  })
})
