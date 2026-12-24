import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useSyncExternalStore } from 'react'

import { ApiError, api } from '../api/client'
import { keyring, type KeysResponse } from '../crypto/keyring'
import { signBundle } from '../crypto/signing'
import type { Role } from './nav'

export interface Factor {
  id: string
  tipo: 'totpdevice' | 'webauthndevice' | 'backupcodedevice'
  nombre: string
}

export interface Me {
  email: string
  nombre: string
  /** Ya formada para documentos, según `cedula_documentos`. */
  cedula: string
  cedulas: { grado: 'licenciatura' | 'especialidad' | 'maestria' | 'doctorado'; numero: string }[]
  cedula_documentos: 'todas' | 'licenciatura' | 'mayor'
  requiere_2fa: boolean
  segundo_factor_activo: boolean
  puede_inscribir_2fa: boolean
  organizacion: { id: number; nombre: string; modo: string; color: string; logo: boolean } | null
  rol: Role | null
  bloqueo_minutos: number
  factores: Factor[]
}

/** La sesión actual; `null` si no hay (401/403). Otros errores se propagan. */
export function useMe() {
  return useQuery({
    queryKey: ['me'],
    queryFn: async () => {
      try {
        return await api<Me>('/api/auth/me')
      } catch (error) {
        if (error instanceof ApiError && (error.status === 401 || error.status === 403)) return null
        throw error
      }
    },
    retry: false,
  })
}

/** Modo de un solo profesionista: lo de compartir con colegas no tiene a quién. */
export const useSolo = () => useMe().data?.organizacion?.modo === 'mono'

export const fetchKeys = () => api<KeysResponse>('/api/crypto/llaves')

export function useUnlocked(): boolean {
  return useSyncExternalStore(keyring.subscribe, keyring.isUnlocked)
}

export function useSignOut() {
  const client = useQueryClient()
  return async (to = '/entrar') => {
    await api('/api/auth/logout', { method: 'POST' }).catch(() => undefined)
    keyring.lock()
    client.clear()
    window.location.assign(to)
  }
}

/** Cuentas anteriores a 6c (o a la firma de la pública X25519): con las llaves ya abiertas,
 * sube la pública de firma y la firma de su pública (una vez). */
export async function ensureSignKey(keys: KeysResponse): Promise<void> {
  const current = keyring.current()
  if ((keys.firma_publica && keys.publica_firma) || !current) return
  await api('/api/crypto/firma', { method: 'POST', body: signBundle(current.privateKey) })
}
