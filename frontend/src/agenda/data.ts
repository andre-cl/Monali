import { useQuery, type QueryClient } from '@tanstack/react-query'

import { api } from '../api/client'

export type Status = 'solicitada' | 'confirmada' | 'cancelada' | 'no_asistio' | 'completada'
/** A qué estado se puede pasar desde cada uno (el panel y el ⋯ de Mi día usan la misma regla). */
export const NEXT: Partial<Record<Status, Status[]>> = {
  solicitada: ['confirmada'],
  confirmada: ['completada', 'no_asistio'],
}
export const STATUSES: readonly Status[] = ['solicitada', 'confirmada', 'completada', 'no_asistio', 'cancelada']

export interface Appointment {
  uid: string
  terapeuta: number
  paciente: number
  paciente_nombre: string
  tipo: number
  sala: number | null // sin sala = en línea
  liga: string // enlace fijo del paciente, solo en citas en línea
  inicio: string // UTC
  fin: string
  estado: Status
  serie: string | null
  confirmo_asistencia: string | null // el paciente confirmó con su folio (fase 10b)
}

/** Clave de traducción de cada modalidad de tipo de cita. */
export const MODALITY = { presencial: 'agenda.presencial', en_linea: 'agenda.enLinea', ambas: 'agenda.ambas' } as const

export interface AppointmentType {
  id: number
  nombre: string
  duracion: number
  precio: string
  moneda: string
  color: string
  modalidad: 'presencial' | 'en_linea' | 'ambas'
  activo: boolean
  /** La prueba que se aplica en esta cita (fase 8d), o null si es una cita normal. */
  prueba: number | null
  /** Se ofrece en la página pública de reserva (fase 10a). */
  reservable: boolean
}

/** Una cita pedida desde la página pública: aún sin paciente (fase 10a). */
export interface BookingRequest {
  uid: string
  folio: string // con él el paciente ve, confirma, cancela o mueve su cita (fase 10b)
  terapeuta: number
  tipo: number
  inicio: string // UTC
  fin: string
  creada: string
  contacto: { nombres: string; apellidos: string; email: string; telefono: string }
}

/** El paciente canceló o reprogramó con su folio; sale en la campana de Mi día hasta que alguien lo ve. */
export interface BookingNotice {
  uid: string
  tipo: 'cancelo' | 'reprogramo'
  nombre: string
  antes: string // UTC
  despues: string | null // solo al reprogramar
  cita: string | null // null: era una solicitud que aún no se aprobaba
  creado: string
}

export interface Location {
  id: number
  nombre: string
  salas: { id: number; nombre: string }[]
}

export interface Org {
  nombre: string
  zona_horaria: string
  propiedad: string
  /** Dirección de la página pública de reserva (/r/<reservas>); vacía = apagada. */
  reservas: string
  /** MONALI_URL_PUBLICA; vacía = el host con el que se entró. */
  url_publica: string
  /** Fase 10b: horas mínimas para cancelar en línea, dominios del widget y reto ALTCHA. */
  cancelacion_horas: number
  dominios: string[]
  altcha: boolean
  /** Hasta cuántos meses adelante se reserva en línea. */
  reservas_meses: number
}

/** El link que se comparte con los pacientes. */
export const bookingUrl = (org: Org) => `${org.url_publica || window.location.origin}/r/${org.reservas}`

/** El navegador puede estar en otra zona que la clínica: la agenda siempre se lee en la de la clínica. */
export const useOrg = () => useQuery({ queryKey: ['org'], queryFn: () => api<Org>('/api/org'), staleTime: 5 * 60_000 })
export const useTypes = () => useQuery({ queryKey: ['tipos'], queryFn: () => api<AppointmentType[]>('/api/agenda/tipos') })
export const useLocations = () => useQuery({ queryKey: ['consultorios'], queryFn: () => api<Location[]>('/api/org/consultorios') })
/** Llegan de la página pública sin que nadie aquí haga nada: se vuelven a pedir cada minuto. */
export const useRequests = () =>
  useQuery({ queryKey: ['solicitudes'], queryFn: () => api<BookingRequest[]>('/api/agenda/solicitudes'), staleTime: 0, refetchInterval: 60_000 })
export const useNotices = () =>
  useQuery({ queryKey: ['agenda-avisos'], queryFn: () => api<BookingNotice[]>('/api/agenda/avisos'), staleTime: 0, refetchInterval: 60_000 })
/** Expedientes que me compartieron y no he visto. */
export interface ShareNotice {
  uid: string
  expediente: string
  paciente: number | null
  pacientes: string[]
  de: string
  creado: string
}
export const useShareNotices = () =>
  useQuery({ queryKey: ['expedientes-avisos'], queryFn: () => api<ShareNotice[]>('/api/expedientes/avisos'), staleTime: 0, refetchInterval: 60_000 })
export const useTherapists = () =>
  useQuery({ queryKey: ['terapeutas'], queryFn: () => api<{ id: number; nombre: string }[]>('/api/agenda/terapeutas') })

/** "Centro · Sala 1"; solo "Sala 1" si hay un único consultorio. */
export const roomNames = (locations: Location[] | undefined) =>
  new Map(
    (locations ?? []).flatMap((l) => l.salas.map((s) => [s.id, locations!.length > 1 ? `${l.nombre} · ${s.nombre}` : s.nombre] as const)),
  )

/** Cambia una cita (o su serie) y refresca todo lo que la muestra: agenda, salas y Mi día. */
export async function saveAppointment(client: QueryClient, path: string, body: unknown) {
  await api(path, { method: 'PATCH', body })
  await Promise.all(['citas', 'ocupacion', 'mi-dia'].map((key) => client.invalidateQueries({ queryKey: [key] })))
}
