import { useSyncExternalStore } from 'react'

/**
 * Preferencias de este navegador (como el idioma y el riel): no viajan con la cuenta.
 * `fecha` es el orden al escribir (y de «solo números»); `vista` y `diaSemana`, cómo se muestran las fechas.
 */
export interface Prefs {
  fecha: 'auto' | 'dmy' | 'mdy' | 'ymd'
  hora: 'auto' | '24' | '12'
  vista: 'larga' | 'corta' | 'numeros'
  diaSemana: 'no' | 'largo' | 'corto'
  semana: 'lunes' | 'domingo'
}

const KEY = 'monali.preferencias'
const DEFAULT: Prefs = { fecha: 'auto', hora: 'auto', vista: 'corta', diaSemana: 'no', semana: 'lunes' }
const listeners = new Set<() => void>()

function load(): Prefs {
  try {
    return { ...DEFAULT, ...(JSON.parse(localStorage.getItem(KEY) ?? '{}') as Partial<Prefs>) }
  } catch {
    return DEFAULT // navegación privada, almacenamiento bloqueado o valor dañado
  }
}

let current = load()

export const getPrefs = (): Prefs => current

export function setPrefs(change: Partial<Prefs>): void {
  current = { ...current, ...change }
  try {
    localStorage.setItem(KEY, JSON.stringify(current))
  } catch {
    // sin almacenamiento la preferencia dura esta visita
  }
  listeners.forEach((fn) => fn())
}

const subscribe = (fn: () => void) => {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

export const usePrefs = () => useSyncExternalStore(subscribe, getPrefs)
