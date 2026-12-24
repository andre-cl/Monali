import { Button } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

interface Props {
  /** Se omite al agregar una cédula de posgrado: ahí el nombre ya está fijo. */
  nombre?: string
  /** Se omite si el rol no lleva cédula (recepción, auditoría). */
  cedula?: string
  grado?: string
  busy?: boolean
  onConfirm: () => void
  onEdit: () => void
}

/** Último vistazo antes de fijar nombre o cédula: salen en documentos firmados y ya no se cambian. */
export function ConfirmIdentity({ nombre, cedula, grado, busy, onConfirm, onEdit }: Props) {
  const { t } = useTranslation()
  return (
    <section className="form" aria-labelledby="titulo-identidad">
      <h2 id="titulo-identidad">{t('identidad.titulo')}</h2>
      <p className="aviso" role="status">
        {t('identidad.aviso')}
      </p>
      <dl className="ficha">
        {nombre !== undefined && (
          <>
            <dt>{t('identidad.nombre')}</dt>
            <dd>{nombre}</dd>
          </>
        )}
        {grado && (
          <>
            <dt>{t('identidad.grado')}</dt>
            <dd>{t(`cuenta.perfil.grados.${grado}`)}</dd>
          </>
        )}
        {cedula !== undefined && (
          <>
            <dt>{t('identidad.cedula')}</dt>
            <dd>{cedula || t('identidad.sinCedula')}</dd>
          </>
        )}
      </dl>
      <div className="acciones">
        <Button className="boton-secundario" onPress={onEdit} isDisabled={busy}>
          {t('identidad.modificar')}
        </Button>
        <Button className="boton" onPress={onConfirm} isDisabled={busy} autoFocus>
          {t('identidad.correctos')}
        </Button>
      </div>
    </section>
  )
}
