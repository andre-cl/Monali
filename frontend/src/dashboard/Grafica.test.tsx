import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { Grafica } from './Graficas'

const props = { titulo: 'PHQ-9 · Total', tipo: 'barras' as const, columna: 'Mes', series: ['Cobrado'], formato: String, archivo: 'x' }

describe('Grafica (fase 15b)', () => {
  afterEach(cleanup)

  it('con todo en cero dice que no hay datos en vez de dibujar ceros', () => {
    render(<Grafica {...props} filas={[{ etiqueta: 'Ene', valores: [0] }, { etiqueta: 'Feb', valores: [null] }]} />)
    expect(screen.getByText('Sin datos en este periodo.')).toBeTruthy()
    expect(screen.queryByRole('img')).toBeNull()
  })

  it('muestra su título y su ⋮ cambia la gráfica por la tabla y descarga el CSV', async () => {
    const { container } = render(<Grafica {...props} conTitulo filas={[{ etiqueta: 'Ene', valores: [3] }]} />)
    expect(container.querySelector('figcaption')?.textContent).toBe('PHQ-9 · Total')
    expect(screen.getByRole('img')).toBeTruthy()
    expect(container.querySelector('table')).toBeNull()
    const menu = () => fireEvent.click(screen.getByRole('button', { name: 'Opciones de la gráfica PHQ-9 · Total' }))
    menu()
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Ver tabla' }))
    expect(screen.queryByRole('img')).toBeNull()
    expect(screen.getByRole('region', { name: 'Tabla de PHQ-9 · Total' })).toBeTruthy()
    menu()
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Ver gráfica' }))
    expect(screen.getByRole('img')).toBeTruthy()
    URL.createObjectURL = vi.fn(() => 'blob:x')
    URL.revokeObjectURL = vi.fn()
    menu()
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Descargar CSV' }))
    expect(URL.createObjectURL).toHaveBeenCalledOnce()
  })
})
