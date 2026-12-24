import { useEffect } from 'react'
import {
  Button,
  Text,
  UNSTABLE_Toast as Toast,
  UNSTABLE_ToastContent as ToastContent,
  UNSTABLE_ToastRegion as ToastRegion,
} from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { ApiError } from '../api/client'
import { avisarError, cola, mensajeError } from './avisos'

/** La región de los mensajes flotantes, abajo al centro. Va una sola vez, en App. */
export function Avisos() {
  const { t } = useTranslation()

  useEffect(() => {
    // Un formulario con campos obligatorios vacíos dispara `invalid` en cada uno: se avisa solo el primero.
    let avisado = false
    const invalido = (e: Event) => {
      if (avisado) return
      avisado = true
      queueMicrotask(() => (avisado = false))
      const campo = (e.target as HTMLInputElement).labels?.[0]?.textContent?.trim()
      avisarError(campo ? t('mensajes.faltaCampo', { campo }) : t('mensajes.faltanCampos'))
    }
    // Red de seguridad: una escritura sin try/catch que falla no debe quedar en silencio.
    const sinAtrapar = (e: PromiseRejectionEvent) => {
      if (e.reason instanceof ApiError) avisarError(mensajeError(e.reason, t))
    }
    document.addEventListener('invalid', invalido, true)
    window.addEventListener('unhandledrejection', sinAtrapar)
    return () => {
      document.removeEventListener('invalid', invalido, true)
      window.removeEventListener('unhandledrejection', sinAtrapar)
    }
  }, [t])

  return (
    <ToastRegion queue={cola} className="toasts">
      {({ toast }) => (
        <Toast toast={toast} className={`toast toast-${toast.content.tipo}`}>
          <ToastContent className="toast-contenido">
            <Text slot="title">{toast.content.texto}</Text>
          </ToastContent>
          <Button slot="close" className="toast-cerrar" aria-label={t('app.cerrar')}>
            ×
          </Button>
        </Toast>
      )}
    </ToastRegion>
  )
}
