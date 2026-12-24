import { useTranslation } from 'react-i18next'

import { Standalone } from './Standalone'

/** Qué es Monali: en la página pública /acerca y en la configuración. */
export function AboutText() {
  const { t } = useTranslation()
  return (
    <>
      <h1>{t('acerca.titulo')}</h1>
      <p>{t('acerca.que')}</p>
      <p>{t('acerca.privacidad')}</p>
      <p>{t('acerca.licencia')}</p>
      <p>
        <strong>{t('app.leyenda')}</strong> · {t('acerca.version', { version: __APP_VERSION__ })}
      </p>
    </>
  )
}

export function About() {
  return (
    <Standalone>
      <AboutText />
    </Standalone>
  )
}
