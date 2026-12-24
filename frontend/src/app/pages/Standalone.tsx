import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

import { embedded } from '../../agenda/embed'
import { Logo } from '../Logo'
import './Pages.css'

/** El patio blanco al centro del muro morado: entrar, acerca, errores. */
export function Standalone({ children }: { children: ReactNode }) {
  const { t } = useTranslation()
  return (
    <div className={embedded() ? 'suelta incrustada' : 'suelta'}>
      <main className="suelta-patio">
        <div className="suelta-marca">
          <Logo decorative />
          {t('app.nombre')}
        </div>
        {children}
      </main>
      <div className="suelta-ocre" aria-hidden="true" />
    </div>
  )
}
