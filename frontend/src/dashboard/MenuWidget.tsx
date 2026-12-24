import { Button, Menu, MenuItem, MenuTrigger, Popover } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import type { Alcance, Caja, Periodo } from './acomodo'
import { PERIODOS, porSemana } from './panel'

const clave = (periodo: Periodo, atras: number) => `${periodo}-${atras}`
const ALCANCES: Alcance[] = ['hoy', 'proxima']

/** El ⋮ de un widget que filtra: elige su periodo; el de «Para la siguiente sesión», de
 * qué cita sale. Quién lo guarda lo decide `onCambio`. */
export function MenuWidget({ caja, onCambio }: { caja: Caja; onCambio: (c: Caja) => void }) {
  const { t } = useTranslation()
  // «Este mes», «Semana pasada», «Hace 2 meses»…
  const nombre = (periodo: Periodo, atras: number) => t(`panel.periodo.${periodo}${Math.min(atras, 2)}`, { n: atras })
  const porAlcance = caja.id === 'siguiente_sesion'
  const actual = porAlcance ? (caja.alcance ?? 'hoy') : clave(caja.periodo ?? 'mes', caja.atras ?? 0)
  const opciones = porAlcance
    ? ALCANCES.map((alcance) => ({ key: alcance, texto: t(`panel.alcance.${alcance}`), cambio: { alcance }, corte: false }))
    : PERIODOS.filter((p) => p.periodo === 'mes' || porSemana(caja.id)).map((p) => ({
        key: clave(p.periodo, p.atras),
        texto: nombre(p.periodo, p.atras),
        cambio: p,
        corte: p.periodo === 'semana' && p.atras === 0,
      }))
  return (
    <MenuTrigger>
      <Button className="widget-menu-boton" aria-label={t('panel.opciones', { nombre: t(`panel.widgets.${caja.id}`) })}>
        <span aria-hidden="true">⋮</span>
      </Button>
      <Popover className="nuevo-menu widget-menu" placement="bottom end">
        <Menu
          aria-label={t(porAlcance ? 'panel.alcanceDe' : 'panel.periodoDe', { nombre: t(`panel.widgets.${caja.id}`) })}
          selectionMode="single"
          selectedKeys={[actual]}
          onAction={(key) => {
            const o = opciones.find((x) => x.key === key)
            if (o && key !== actual) onCambio({ ...caja, ...o.cambio })
          }}
        >
          {opciones.map((o) => (
            <MenuItem key={o.key} id={o.key} className={o.corte ? 'widget-menu-corte' : undefined}>
              {o.texto}
            </MenuItem>
          ))}
        </Menu>
      </Popover>
    </MenuTrigger>
  )
}
