import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { I18nProvider } from 'react-aria-components'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { TimeInput } from './forms'
import { setPrefs } from './prefs'

const flecha = (nombre: string) => document.querySelectorAll(`[data-rueda="${nombre}"]`)

const renderMx = (value: string, onChange = vi.fn(), isReadOnly = false) =>
  render(
    <I18nProvider locale="es-MX">
      <TimeInput label="Hora" value={value} onChange={onChange} isReadOnly={isReadOnly} />
    </I18nProvider>,
  )

describe('TimeInput', () => {
  afterEach(cleanup)

  it('muestra hora y minutos como segmentos, no como lista', () => {
    setPrefs({ hora: '24' })
    renderMx('10:30')
    expect(screen.getAllByRole('spinbutton').map((s) => s.textContent)).toEqual(['10', '30'])
    expect(screen.queryByRole('listbox')).toBeNull()
  })

  it('devuelve el valor como HH:MM', () => {
    setPrefs({ hora: '24' })
    const onChange = vi.fn()
    renderMx('10:30', onChange)
    const hour = screen.getAllByRole('spinbutton')[0]
    hour.focus()
    fireEvent.keyDown(hour, { key: 'ArrowUp' })
    expect(onChange).toHaveBeenLastCalledWith('11:30')
  })

  it('muestra la hora y los minutos vecinos, sin a. m./p. m. en 24 h', () => {
    setPrefs({ hora: '24' })
    const { container } = renderMx('10:00')
    expect([...container.querySelectorAll('.rueda-vecino')].map((v) => v.textContent)).toEqual(['09', '11', '45', '15'])
    expect(flecha('Cambiar a. m./p. m.')).toHaveLength(0)
  })

  it('las flechas de minutos van de 15 en 15 y redondean', () => {
    setPrefs({ hora: '24' })
    const onChange = vi.fn()
    renderMx('10:07', onChange)
    fireEvent.click(flecha('Minutos siguientes')[0])
    expect(onChange).toHaveBeenLastCalledWith('10:15')
    fireEvent.click(flecha('Minutos anteriores')[0])
    expect(onChange).toHaveBeenLastCalledWith('10:00')
  })

  it('en 12 h muestra la hora vecina en 12 h y cambia el periodo', () => {
    setPrefs({ hora: '12' })
    const onChange = vi.fn()
    const { container } = renderMx('18:00', onChange)
    expect([...container.querySelectorAll('.rueda-vecino')].slice(0, 2).map((v) => v.textContent)).toEqual(['05', '07'])
    fireEvent.click(flecha('Cambiar a. m./p. m.')[0])
    expect(onChange).toHaveBeenLastCalledWith('06:00')
  })

  it('la rueda hacia arriba trae la hora de arriba', () => {
    setPrefs({ hora: '24' })
    const onChange = vi.fn()
    renderMx('10:00', onChange)
    const hora = screen.getAllByRole('spinbutton')[0]
    hora.focus()
    fireEvent.wheel(hora, { deltaY: -100 })
    expect(onChange).toHaveBeenLastCalledWith('09:00')
  })

  it('sin foco la rueda no cambia la hora', () => {
    setPrefs({ hora: '24' })
    const onChange = vi.fn()
    renderMx('10:00', onChange)
    fireEvent.wheel(screen.getAllByRole('spinbutton')[0], { deltaY: -100 })
    expect(onChange).not.toHaveBeenCalled()
  })

  it('en solo lectura no hay flechas', () => {
    setPrefs({ hora: '24' })
    renderMx('10:00', vi.fn(), true)
    expect(document.querySelectorAll('.rueda-flecha')).toHaveLength(0)
  })
})
