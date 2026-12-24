import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { stubDecoder } from '../records/stubDecoder'
import { Transcripcion } from './Transcripcion'

const PLANTILLAS = [
  { id: 3, nombre: 'Libre', version: 1, predeterminada: false },
  {
    id: 7,
    nombre: { es: 'SOAP', en: 'SOAP' },
    version: 2,
    predeterminada: true,
  },
]
type Llamada = {
  url: string
  method: string
  body: unknown
  credentials?: RequestCredentials
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

/** `estado`: lo que responde /transcripcion (o un error con su código). */
function serve(estado: { status?: number; body: unknown }) {
  const calls: Llamada[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    calls.push({
      url,
      method,
      body: init?.body,
      credentials: init?.credentials,
    })
    let body: unknown = {}
    let status = 200
    if (url.endsWith('/transcripcion')) ({ status = 200, body } = estado)
    else if (url.endsWith('/mi-audio')) body = JSON.parse(String(init?.body))
    else if (url.endsWith('/api/plantillas')) body = PLANTILLAS
    else if (url.includes('/transcribir')) body = { texto: 'Paciente: dormí mejor.' }
    else if (url.endsWith('/audio/transcriptions')) body = { text: 'Directo: dormí mejor.' }
    else if (url.endsWith('/uso')) return new Response(null, { status: 204 })
    return new Response(JSON.stringify(body), {
      status,
      headers: { 'Content-Type': 'application/json' },
    })
  })
  const onResumir = vi.fn()
  const onGuardar = vi.fn()
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  render(
    <QueryClientProvider client={client}>
      <Transcripcion uid="abc" busy={false} onResumir={onResumir} onGuardar={onGuardar} />
    </QueryClientProvider>,
  )
  return { calls, onResumir, onGuardar }
}

const subir = async (bytes = [1, 2, 3]) => {
  const input = (await screen.findByLabelText('Subir audio')) as HTMLInputElement
  fireEvent.change(input, {
    target: {
      files: [
        new File([new Uint8Array(bytes)], 'sesion.webm', {
          type: 'audio/webm',
        }),
      ],
    },
  })
}

const enviados = (calls: Llamada[]) => calls.filter((c) => c.url.includes('/transcribir') || c.url.endsWith('/audio/transcriptions'))

describe('Transcripción de sesiones', () => {
  it('sin consentimiento de grabación no hay grabador ni campo de archivo', async () => {
    serve({
      status: 403,
      body: {
        code: 'sin_consentimiento',
        detail: 'El paciente no ha firmado el consentimiento de grabación o lo revocó.',
      },
    })
    expect(await screen.findByText(/consentimiento de grabación/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Grabar' })).toBeNull()
    expect(screen.queryByLabelText('Subir audio')).toBeNull()
  })

  it('el audio no sale antes de confirmar y se descarta al transcribir', async () => {
    const { calls, onResumir } = serve({
      body: { local: true, directo: null },
    })
    await subir()
    expect(await screen.findByText(/Audio listo/)).toBeTruthy()
    expect(enviados(calls)).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: 'Enviar a transcribir' }))
    expect(await screen.findByText('Paciente: dormí mejor.')).toBeTruthy()
    const [envio] = enviados(calls)
    expect(envio.url).toBe('/api/ia/expedientes/abc/transcribir?confirmado=true')
    expect(envio.body).toBeInstanceOf(Blob)
    expect(screen.queryByText(/Audio listo/)).toBeNull()
    await waitFor(() => expect((screen.getByLabelText('Plantilla del borrador') as HTMLSelectElement).value).toBe('7'))
    fireEvent.click(screen.getByRole('button', { name: 'Resumir en un borrador' }))
    expect(onResumir).toHaveBeenCalledWith('Paciente: dormí mejor.', 7, null) // descartado
  })

  it('el interruptor de guardar el audio es de cada terapeuta (fase 13f)', async () => {
    const { calls } = serve({ body: { local: true, directo: null, guardar_audio: false } })
    const casilla = await screen.findByRole('checkbox', { name: /Guardar el audio/ })
    expect((casilla as HTMLInputElement).checked).toBe(false)
    fireEvent.click(casilla)
    await waitFor(() => expect(calls.some((c) => c.url === '/api/ia/mi-audio' && c.method === 'PUT')).toBe(true))
    const put = calls.find((c) => c.method === 'PUT')!
    expect(JSON.parse(String(put.body))).toEqual({ guardar: true })
  })

  it('con el interruptor encendido el audio viaja al borrador para guardarse cifrado', async () => {
    stubDecoder(true)
    const { onGuardar } = serve({ body: { local: true, directo: null, guardar_audio: true } })
    await subir([0x1a, 0x45, 0xdf, 0xa3, 1, 2, 3])
    fireEvent.click(await screen.findByRole('button', { name: 'Enviar a transcribir' }))
    expect(await screen.findByText('Paciente: dormí mejor.')).toBeTruthy()
    await waitFor(() => expect((screen.getByLabelText('Plantilla del borrador') as HTMLSelectElement).value).toBe('7'))
    fireEvent.click(screen.getByRole('button', { name: 'Borrador solo con la transcripción' }))
    const [, , audio] = onGuardar.mock.calls[0] as [string, number, File]
    expect(audio.name).toBe('sesion.webm')
  })

  it('un audio que no reconoce no se guarda, y lo dice', async () => {
    const { onGuardar } = serve({ body: { local: true, directo: null, guardar_audio: true } })
    await subir()
    fireEvent.click(await screen.findByRole('button', { name: 'Enviar a transcribir' }))
    expect(await screen.findByText(/no se puede guardar/)).toBeTruthy()
    await waitFor(() => expect((screen.getByLabelText('Plantilla del borrador') as HTMLSelectElement).value).toBe('7'))
    fireEvent.click(screen.getByRole('button', { name: 'Borrador solo con la transcripción' }))
    expect(onGuardar).toHaveBeenCalledWith('Paciente: dormí mejor.', 7, null)
  })

  it('con firma de audio pero contenido que no decodifica no se guarda, y lo dice (fase 13h)', async () => {
    stubDecoder(false)
    const { onGuardar } = serve({ body: { local: true, directo: null, guardar_audio: true } })
    await subir([0x1a, 0x45, 0xdf, 0xa3, 1, 2, 3])
    fireEvent.click(await screen.findByRole('button', { name: 'Enviar a transcribir' }))
    expect(await screen.findByText(/no se puede guardar/)).toBeTruthy()
    await waitFor(() => expect((screen.getByLabelText('Plantilla del borrador') as HTMLSelectElement).value).toBe('7'))
    fireEvent.click(screen.getByRole('button', { name: 'Borrador solo con la transcripción' }))
    expect(onGuardar).toHaveBeenCalledWith('Paciente: dormí mejor.', 7, null)
  })

  it('con un servicio en la nube pide aceptar la advertencia', async () => {
    const { calls } = serve({ body: { local: false, directo: null } })
    await subir()
    const enviar = await screen.findByRole('button', {
      name: 'Enviar a transcribir',
    })
    expect(enviar.hasAttribute('disabled')).toBe(true)
    fireEvent.click(enviar)
    expect(enviados(calls)).toEqual([])
    fireEvent.click(screen.getByRole('checkbox', { name: /fuera de mi red/ }))
    fireEvent.click(enviar)
    await waitFor(() => expect(enviados(calls)).toHaveLength(1))
  })

  it('en E2E el audio sale directo al servicio local, sin la cookie de Monali', async () => {
    const { calls } = serve({
      body: {
        local: true,
        directo: { base_url: 'http://localhost:8080/v1', modelo: 'whisper-1' },
      },
    })
    await subir()
    fireEvent.click(await screen.findByRole('button', { name: 'Enviar a transcribir' }))
    expect(await screen.findByText('Directo: dormí mejor.')).toBeTruthy()
    expect(calls.some((c) => c.url === '/api/ia/expedientes/abc/transcripcion/uso')).toBe(true)
    const [envio] = enviados(calls)
    expect(envio.url).toBe('http://localhost:8080/v1/audio/transcriptions')
    expect(envio.credentials).toBe('omit')
    expect(calls.some((c) => c.url.includes('/transcribir'))).toBe(false)
  })

  it('muestra un indicador visible mientras graba', async () => {
    const track = { stop: vi.fn() }
    const stream = { getTracks: () => [track] }
    vi.stubGlobal('navigator', {
      ...navigator,
      mediaDevices: { getUserMedia: vi.fn().mockResolvedValue(stream) },
    })
    class FakeRecorder {
      mimeType = 'audio/webm;codecs=opus'
      stream = stream
      ondataavailable: ((e: { data: Blob }) => void) | null = null
      onstop: (() => void) | null = null
      start() {}
      stop() {
        this.ondataavailable?.({ data: new Blob([new Uint8Array(4)]) })
        this.onstop?.()
      }
    }
    vi.stubGlobal('MediaRecorder', FakeRecorder)
    serve({ body: { local: true, directo: null } })
    fireEvent.click(await screen.findByRole('button', { name: 'Grabar' }))
    expect((await screen.findByRole('status')).textContent).toMatch(/Grabando 00:00/)
    fireEvent.click(screen.getByRole('button', { name: 'Detener' }))
    expect(await screen.findByText(/Audio listo/)).toBeTruthy()
    expect(track.stop).toHaveBeenCalled()
    vi.unstubAllGlobals()
  })
})
