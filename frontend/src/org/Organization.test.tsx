import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { keyring } from '../crypto/keyring'

const ME = { email: 'a@ejemplo.mx', nombre: 'A', rol: 'admin', requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: true, organizacion: null, bloqueo_minutos: 10, factores: [] }

/** Admin con la organización en `modo`; devuelve las llamadas PATCH a /api/org. */
const serve = (modo: string) => {
  vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
  const patches: unknown[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    let body: unknown = []
    if (url.endsWith('/api/auth/me')) body = ME
    else if (url.endsWith('/api/org/consultorios')) body = [{ id: 3, nombre: 'Centro', direccion: '', salas: [{ id: 5, nombre: 'Sala azul' }] }]
    else if (url.endsWith('/api/org/miembros')) body = [{ id: 7, usuario: 70, email: 'bea@ejemplo.mx', nombre: 'Bea', rol: 'terapeuta' }]
    else if (url.endsWith('/api/org')) {
      if (init?.method === 'PATCH') patches.push(JSON.parse(String(init.body)))
      body = { nombre: 'Consultorio', modo, requiere_2fa: false, propiedad: 'clinic', zona_horaria: 'America/Mexico_City', color: '', logo: false }
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  render(<App initialPath="/agenda?ajustes=organizacion" />)
  return patches
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Organización', () => {
  it('cada consultorio oculta sus acciones tras el lápiz y los campos tras su botón', async () => {
    serve('mono')
    const place = await screen.findByRole('region', { name: 'Centro' })
    expect(within(place).queryByRole('button', { name: /Quitar/ })).toBeNull()
    expect(within(place).queryByLabelText('Sala nueva')).toBeNull()
    fireEvent.click(within(place).getByRole('button', { name: 'Editar Centro' }))
    expect(within(place).getByRole('button', { name: /Quitar\s*Sala azul/ })).toBeTruthy()
    fireEvent.click(within(place).getByRole('button', { name: 'Nueva sala' }))
    expect(within(place).getByLabelText('Sala nueva')).toBeTruthy()

    expect(screen.queryByLabelText('Consultorio nuevo')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Agregar consultorio' }))
    expect(screen.getByLabelText('Consultorio nuevo')).toBeTruthy()
  })

  it('con un solo profesionista no muestra miembros, huellas ni propiedad', async () => {
    serve('mono')
    expect(await screen.findByLabelText('Modo')).toBeTruthy()
    expect(screen.queryByRole('heading', { name: 'Miembros' })).toBeNull()
    expect(screen.queryByRole('heading', { name: 'Huellas de tus colegas' })).toBeNull()
    expect(screen.queryByLabelText('Los expedientes nuevos pertenecen a')).toBeNull()
  })

  it('con varios usuarios los muestra', async () => {
    serve('multi')
    expect(await screen.findByRole('heading', { name: 'Miembros' })).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'Huellas de tus colegas' })).toBeTruthy()
    expect(screen.getByLabelText('Los expedientes nuevos pertenecen a')).toBeTruthy()
  })

  it('pasar a varios usuarios pregunta de quién son los expedientes y confirma dos veces', async () => {
    const patches = serve('mono')
    fireEvent.change(await screen.findByLabelText('Modo'), { target: { value: 'multi' } })
    const save = screen.getByRole('button', { name: 'Guardar cambios' }) as HTMLButtonElement
    expect(save.disabled).toBe(true)
    fireEvent.click(screen.getByRole('radio', { name: 'Cada terapeuta' }))
    expect(save.disabled).toBe(false)

    fireEvent.click(save)
    expect(screen.getByRole('alert').textContent).toContain('Cada terapeuta')
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByRole('alert')).toBeNull()

    fireEvent.click(save)
    fireEvent.click(screen.getByRole('button', { name: 'Sí, continuar' }))
    expect(patches).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: 'Sí, cambiar el modo' }))
    expect(await screen.findByText('Cambios guardados.')).toBeTruthy()
    expect(patches).toEqual([{ modo: 'multi', propiedad: 'therapist' }])
  })

  it('reinicia los factores de un miembro tras confirmar (ASVS B-18)', async () => {
    serve('multi')
    fireEvent.click(await screen.findByRole('button', { name: /Reiniciar segundo factor/ }))
    expect(screen.getByRole('alert').textContent).toContain('en persona o por teléfono')
    const calls = () => vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith('/reiniciar-factores'))
    expect(calls()).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: 'Sí, reiniciar' }))
    expect(await screen.findByText('Listo: Bea inscribirá un factor nuevo al entrar.')).toBeTruthy()
    expect(calls().map(([url, init]) => [url, init?.method])).toEqual([['/api/org/miembros/7/reiniciar-factores', 'POST']])
  })

  it('el color de marca sin contraste AA no se puede guardar', async () => {
    const patches = serve('mono')
    const color = await screen.findByLabelText('Color de marca')
    const save = screen.getByRole('button', { name: 'Guardar color' }) as HTMLButtonElement
    fireEvent.change(color, { target: { value: '#4caf50' } })
    expect(save.disabled).toBe(true)
    expect(screen.getByText(/no alcanza el contraste AA/)).toBeTruthy()
    fireEvent.change(color, { target: { value: '#1f5fa8' } })
    expect(save.disabled).toBe(false)
    fireEvent.click(save)
    expect(await screen.findByText('Color guardado.')).toBeTruthy()
    expect(patches).toEqual([{ color: '#1f5fa8' }])
  })
})
