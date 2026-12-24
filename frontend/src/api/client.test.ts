// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError, api } from './client'

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  document.cookie = 'csrftoken=; expires=Thu, 01 Jan 1970 00:00:00 GMT'
})

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

describe('cliente de la API', () => {
  it('GET sin CSRF y con la cookie de sesión', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(json(200, { ok: 1 }))
    expect(await api<{ ok: number }>('/api/auth/me')).toEqual({ ok: 1 })
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/auth/me')
    expect(init?.credentials).toBe('same-origin')
    expect(new Headers(init?.headers).has('X-CSRFToken')).toBe(false)
  })

  it('pide el token CSRF una vez y lo manda en métodos que escriben', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      if (url === '/api/auth/csrf') {
        document.cookie = 'csrftoken=abc123'
        return json(200, {})
      }
      return json(200, { hecho: true })
    })
    await api('/api/pacientes', { method: 'POST', body: { nombres: 'Ana' } })
    const post = fetchMock.mock.calls.find(([url]) => url === '/api/pacientes')
    expect(new Headers(post?.[1]?.headers).get('X-CSRFToken')).toBe('abc123')
    expect(post?.[1]?.body).toBe('{"nombres":"Ana"}')
    await api('/api/pacientes', { method: 'POST', body: {} })
    expect(fetchMock.mock.calls.filter(([url]) => url === '/api/auth/csrf')).toHaveLength(1)
  })

  it('con HTTPS lee la cookie con prefijo __Host- (ASVS B-06)', async () => {
    // jsdom no deja escribir una cookie __Host- sin https: se simula document.cookie.
    vi.stubGlobal('document', { cookie: 'otra=1; __Host-csrftoken=seguro123' })
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(json(200, {}))
    await api('/api/pacientes', { method: 'POST', body: {} })
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(['/api/pacientes'])
    expect(new Headers(fetchMock.mock.calls[0][1]?.headers).get('X-CSRFToken')).toBe('seguro123')
  })

  it('convierte los errores del backend en ApiError con código y extras', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      json(400, { detail: 'La plantilla tiene errores.', code: 'plantilla', errores: [{ linea: 3 }] }),
    )
    const error = await api('/api/plantillas/validar').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 400, code: 'plantilla', detail: 'La plantilla tiene errores.' })
    expect((error as ApiError).extra.errores).toEqual([{ linea: 3 }])
  })

  it('un error sin JSON sigue siendo ApiError', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('<h1>502</h1>', { status: 502 }))
    await expect(api('/api/x')).rejects.toMatchObject({ status: 502, code: 'desconocido' })
  })

  it('sin conexión con el servidor es ApiError con status 0', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
    await expect(api('/api/x')).rejects.toMatchObject({ status: 0, code: 'sin_conexion' })
  })
})
