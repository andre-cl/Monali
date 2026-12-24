import { useQueries, useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'

import { api } from '../api/client'
import { keyId } from '../crypto/envelope'
import { keyring } from '../crypto/keyring'
import { b64d } from '../crypto/keys'
import { TrustError, type SignedGrant } from '../crypto/trust'
import { useMe, useUnlocked } from '../app/session'
import { fullName, type Patient } from '../patients/types'
import { openRecordKeys, type AttachmentOut } from './client'

export interface SectionEntry {
  version: number
  sobre: string
  autor: number
  fecha: string
}
export interface RecordDetail {
  uid: string
  responsable: number
  pacientes: number[]
  version_llave: number
  rotacion_pendiente: boolean
  creado: string
  acceso: number[] | null
  llaves: (SignedGrant & { version: number })[]
  secciones: Record<string, SectionEntry>
  adjuntos: AttachmentOut[]
}

/** El expediente con sus llaves ya verificadas y abiertas en este navegador. */
export function useRecord(uid: string) {
  const unlocked = useUnlocked()
  const detail = useQuery({ queryKey: ['expediente', uid], queryFn: () => api<RecordDetail>(`/api/expedientes/${uid}`), retry: false })
  const opened = useMemo(() => {
    const me = keyring.current()
    if (!detail.data || !me || !unlocked) return { keys: new Map<string, Uint8Array>(), issue: null as string | null }
    try {
      return { keys: openRecordKeys(detail.data.llaves, me, me.trust), issue: null }
    } catch (error) {
      if (error instanceof TrustError) return { keys: new Map<string, Uint8Array>(), issue: error.code }
      throw error
    }
  }, [detail.data, unlocked])
  const latest = detail.data?.llaves.find((k) => k.version === detail.data!.version_llave)
  return {
    detail,
    keys: opened.keys,
    issue: opened.issue,
    latest: latest && opened.keys.get(latest.key_id) ? { keyId: latest.key_id, key: opened.keys.get(latest.key_id)! } : null,
  }
}

/** La llave con la que se cifró un sobre, por el key_id de su cabecera: lo viejo se sigue leyendo. */
export function keyOf(keys: Map<string, Uint8Array>, sobre: string): Uint8Array | undefined {
  return keys.get(keyId(b64d(sobre)))
}

/** Nombres de los pacientes de un expediente; el supervisor no ve la capa A y recibe []. */
export function usePatientNames(ids: number[]): string[] {
  return usePatientLinks(ids).map((p) => p.nombre)
}

/** Como usePatientNames, con el id de cada uno para enlazar a su ficha. */
export function usePatientLinks(ids: number[]): { id: number; nombre: string }[] {
  const role = useMe().data?.rol
  const patients = useQueries({
    queries: ids.map((id) => ({
      queryKey: ['paciente', String(id)],
      queryFn: () => api<Patient>(`/api/pacientes/${id}`),
      enabled: role === 'admin' || role === 'terapeuta',
    })),
  })
  return patients.flatMap((p) => (p.data ? [{ id: p.data.id, nombre: fullName(p.data) }] : []))
}
