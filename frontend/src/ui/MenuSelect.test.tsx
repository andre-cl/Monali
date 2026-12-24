import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { MenuSelect } from './forms'

const OPTIONS = [
  { id: 'bloqueo', label: 'Bloqueo' },
  { id: 'extra', label: 'Horario extra' },
]

describe('MenuSelect', () => {
  afterEach(cleanup)

  it('muestra la opción elegida y avisa al elegir otra', () => {
    const onChange = vi.fn()
    render(<MenuSelect label="Tipo" value="bloqueo" options={OPTIONS} onChange={onChange} />)
    const trigger = screen.getByRole('button', { name: /Tipo/ })
    expect(trigger.textContent).toContain('Bloqueo')
    fireEvent.click(trigger)
    fireEvent.click(screen.getByRole('option', { name: 'Horario extra' }))
    expect(onChange).toHaveBeenCalledWith('extra')
  })
})
