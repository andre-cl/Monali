export interface Patient {
  id: number
  nombres: string
  apellidos: string
  fecha_nacimiento?: string | null
  sexo?: string
  telefono?: string
  email?: string
  domicilio?: string
  liga?: string // enlace fijo de sus sesiones en línea
  avisos_off?: string[] // canales que el paciente apagó
  telegram?: string // chat_id; lo pone el servidor cuando el paciente abre su invitación
  pais?: Record<string, string>
  alta: string
  ultima_atencion: string | null
  archivado: string | null
  ejemplo?: boolean // sintético, del recorrido guiado
}

export const fullName = (p: Pick<Patient, 'nombres' | 'apellidos'>) => `${p.nombres} ${p.apellidos}`.trim()
