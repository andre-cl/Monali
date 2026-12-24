import { useQuery } from '@tanstack/react-query'

import { api } from '../api/client'

export type IaEstado = {
  disponible: boolean
  modo: 'standard' | 'e2e'
  // En E2E, si el navegador puede llamar directo al proveedor local (13d).
  directo: { base_url: string; modelo: string } | null
}

/** ¿Se muestra la pestaña de IA y por qué ruta sale el texto? */
export function useIaEstado(): IaEstado | null {
  const estado = useQuery({ queryKey: ['ia', 'estado'], queryFn: () => api<IaEstado>('/api/ia/estado'), retry: false })
  return estado.data?.disponible ? estado.data : null
}
