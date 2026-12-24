import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Button } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { api } from '../api/client'
import { Notice } from '../ui/forms'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

interface OpenSession {
  id: string
  inicio: string
  navegador: string
  actual: boolean
}

/** Sesiones abiertas (ASVS B-03). `suggest`: se acaba de cambiar un factor, conviene cerrar las demás. */
export function Sessions({ suggest }: { suggest: boolean }) {
  const { t, i18n } = useTranslation()
  const client = useQueryClient()
  const sessions = useQuery({ queryKey: ['sesiones'], queryFn: () => api<OpenSession[]>('/api/auth/sesiones') })
  const when = new Intl.DateTimeFormat(i18n.language, { dateStyle: 'medium', timeStyle: 'short' })
  const others = sessions.data?.filter((s) => !s.actual) ?? []

  const close = async (id?: string) => {
    try {
      const { cerradas } = await api<{ cerradas: number }>('/api/auth/sesiones/cerrar', { method: 'POST', body: { id } })
      avisar(t('cuenta.sesiones.cerradas', { count: cerradas }))
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
    void client.invalidateQueries({ queryKey: ['sesiones'] })
  }

  return (
    <>
      <h2>{t('cuenta.sesiones.titulo')}</h2>
      {suggest && others.length > 0 && <Notice>{t('cuenta.sesiones.sugerencia')}</Notice>}
      <ul className="factores">
        {sessions.data?.map((s) => (
          <li key={s.id}>
            <span>
              <strong>{s.actual ? t('cuenta.sesiones.esta') : s.navegador || t('cuenta.sesiones.desconocido')}</strong>
              {s.inicio ? ` · ${t('cuenta.sesiones.desde', { fecha: when.format(new Date(s.inicio)) })}` : ''}
            </span>
            {!s.actual && (
              <Button className="boton-secundario" onPress={() => void close(s.id)}>
                {t('cuenta.sesiones.cerrar')}
              </Button>
            )}
          </li>
        ))}
      </ul>
      {others.length > 0 && (
        <Button className="boton-secundario" onPress={() => void close()}>
          {t('cuenta.sesiones.cerrarDemas')}
        </Button>
      )}
    </>
  )
}
