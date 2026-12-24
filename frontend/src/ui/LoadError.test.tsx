import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../api/client'
import '../i18n'
import { Empty, LoadError } from './forms'

describe('LoadError', () => {
  afterEach(cleanup)

  it('un 404 dice que no existe, sin reintentar', () => {
    render(<LoadError error={new ApiError(404, {})} onRetry={() => {}} />)
    expect(screen.getByRole('alert').textContent).not.toBe('')
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('cualquier otro error ofrece reintentar', () => {
    const retry = vi.fn()
    render(<LoadError error={new TypeError('Failed to fetch')} onRetry={retry} />)
    fireEvent.click(screen.getByRole('button', { name: 'Volver a intentar' }))
    expect(retry).toHaveBeenCalledOnce()
  })
})

describe('Empty', () => {
  afterEach(cleanup)

  it('pinta el mensaje con la clase de estado vacío', () => {
    render(<Empty>Nada</Empty>)
    expect(screen.getByText('Nada').className).toBe('vacio')
  })
})
