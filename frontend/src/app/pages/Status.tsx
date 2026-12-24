import { useTranslation } from 'react-i18next'

import { Standalone } from './Standalone'

export function Status({ kind, onRetry }: { kind: 'cargando' | 'error'; onRetry?: () => void }) {
  const { t } = useTranslation()
  if (kind === 'cargando') {
    return (
      <Standalone>
        <p role="status">{t('app.cargando')}</p>
      </Standalone>
    )
  }
  return (
    <Standalone>
      <p role="alert">{t('app.error')}</p>
      <button type="button" className="boton" onClick={onRetry}>
        {t('app.reintentar')}
      </button>
    </Standalone>
  )
}
