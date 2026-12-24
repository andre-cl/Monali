import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { keyring } from '../crypto/keyring'

const me = { email: 'a@ejemplo.mx', nombre: 'A', rol: 'recepcionista', requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: true, organizacion: null, bloqueo_minutos: 10, factores: [] }
const p = (id: number) => ({ id, nombres: `Paciente${id}`, apellidos: 'Prueba', archivado: false, ejemplo: false })

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Lista de pacientes (14d)', () => {
  it('pide de 10 en 10 por nombre, pagina, ordena por columna y recuerda el tamaño (fase 15)', async () => {
    vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
    localStorage.removeItem('monali.pacientes.porPagina')
    const asked: URLSearchParams[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      let body: unknown = []
      if (url.endsWith('/api/auth/me')) body = me
      else if (url.includes('/api/pacientes/pagina?')) {
        const params = new URL(url, 'http://x').searchParams
        asked.push(params)
        const start = (Number(params.get('pagina')) - 1) * Number(params.get('por_pagina'))
        body = { total: 23, pacientes: Array.from({ length: Math.min(Number(params.get('por_pagina')), 23 - start) }, (_, i) => p(start + i + 1)) }
      }
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    })
    render(<App initialPath="/pacientes" />)
    expect(await screen.findByRole('link', { name: 'Paciente10 Prueba' })).toBeTruthy()
    expect(screen.queryByRole('link', { name: 'Paciente11 Prueba' })).toBeNull()
    const last = () => Object.fromEntries(asked[asked.length - 1])
    expect(last()).toMatchObject({ pagina: '1', por_pagina: '10', orden: 'nombre' })
    expect(screen.getByRole('status').textContent).toBe('1–10 de 23 pacientes')
    expect(screen.getByRole('columnheader', { name: /Nombre/ }).getAttribute('aria-sort')).toBe('ascending')

    fireEvent.click(screen.getByRole('button', { name: 'Página 3' }))
    expect(await screen.findByRole('link', { name: 'Paciente23 Prueba' })).toBeTruthy()
    expect(last()).toMatchObject({ pagina: '3' })
    expect(screen.getByRole('button', { name: 'Página 3' }).getAttribute('aria-current')).toBe('page')
    expect((screen.getByRole('button', { name: 'Siguiente' }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Anterior' }))
    await waitFor(() => expect(last()).toMatchObject({ pagina: '2' }))

    // Ordenar regresa a la primera página; en fechas, el primer clic pone lo más reciente arriba.
    fireEvent.click(screen.getByRole('button', { name: /Alta/ }))
    await waitFor(() => expect(last()).toMatchObject({ pagina: '1', orden: '-alta' }))
    expect(screen.getByRole('columnheader', { name: /Alta/ }).getAttribute('aria-sort')).toBe('descending')
    expect(screen.getByRole('columnheader', { name: /Nombre/ }).getAttribute('aria-sort')).toBe('none')
    fireEvent.click(screen.getByRole('button', { name: /Alta/ }))
    await waitFor(() => expect(last()).toMatchObject({ orden: 'alta' }))
    fireEvent.click(screen.getByRole('button', { name: /Nombre/ })) // ya en caché: no vuelve a pedir
    await waitFor(() => expect(screen.getByRole('columnheader', { name: /Nombre/ }).getAttribute('aria-sort')).toBe('ascending'))
    fireEvent.click(screen.getByRole('button', { name: /Nombre/ }))
    await waitFor(() => expect(last()).toMatchObject({ orden: '-nombre' }))

    fireEvent.click(screen.getByRole('button', { name: 'Página 2' }))
    await waitFor(() => expect(last()).toMatchObject({ pagina: '2' }))
    fireEvent.click(screen.getByRole('button', { name: /Pacientes por página/ }))
    fireEvent.click(await screen.findByRole('option', { name: '25' }))
    await waitFor(() => expect(last()).toMatchObject({ pagina: '1', por_pagina: '25' }))
    expect(localStorage.getItem('monali.pacientes.porPagina')).toBe('25')
    expect(await screen.findByRole('link', { name: 'Paciente23 Prueba' })).toBeTruthy()
    expect(screen.queryByRole('navigation', { name: 'Páginas' })).toBeNull() // una sola página
  })

  it('filtra los que me compartieron; la recepción no ve la casilla', async () => {
    vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
    const asked: string[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      let body: unknown = []
      if (url.endsWith('/api/auth/me')) body = { ...me, rol: 'terapeuta' }
      else if (url.includes('/api/pacientes/pagina?')) asked.push(url)
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    })
    render(<App initialPath="/pacientes" />)
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Compartidos conmigo' }))
    await waitFor(() => expect(asked.some((u) => u.includes('compartidos=true'))).toBe(true))
  })

  it('en modo de un solo profesionista no hay casilla de compartidos: no hay con quién', async () => {
    vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      const body = url.endsWith('/api/auth/me') ? { ...me, rol: 'admin', organizacion: { id: 1, nombre: 'C', modo: 'mono', color: '', logo: false } } : []
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    })
    render(<App initialPath="/pacientes" />)
    expect(await screen.findByRole('checkbox', { name: 'Ver archivados' })).toBeTruthy()
    expect(screen.queryByRole('checkbox', { name: 'Compartidos conmigo' })).toBeNull()
  })
})

describe('Alta con posible duplicado', () => {
  it('avisa con enlace a la ficha y deja crear de todos modos', async () => {
    vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
    const altas: Record<string, unknown>[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
      if (url.endsWith('/api/auth/me')) return json(me)
      if (url.endsWith('/api/pacientes') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body))
        altas.push(body)
        if (!body.forzar) {
          const coincidencias = [{ id: 7, nombres: 'José', apellidos: 'Núñez', fecha_nacimiento: '1990-05-01', archivado: '2026-01-01T00:00:00Z' }]
          return json({ detail: 'x', code: 'duplicado', coincidencias }, 409)
        }
        return json({ ...p(8), nombres: 'jose', apellidos: 'nunez' })
      }
      return json(url.includes('/api/pacientes/8') ? p(8) : [])
    })
    render(<App initialPath="/pacientes" />)
    fireEvent.click(await screen.findByRole('button', { name: 'Nuevo paciente' }))
    fireEvent.change(screen.getByLabelText(/^Nombres/), { target: { value: 'jose' } })
    fireEvent.change(screen.getByLabelText(/^Apellidos/), { target: { value: 'nunez' } })
    fireEvent.click(screen.getByRole('button', { name: 'Dar de alta' }))
    const link = await screen.findByRole('link', { name: /José Núñez/ })
    expect(link.getAttribute('href')).toBe('/pacientes/7')
    expect(link.textContent).toContain('archivado')
    fireEvent.click(screen.getByRole('button', { name: 'Crear de todos modos' }))
    await waitFor(() => expect(altas.at(-1)).toMatchObject({ nombres: 'jose', forzar: true }))
    expect(await screen.findByText('Paciente creado.')).toBeTruthy()
  })
})
