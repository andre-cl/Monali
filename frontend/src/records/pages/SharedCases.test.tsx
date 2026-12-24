import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../../App'
import { keyring } from '../../crypto/keyring'

const me = (rol: string) => ({ email: 'a@ejemplo.mx', nombre: 'A', rol, requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: true, organizacion: null, bloqueo_minutos: 10, factores: [] })
const caso = (uid: string, propio: boolean, extra = {}) => ({ uid, responsable: 7, responsable_nombre: 'Dra. Ruiz', pacientes: [1, 2], version_llave: 1, rotacion_pendiente: false, creado: '2026-11-20T10:00:00Z', notas: 3, propio, ...extra })

const serve = (rol: string, list: unknown[]) => {
  vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
  const urls: string[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input)
    urls.push(url)
    let body: unknown = []
    if (url.endsWith('/api/auth/me')) body = me(rol)
    else if (url.endsWith('/api/expedientes')) body = list
    else if (url.includes('/api/pacientes/')) body = { id: Number(url.split('/').pop()), nombres: 'Ana', apellidos: 'Prueba' }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  render(<App initialPath="/compartidos" />)
  return urls
}

const cases = () =>
  screen
    .getAllByRole('link')
    .map((l) => l.getAttribute('href'))
    .filter((h) => h?.startsWith('/expedientes/'))

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Casos compartidos (12g)', () => {
  it('el supervisor ve de quién es cada caso, sin pedir pacientes', async () => {
    const urls = serve('supervisor', [caso('a1', false), caso('b2', false, { responsable_nombre: '' })])
    await screen.findAllByRole('link', { name: /Caso del/ })
    expect(cases()).toEqual(['/expedientes/a1', '/expedientes/b2'])
    expect(screen.getByText(/Dra\. Ruiz/)).toBeTruthy()
    expect(screen.getByText(/#7/)).toBeTruthy() // sin nombre capturado
    expect(urls.some((u) => u.includes('/api/pacientes/'))).toBe(false) // capa A: no la ve
  })

  it('al terapeuta le muestra solo los que no son suyos, con nombres de pacientes', async () => {
    serve('terapeuta', [caso('mio', true), caso('suyo', false)])
    expect(await screen.findByRole('link', { name: 'Ana Prueba, Ana Prueba' })).toBeTruthy()
    expect(cases()).toEqual(['/expedientes/suyo'])
  })

  it('sin casos lo dice', async () => {
    serve('supervisor', [caso('mio', true)])
    expect(await screen.findByText('Nadie ha compartido un expediente contigo.')).toBeTruthy()
  })
})
