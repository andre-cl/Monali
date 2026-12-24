import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { I18nProvider } from 'react-aria-components'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { DateInput } from './forms'
import { setPrefs } from './prefs'

const renderMx = (value: string, onChange = vi.fn()) =>
  render(
    <I18nProvider locale="es-MX">
      <DateInput label="Nacimiento" value={value} onChange={onChange} />
    </I18nProvider>,
  )

describe('DateInput', () => {
  afterEach(() => {
    cleanup()
    setPrefs({ fecha: 'auto', vista: 'corta' })
  })

  it('ordena los segmentos día / mes / año en es-MX', () => {
    renderMx('1990-03-21')
    const segments = screen.getAllByRole('spinbutton').map((s) => s.textContent)
    expect(segments).toEqual(['21', '03', '1990'])
  })

  it('vacío y sin foco dice día/mes/año', () => {
    renderMx('')
    expect(screen.getAllByRole('group', { name: 'Nacimiento' })[0].textContent).toMatch(/día.*mes.*año/)
  })

  it('devuelve el valor como AAAA-MM-DD', () => {
    const onChange = vi.fn()
    renderMx('1990-03-21', onChange)
    const day = screen.getAllByRole('spinbutton')[0]
    day.focus()
    fireEvent.keyDown(day, { key: 'ArrowUp' })
    expect(onChange).toHaveBeenLastCalledWith('1990-03-22')
  })

  it('escribe en el orden elegido en Preferencias', () => {
    setPrefs({ fecha: 'mdy' })
    renderMx('1990-03-21')
    expect(screen.getAllByRole('spinbutton').map((s) => s.textContent)).toEqual(['03', '21', '1990'])
  })

  it('con mes en texto, la fecha legible va debajo del campo', () => {
    setPrefs({ vista: 'larga' })
    renderMx('1990-03-21')
    expect(screen.getByText('21 de marzo de 1990')).toBeTruthy()
  })

  it('con solo números no repite la fecha debajo', () => {
    setPrefs({ vista: 'numeros' })
    const { container } = renderMx('1990-03-21')
    expect(container.querySelector('p.detalle')).toBeNull()
  })
})
