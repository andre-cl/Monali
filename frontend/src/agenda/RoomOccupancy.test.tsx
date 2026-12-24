import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import '../i18n'
import { addDays } from './dates'
import { RoomOccupancy } from './RoomOccupancy'

const TZ = 'America/Mexico_City' // UTC-6 todo el año
const ROOMS = new Map([
  [1, 'Sala 1'],
  [2, 'Sala 2'],
])
const OCCUPANCY = [
  { sala: 1, inicio: '2026-12-15T16:00:00Z', fin: '2026-12-15T17:30:00Z' }, // martes 10:00–11:30
  { sala: 2, inicio: '2026-12-14T15:00:00Z', fin: '2026-12-14T19:00:00Z' }, // lunes 09:00–13:00
]

afterEach(cleanup)

describe('Salas ocupadas', () => {
  it('día: una columna por sala con lo ocupado a su hora', () => {
    render(<RoomOccupancy rooms={ROOMS} occupancy={OCCUPANCY} days={['2026-12-15']} tz={TZ} />)
    const region = screen.getByRole('region', { name: 'Salas ocupadas' })
    expect(region.tabIndex).toBe(0)
    const [sala1, sala2] = within(region).getAllByRole('list')
    expect(within(sala1).getByRole('listitem').textContent).toMatch(/^10:00.*–11:30/)
    expect(within(sala1).getByRole('listitem').title).toMatch(/^10:00.*–11:30/) // hover cuando el texto no cabe
    expect(within(sala2).getByText('Libre todo el día')).toBeTruthy()
  })

  it('semana: horas por sala y día, con la carga marcada', () => {
    const days = Array.from({ length: 7 }, (_, i) => addDays('2026-12-14', i))
    render(<RoomOccupancy rooms={ROOMS} occupancy={OCCUPANCY} days={days} tz={TZ} />)
    const cells = (name: string) => within(screen.getByRole('row', { name: new RegExp(name) })).getAllByRole('cell')
    expect(cells('Sala 1')[1].textContent).toBe('1.5')
    expect(cells('Sala 1')[1].dataset.carga).toBe('baja')
    expect(cells('Sala 1')[0].textContent).toBe('—')
    expect(cells('Sala 2')[0].textContent).toBe('4')
    expect(cells('Sala 2')[0].dataset.carga).toBe('alta')
  })
})
