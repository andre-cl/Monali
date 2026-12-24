import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { keyring } from '../crypto/keyring'
import { openRecord } from '../records/openRecord'

vi.mock('../records/openRecord', () => ({ openRecord: vi.fn(async () => 'nuevo') }))

const me = (rol: string) => ({ email: 'a@ejemplo.mx', nombre: 'A', rol, requiere_2fa: false, segundo_factor_activo: false, puede_inscribir_2fa: true, organizacion: null, bloqueo_minutos: 10, factores: [] })
const p = (id: number, nombres: string) => ({ id, nombres, apellidos: 'Prueba', archivado: false, ejemplo: false })

const serve = (rol: string) => {
  vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input)
    let body: unknown = []
    if (url.endsWith('/api/auth/me')) body = me(rol)
    else if (url.endsWith('/api/pacientes/1')) body = p(1, 'Ana')
    else if (url.includes('/api/pacientes?')) body = [p(1, 'Ana'), p(2, 'Beto'), p(3, 'Caro')]
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  render(<App initialPath="/pacientes/1" />)
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Expediente de pareja o familia (12g)', () => {
  it('elige a los demás pacientes y abre un solo expediente para todos', async () => {
    serve('terapeuta')
    fireEvent.click(await screen.findByRole('button', { name: 'Expediente de pareja o familia' }))
    // Ventana flotante, no despliegue dentro del riel.
    const dialog = await screen.findByRole('dialog', { name: 'Expediente de pareja o familia' })
    const open = within(dialog).getByRole('button', { name: 'Abrir expediente compartido' })
    expect((open as HTMLButtonElement).disabled).toBe(true)
    expect(screen.queryByRole('checkbox', { name: 'Ana Prueba' })).toBeNull() // ya es de este paciente
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Beto Prueba' }))
    fireEvent.click(screen.getByRole('checkbox', { name: 'Caro Prueba' }))
    fireEvent.click(screen.getByRole('checkbox', { name: 'Caro Prueba' })) // se arrepiente
    fireEvent.click(open)
    await waitFor(() => expect(openRecord).toHaveBeenCalledWith([1, 2]))
  })

  it('la recepción no lo ve', async () => {
    serve('recepcionista')
    expect(await screen.findByRole('heading', { name: 'Ana Prueba' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Expediente de pareja o familia' })).toBeNull()
  })

  it('un expediente que me compartieron sale en la ficha con su responsable y no impide abrir el mío', async () => {
    vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      let body: unknown = []
      if (url.endsWith('/api/auth/me')) body = me('terapeuta')
      else if (url.endsWith('/api/pacientes/1')) body = p(1, 'Ana')
      else if (url.includes('/api/expedientes?paciente=1'))
        body = [{ uid: 'e1', creado: '2026-12-01T10:00:00Z', notas: 2, propio: false, responsable_nombre: 'Dra. Ruiz' }]
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    })
    render(<App initialPath="/pacientes/1" />)
    expect(await screen.findByText('Compartido por Dra. Ruiz')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Abrir expediente' })).toBeTruthy()
  })

  it('con su expediente individual no ofrece abrir otro; uno de pareja no cuenta', async () => {
    vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      let body: unknown = []
      if (url.endsWith('/api/auth/me')) body = me('terapeuta')
      else if (url.endsWith('/api/pacientes/1')) body = p(1, 'Ana')
      else if (url.includes('/api/expedientes?paciente=1'))
        body = [{ uid: 'e1', creado: '2026-12-01T10:00:00Z', notas: 0, propio: true, pacientes: [1], responsable_nombre: 'A' }]
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    })
    render(<App initialPath="/pacientes/1" />)
    expect(await screen.findByRole('link', { name: 'Ver expediente' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Abrir expediente' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Abrir otro expediente' })).toBeNull()
    cleanup()
    vi.restoreAllMocks()
    vi.spyOn(keyring, 'isUnlocked').mockReturnValue(true)
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      let body: unknown = []
      if (url.endsWith('/api/auth/me')) body = me('terapeuta')
      else if (url.endsWith('/api/pacientes/1')) body = p(1, 'Ana')
      else if (url.includes('/api/expedientes?paciente=1'))
        body = [{ uid: 'e2', creado: '2026-12-01T10:00:00Z', notas: 0, propio: true, pacientes: [1, 2], responsable_nombre: 'A' }]
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    })
    render(<App initialPath="/pacientes/1" />)
    expect(await screen.findByRole('button', { name: 'Abrir expediente' })).toBeTruthy()
  })
})
