import { useSyncExternalStore } from 'react'

/** Celular = consulta rápida (fase 6): se ve todo, no se edita nada. */
const query = '(max-width: 40rem)'

function subscribe(callback: () => void) {
  const list = window.matchMedia?.(query)
  list?.addEventListener('change', callback)
  return () => list?.removeEventListener('change', callback)
}

export const useReadOnly = () => useSyncExternalStore(subscribe, () => Boolean(window.matchMedia?.(query).matches))
