import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { keyring } from '../crypto/keyring'
import type { AiInfo } from './AiSettings'

const ME = { email: 'a@ejemplo.mx', nombre: 'A', rol: 'admin', requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: true, organizacion: null, bloqueo_minutos: 10, factores: [] }
const APAGADA: AiInfo = { activo: false, proveedor: 'openai', base_url: '', modelo: '', llave_guardada: false, local: false, transcripcion_url: '', transcripcion_modelo: '', transcripcion_llave_guardada: false, transcripcion_local: false, clis: { claude: { instalada: true, login: 'claude' }, codex: { instalada: false, login: 'codex login --device-auth' }, gemini: { instalada: false, login: 'gemini' }, copilot: { instalada: false, login: 'copilot' } } }

/** Admin en Inteligencia artificial; devuelve las llamadas que cambian algo. */
const serve = (info: AiInfo, reply?: unknown) => {
  vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
  const calls: [string, string, unknown][] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    let body: unknown = []
    if (url.endsWith('/api/auth/me')) body = ME
    else if (url.includes('/api/auth/csrf')) body = {}
    else if (url.includes('/api/ia')) {
      if (init?.method && init.method !== 'GET') {
        calls.push([init.method, url, init.body ? JSON.parse(String(init.body)) : null])
        body = reply ?? info
      } else body = info
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  render(<App initialPath="/agenda?ajustes=ia" />)
  return calls
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Inteligencia artificial', () => {
  it('llega apagada y recomienda IA local', async () => {
    serve(APAGADA)
    expect(await screen.findByRole('heading', { name: 'Inteligencia artificial' })).toBeTruthy()
    expect(((await screen.findByRole('checkbox', { name: 'Activa' })) as HTMLInputElement).checked).toBe(false)
    expect(screen.getByText(/Recomendamos un modelo local/)).toBeTruthy()
  })

  it('guarda sin reenviar la llave vacía', async () => {
    const calls = serve({ ...APAGADA, activo: true, base_url: 'http://localhost:11434/v1', modelo: 'llama3.1', llave_guardada: true, local: true })
    fireEvent.click(await screen.findByRole('button', { name: 'Guardar' }))
    await waitFor(() =>
      expect(calls).toEqual([['PUT', '/api/ia', { activo: true, proveedor: 'openai', base_url: 'http://localhost:11434/v1', modelo: 'llama3.1', llave: '', transcripcion_url: '', transcripcion_modelo: '', transcripcion_llave: '' }]]),
    )
    expect(screen.getByText(/Ya hay una guardada/)).toBeTruthy()
  })

  it('advierte cuando el proveedor está fuera de tu red', async () => {
    serve({ ...APAGADA, activo: true, proveedor: 'anthropic', base_url: 'https://nube', modelo: 'm', local: false })
    expect(await screen.findByText(/fuera de tu red/)).toBeTruthy()
  })

  it('guarda el servicio de transcripción y advierte si está en la nube', async () => {
    const calls = serve({ ...APAGADA, activo: true, base_url: 'http://localhost:11434/v1', modelo: 'llama3.1', local: true, transcripcion_url: 'https://nube/v1', transcripcion_modelo: 'whisper-1' })
    expect(await screen.findByText(/transcripción está fuera de tu red/)).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Modelo de transcripción'), { target: { value: 'whisper-large' } })
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    await waitFor(() => expect(calls[0][2]).toMatchObject({ transcripcion_url: 'https://nube/v1', transcripcion_modelo: 'whisper-large', transcripcion_llave: '' }))
  })

  it('la prueba muestra los modelos disponibles', async () => {
    const calls = serve({ ...APAGADA, activo: true, base_url: 'http://localhost:11434/v1', modelo: 'llama3.1', local: true }, { modelos: ['llama3.1', 'qwen2.5'] })
    fireEvent.click(await screen.findByRole('button', { name: 'Probar conexión' }))
    expect(await screen.findByText(/llama3.1, qwen2.5/)).toBeTruthy()
    expect(calls).toEqual([['POST', '/api/ia/prueba', null]])
  })

  it('con un plan de suscripción oculta dirección y llave y muestra cómo iniciar sesión', async () => {
    const calls = serve(APAGADA)
    fireEvent.change(await screen.findByLabelText('Proveedor'), { target: { value: 'codex' } })
    expect(screen.queryByLabelText('Dirección')).toBeNull()
    expect(screen.queryByLabelText('Llave de la API')).toBeNull()
    expect(screen.getByText('docker compose exec monali codex login --device-auth')).toBeTruthy()
    expect(screen.getByText(/no incluye esta CLI/)).toBeTruthy()
    expect(screen.getByText(/es personal/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    await waitFor(() => expect(calls[0]?.[2]).toMatchObject({ proveedor: 'codex', base_url: '', llave: '' }))
  })
})
