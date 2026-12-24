import { type QueryClient, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'

import { ApiError, api } from '../api/client'
import { useMe } from '../app/session'
import type { Patient } from '../patients/types'
import type { NoteOut, TemplateDefinition } from '../records/client'
import type { RecordDetail } from '../records/useRecord'
import { abrirNotas, abrirSecciones } from './abrir'
import { construir, nombreArchivo, type NotaAbierta, type Tipo } from './datos'
import { descargar, generarPdf } from './generar'
import { avisarError, mensajeError } from '../ui/avisos'

/** Las notas firmadas (o solo `nota`) descifradas con su plantilla. También la usa la IA (fase 13c). */
export async function abrirFirmadas(client: QueryClient, uid: string, keys: Map<string, Uint8Array>, nota?: string): Promise<NotaAbierta[]> {
  const notas = await client.fetchQuery({ queryKey: ['notas', uid], queryFn: () => api<NoteOut[]>(`/api/expedientes/${uid}/notas`) })
  const firmadas = notas.filter((n) => n.firmada && (!nota || n.uid === nota))
  const definiciones = new Map<string, TemplateDefinition>()
  for (const n of firmadas) {
    // Misma clave que el editor de notas: la versión con que se escribió ya suele estar en caché.
    const version = await client.fetchQuery({
      queryKey: ['plantilla', n.plantilla, n.version_plantilla],
      queryFn: () => api<{ definicion: TemplateDefinition }>(`/api/plantillas/${n.plantilla}/versiones/${n.version_plantilla}`),
    })
    definiciones.set(n.uid, version.definicion)
  }
  return abrirNotas(uid, firmadas, keys, (n) => definiciones.get(n.uid))
}

/** Junta lo descifrado del expediente, deja la exportación en la bitácora y descarga el PDF. */
export function usePdf(detail: RecordDetail | undefined, keys: Map<string, Uint8Array>) {
  const client = useQueryClient()
  const me = useMe().data
  const { t } = useTranslation()
  const [busy, setBusy] = useState(false)

  const run = async (tipo: Tipo, nota?: string) => {
    if (!detail || !me) return
    const uid = detail.uid
    setBusy(true)
    try {
      const [pacientes, abiertas] = await Promise.all([
        Promise.all(
          detail.pacientes.map((id) =>
            client.fetchQuery({ queryKey: ['paciente', String(id)], queryFn: () => api<Patient>(`/api/pacientes/${id}`) }),
          ),
        ),
        abrirFirmadas(client, uid, keys, nota),
      ])
      const secciones = abrirSecciones(uid, detail.secciones, keys)
      // Primero la bitácora (regla 5): si el servidor no la registra, no hay PDF.
      await api(`/api/expedientes/${uid}/pdf`, { method: 'POST', body: { tipo, nota } })
      const ahora = new Date().toISOString()
      const datos = construir({
        tipo,
        organizacion: me.organizacion?.nombre ?? '',
        yo: { nombre: me.nombre, cedula: me.cedula },
        pacientes,
        secciones,
        notas: abiertas,
        ahora,
      })
      descargar(await generarPdf(datos, me.organizacion?.logo), nombreArchivo(tipo, ahora))
    } catch (e) {
      avisarError(e instanceof ApiError && e.status === 0 ? mensajeError(e, t) : t('pdf.error'))
    } finally {
      setBusy(false)
    }
  }
  return { run, busy }
}
