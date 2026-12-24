import { renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { useIdle } from './idle'

afterEach(() => vi.useRealTimers())

describe('bloqueo por inactividad', () => {
  it('avisa tras N minutos sin actividad y cualquier tecla o toque reinicia la cuenta', () => {
    vi.useFakeTimers()
    const onIdle = vi.fn()
    renderHook(() => useIdle(10, onIdle))
    vi.advanceTimersByTime(9 * 60_000)
    window.dispatchEvent(new KeyboardEvent('keydown'))
    vi.advanceTimersByTime(9 * 60_000)
    expect(onIdle).not.toHaveBeenCalled()
    vi.advanceTimersByTime(60_000)
    expect(onIdle).toHaveBeenCalledOnce()
  })

  it('apagado con 0 minutos o sin llaves que proteger', () => {
    vi.useFakeTimers()
    const onIdle = vi.fn()
    renderHook(() => useIdle(0, onIdle))
    vi.advanceTimersByTime(60 * 60_000)
    expect(onIdle).not.toHaveBeenCalled()
  })
})
