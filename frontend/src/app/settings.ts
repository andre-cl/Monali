/** Secciones de la ventana de configuración y quién las ve: el mismo criterio que la matriz del backend. */
import type { Role } from './nav'

export type SectionId = 'preferencias' | 'cuenta' | 'inicio' | 'horario' | 'tipos' | 'reservas' | 'plantillas' | 'pruebas' | 'organizacion' | 'respaldos' | 'exportar' | 'importar' | 'avisos' | 'ia' | 'bitacora' | 'acerca'

export interface Section {
  id: SectionId
  label: string // clave de i18n
  roles: readonly Role[]
  grupo?: string // clave de i18n; las secciones de un grupo van seguidas
}

const [TU, CONSULTA, ORG, DATOS] = ['tu', 'consulta', 'organizacion', 'datos'].map((g) => `ajustes.grupos.${g}`)

const ALL: readonly Role[] = ['admin', 'terapeuta', 'recepcionista', 'supervisor', 'auditor']

export const SECTIONS: readonly Section[] = [
  { id: 'preferencias', label: 'ajustes.preferencias', roles: ALL, grupo: TU },
  { id: 'cuenta', label: 'nav.cuenta', roles: ALL, grupo: TU },
  // Editar Inicio: los mismos roles que panel.usar.
  { id: 'inicio', label: 'ajustes.inicio', roles: ['admin', 'terapeuta', 'recepcionista', 'auditor'], grupo: TU },
  { id: 'horario', label: 'agenda.horario', roles: ['admin', 'terapeuta'], grupo: CONSULTA },
  { id: 'tipos', label: 'agenda.tipos', roles: ['admin'], grupo: CONSULTA },
  { id: 'reservas', label: 'ajustes.reservas', roles: ['admin'], grupo: CONSULTA },
  { id: 'plantillas', label: 'nav.plantillas', roles: ['admin', 'terapeuta', 'supervisor'], grupo: CONSULTA },
  { id: 'pruebas', label: 'pruebas.titulo', roles: ['admin', 'terapeuta', 'supervisor'], grupo: CONSULTA },
  { id: 'organizacion', label: 'nav.organizacion', roles: ALL, grupo: ORG },
  { id: 'avisos', label: 'avisos.titulo', roles: ['admin'], grupo: ORG },
  { id: 'ia', label: 'ia.titulo', roles: ['admin'], grupo: ORG },
  { id: 'bitacora', label: 'nav.bitacora', roles: ['admin', 'auditor'], grupo: ORG },
  { id: 'respaldos', label: 'respaldos.titulo', roles: ['admin'], grupo: DATOS },
  { id: 'exportar', label: 'exportar.titulo', roles: ['admin', 'terapeuta'], grupo: DATOS },
  { id: 'importar', label: 'importar.titulo', roles: ['admin'], grupo: DATOS },
  { id: 'acerca', label: 'nav.acerca', roles: ALL },
]

export const sectionsFor = (role: Role) => SECTIONS.filter((s) => s.roles.includes(role))

/** La sección pedida en `?ajustes=`, si el rol la ve; si no, Preferencias. */
export const sectionFor = (role: Role, wanted: string | null): SectionId =>
  sectionsFor(role).find((s) => s.id === wanted)?.id ?? 'preferencias'
