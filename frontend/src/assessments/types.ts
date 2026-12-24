import { api } from '../api/client'
import type { AssessmentDefinition } from './score'

type Text = string | Record<string, string>

export interface TestOut {
  id: number
  clave: string
  nombre: Text
  version: number
  activa: boolean
  incluida: boolean
}

export interface ResultOut {
  uid: string
  prueba: number
  clave: string
  version_prueba: number
  sobre: string
  con_alerta: boolean
  origen: 'sesion' | 'remota' | 'papel'
  autor: number
  fecha: string
  /** El escaneo de una prueba en papel (uid del adjunto) y la cita en que se aplicó (fase 8d). */
  adjunto?: string | null
  cita?: string | null
}

/** Una versión de prueba nunca cambia: se pide una vez por sesión. */
export const versionQuery = (id: number, version: number) => ({
  queryKey: ['prueba', id, version],
  queryFn: () => api<{ definicion: AssessmentDefinition }>(`/api/pruebas/${id}/versiones/${version}`).then((v) => v.definicion),
  staleTime: Infinity,
})

export const testsQuery = { queryKey: ['pruebas'], queryFn: () => api<TestOut[]>('/api/pruebas') }
