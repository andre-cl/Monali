/**
 * Mensajes flotantes abajo al centro: verde cuando una acción salió bien, rojo cuando no.
 * Se llaman desde cualquier lado (`avisar`, `avisarError`); `<Avisos />` (RegionAvisos.tsx) se monta una vez en App.
 */
import type { TFunction } from 'i18next'
import { UNSTABLE_ToastQueue as ToastQueue } from 'react-aria-components'

import { ApiError } from '../api/client'

export interface Aviso {
  tipo: 'exito' | 'error'
  texto: string
}

export const cola = new ToastQueue<Aviso>({ maxVisibleToasts: 3 })

// Un texto vacío no se muestra: hay acciones que a veces no tienen nada que contar.
export const avisar = (texto: string) => void (texto && cola.add({ tipo: 'exito', texto }, { timeout: 5000 }))
export const avisarError = (texto: string) => void (texto && cola.add({ tipo: 'error', texto }, { timeout: 10000 }))
export const limpiarAvisos = () => cola.clear()

/** El texto que se le muestra a la persona para un error de una acción. */
export function mensajeError(e: unknown, t: TFunction): string {
  if (e instanceof ApiError && e.status === 0) return t('mensajes.sinConexion')
  if (e instanceof ApiError && e.detail) return e.detail
  return t('app.error')
}
