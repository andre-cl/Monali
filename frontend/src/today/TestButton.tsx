import { Button, Menu, MenuItem, MenuTrigger, Popover } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router'

import { testAction, type Appointment } from './moments'

/** El botón de una cita de prueba en Mi día (fase 8d). En línea ofrece las dos vías. */
export function TestButton({ appointment }: { appointment: Appointment }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const action = testAction(appointment)
  if (!action) return null
  if (action.kind !== 'linea')
    return (
      <Link className="boton-secundario" to={action.to}>
        {t(action.kind === 'papel' ? 'miDia.subirPrueba' : 'miDia.verResultado')}
      </Link>
    )
  return (
    <MenuTrigger>
      <Button className="boton-secundario">{t('miDia.aplicarPrueba')}</Button>
      <Popover className="nuevo-menu" placement="bottom end">
        <Menu aria-label={t('miDia.aplicarPrueba')} onAction={(key) => navigate(`${action.to}&accion=${String(key)}`)}>
          <MenuItem id="link">{t('miDia.enviarLink')}</MenuItem>
          <MenuItem id="aplicar">{t('miDia.aplicarAhora')}</MenuItem>
        </Menu>
      </Popover>
    </MenuTrigger>
  )
}
