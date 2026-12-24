import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

import './Pages.css'

export function NotFound() {
  const { t } = useTranslation()
  return (
    <section className="pagina" aria-labelledby="titulo">
      <h1 id="titulo">{t('paginas.noEncontrada.titulo')}</h1>
      <p>{t('paginas.noEncontrada.texto')}</p>
      <Link to="/" className="boton">
        {t('paginas.noEncontrada.volver')}
      </Link>
    </section>
  )
}
