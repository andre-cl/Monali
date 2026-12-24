import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import '../i18n'
import { Skeleton } from './forms'

describe('Skeleton', () => {
  afterEach(cleanup)

  it('anuncia que está cargando y pinta un renglón por fila', () => {
    render(<Skeleton rows={3} />)
    const status = screen.getByRole('status', { name: 'Cargando…' })
    expect(status.querySelectorAll('span')).toHaveLength(3)
  })
})
