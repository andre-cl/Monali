import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

import { canSeePatients } from '../app/nav'
import { useMe } from '../app/session'
import { api } from '../api/client'
import { BookingBell } from '../today/BookingBell'
import { NewMenu } from '../today/NewMenu'
import { avisarError, mensajeError } from '../ui/avisos'
import { formatDate } from '../ui/format'
import { Empty, LoadError, Skeleton } from '../ui/forms'
import '../ui/ui.css'
import '../today/MyDay.css'
import './Inicio.css'
import { enOrden, type Caja } from './acomodo'
import { conocido, posicion, usePanel, type PanelOut } from './panel'
import { Subpanel } from './Subpanel'

/** Inicio: lo que antes eran «Mi día» y el panel, en el acomodo que cada quien eligió. */
export function Inicio() {
  const { t } = useTranslation()
  const me = useMe()
  const panel = usePanel()
  const client = useQueryClient()

  if (panel.isPending) return <Skeleton />
  if (panel.isError) return <LoadError error={panel.error} onRetry={() => void panel.refetch()} />
  const rol = me.data?.rol
  const cajas = enOrden(panel.data.widgets.filter((c) => conocido(c.id)))

  // El ⋮ guarda en el acomodo: el periodo es parte de la caja, como su lugar.
  const guardarPeriodo = async (nueva: Caja) => {
    try {
      const widgets = panel.data.widgets.map((c) => (c.id === nueva.id ? nueva : c))
      client.setQueryData(['panel'], await api<PanelOut>('/api/panel', { method: 'PUT', body: { widgets } }))
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }

  return (
    <div className="inicio inicio-completo">
      <div className="encabezado">
        <h1 id="titulo">{t('inicio.titulo')}</h1>
        <p className="fecha-dia">{formatDate(new Date().toISOString())}</p>
        {/* «Nuevo» es de quien agenda; la nota, solo de quien lleva expedientes. */}
        {/* La campana se esconde sola sin agenda.ver. */}
        <BookingBell />
        {canSeePatients(rol) && <NewMenu clinical={rol === 'admin' || rol === 'terapeuta'} />}
      </div>
      {cajas.length === 0 ? (
        <Empty>
          {t('inicio.vacio')} <Link to="/inicio/editar">{t('inicio.editar')}</Link>
        </Empty>
      ) : (
        <ul className="inicio-cuadricula">
          {cajas.map((c) => (
            <li key={c.id} className="inicio-celda" style={posicion(c)}>
              <Subpanel caja={c} onPeriodo={(nueva) => void guardarPeriodo(nueva)} />
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
