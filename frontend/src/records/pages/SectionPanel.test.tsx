import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../../i18n'
import { encryptSection } from '../client'
import { SectionPanel } from './SectionPanel'

// libsodium no acepta los Uint8Array de jsdom; el cifrado se prueba en records/client.test.ts.
vi.mock('../client', async (original) => ({
  ...(await original<typeof import('../client')>()),
  encryptSection: vi.fn(() => ({ sobre: 'x' })),
}))

const URI = 'http://id.who.int/icd/release/11/mms/3'
const UID = '00000000-0000-0000-0000-00000000000a'

function serve() {
  const urls: string[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input)
    urls.push(url)
    const body = url.includes('version=cie11') ? [{ clave: '6B00', descripcion: 'Ansiedad sintética', uri: URI }] : []
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <SectionPanel uid={UID} section="diagnosticos" keys={new Map()} latest={{ keyId: 'k', key: new Uint8Array(32) }} canWrite />
    </QueryClientProvider>,
  )
  fireEvent.click(screen.getByRole('button', { name: 'Editar' }))
  return urls
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Diagnósticos CIE', () => {
  it('busca en la CIE-11 por omisión, cita a la OMS y guarda clave, título y URI', async () => {
    const urls = serve()
    fireEvent.change(screen.getByRole('searchbox', { name: /catálogo CIE/ }), { target: { value: 'ansiedad' } })
    fireEvent.click(await screen.findByRole('button', { name: 'Agregar' }))
    expect(urls.some((u) => u.includes('/api/catalogos/cie?version=cie11&q=ansiedad'))).toBe(true)
    expect(screen.getByRole('link', { name: /CIE-11/ }).getAttribute('href')).toBe('https://icd.who.int/browse11')
    fireEvent.click(screen.getByRole('button', { name: 'Guardar versión nueva' }))
    await waitFor(() => expect(encryptSection).toHaveBeenCalled())
    expect(vi.mocked(encryptSection).mock.calls[0][5]).toEqual({
      diagnosticos: [{ codigo: '6B00', descripcion: 'Ansiedad sintética', version: 'cie11', uri: URI }],
      texto: '',
    })
  })

  it('lo agregado vive en su propia región, aparte del buscador', async () => {
    serve()
    const agregados = screen.getByRole('region', { name: 'Diagnósticos agregados' })
    expect(within(agregados).getByText(/Sin diagnósticos/)).toBeTruthy()
    fireEvent.change(screen.getByRole('searchbox', { name: /catálogo CIE/ }), { target: { value: 'ansiedad' } })
    fireEvent.click(await screen.findByRole('button', { name: 'Agregar' }))
    expect(within(agregados).getByRole('button', { name: 'Quitar' })).toBeTruthy()
    expect(within(agregados).queryByRole('searchbox')).toBeNull()
  })

  it('si la CIE-10 no se ha importado, lo dice en vez de quedarse en blanco', async () => {
    serve()
    fireEvent.click(screen.getByRole('button', { name: /Catálogo/ }))
    fireEvent.click(screen.getByRole('option', { name: 'CIE-10' }))
    expect(await screen.findByText(/no se ha importado/)).toBeTruthy()
  })
})
