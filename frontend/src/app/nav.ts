/** Secciones del riel y quién las ve: el mismo criterio que la matriz del backend. */

export type Role = 'admin' | 'terapeuta' | 'recepcionista' | 'supervisor' | 'auditor'

export interface NavItem {
  to: string
  label: string // clave de i18n
  roles: readonly Role[]
  multi?: true // solo con varios usuarios (se oculta en modo de un solo profesionista)
  icon: 'dia' | 'pacientes' | 'agenda' | 'compartidos' | 'plantillas' | 'bitacora' | 'estadisticas' // el riel compacto muestra solo esto
}

const CARE: readonly Role[] = ['admin', 'terapeuta', 'recepcionista']

export const NAV: readonly NavItem[] = [
  // Inicio: los mismos roles que panel.usar; cada quien ve solo los subpaneles de su permiso.
  { to: '/', label: 'nav.inicio', roles: ['admin', 'terapeuta', 'recepcionista', 'auditor'], icon: 'dia' },
  { to: '/agenda', label: 'nav.agenda', roles: CARE, icon: 'agenda' },
  { to: '/pacientes', label: 'nav.pacientes', roles: CARE, icon: 'pacientes' },
  // Casos compartidos (12g): el supervisor empieza aquí. El terapeuta los ve en la campana y la ficha.
  { to: '/compartidos', label: 'nav.compartidos', roles: ['admin', 'supervisor'], icon: 'compartidos', multi: true },
  // Plantillas y bitácora son el trabajo diario de supervisor y auditor; los demás las ven en la configuración.
  { to: '/plantillas', label: 'nav.plantillas', roles: ['supervisor'], icon: 'plantillas' },
  { to: '/bitacora', label: 'nav.bitacora', roles: ['auditor'], icon: 'bitacora' },
  // Estadísticas incluye los gastos: los mismos roles que finanzas.ver.
  { to: '/estadisticas', label: 'nav.estadisticas', roles: ['admin', 'terapeuta', 'auditor'], icon: 'estadisticas' },
]

export const navFor = (role: Role, solo = false) => NAV.filter((item) => item.roles.includes(role) && !(solo && item.multi))

/** Donde empieza cada quien: su primera sección del riel. */
export const homeFor = (role: Role) => navFor(role)[0]?.to ?? '/'

/** plantillas.editar en la matriz del backend. */
export const canEditTemplates = (rol: Role | null | undefined) => rol === 'admin' || rol === 'terapeuta'

/** pacientes.ver en la matriz del backend. */
export const canSeePatients = (rol: Role | null | undefined) => rol === 'admin' || rol === 'terapeuta' || rol === 'recepcionista'
