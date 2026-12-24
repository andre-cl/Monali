import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Header, Menu, MenuItem, MenuSection, MenuTrigger, Popover } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'

import { RequestPanel } from '../agenda/RequestPanel'
import { useLocations, useNotices, useOrg, useRequests, useShareNotices, useTherapists, useTypes, type BookingNotice, type ShareNotice } from '../agenda/data'
import { dayIn, whenIn } from '../agenda/dates'
import { api } from '../api/client'
import { BellIcon } from '../app/icons'
import { fullName } from '../patients/types'
import { Floating } from '../ui/Floating'
import './BookingBell.css'

const VER_MAS = 'ver-mas'

/** Lo que llegó de la página pública: reservaciones por confirmar y lo que el paciente canceló o cambió con su folio. */
export function BookingBell() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const client = useQueryClient()
  const requests = useRequests()
  const notices = useNotices()
  const shares = useShareNotices()
  const tz = useOrg().data?.zona_horaria
  // La solicitud se atiende en su ventana, donde uno esté: sin ir a la agenda.
  const [abierta, setAbierta] = useState<string | null>(null)
  const [verTodo, setVerTodo] = useState(false)
  const types = useTypes()
  const locations = useLocations()
  const therapists = useTherapists()
  // Sin agenda.ver las solicitudes fallan: sin campana. Si solo fallan los avisos, las reservaciones igual se ven.
  if (!requests.data || !tz) return null
  const pending = requests.data
  const changes = notices.data ?? []
  // Sin expedientes.ver (recepción) falla: sin esa sección.
  const shared = shares.data ?? []
  const count = pending.length + changes.length + shared.length
  // Al aprobarla o rechazarla sale de las pendientes y la ventana se cierra sola.
  const pendiente = pending.find((x) => x.uid === abierta)
  const varios = (therapists.data?.length ?? 0) > 1
  const label = count ? t('miDia.avisos.campana', { count }) : t('miDia.avisos.ninguna')

  const open = (n: BookingNotice) => {
    // Visto = ya no sale a nadie; si falla, vuelve a salir en el siguiente sondeo.
    void api(`/api/agenda/avisos/${n.uid}/visto`, { method: 'POST' })
      .catch(() => undefined)
      .then(() => client.invalidateQueries({ queryKey: ['agenda-avisos'] }))
    const at = n.despues ?? n.antes
    navigate(`/agenda?fecha=${dayIn(at, tz)}${n.cita ? `&cita=${n.cita}` : ''}`)
  }
  const openShare = (s: ShareNotice) => {
    void api(`/api/expedientes/avisos/${s.uid}/visto`, { method: 'POST' })
      .catch(() => undefined)
      .then(() => client.invalidateQueries({ queryKey: ['expedientes-avisos'] }))
    navigate(s.paciente ? `/pacientes/${s.paciente}` : `/expedientes/${s.expediente}`)
  }
  const what = (n: BookingNotice) =>
    n.tipo === 'cancelo'
      ? t('miDia.avisos.cancelo', { cuando: whenIn(n.antes, tz) })
      : t('miDia.avisos.reprogramo', { antes: whenIn(n.antes, tz), despues: whenIn(n.despues!, tz) })

  // Una sola lista, en orden de urgencia: el menú muestra las primeras 3 y «Ver más» abre todas.
  type Item = { uid: string; seccion: 'porConfirmar' | 'cambios' | 'compartidos'; nombre: string; detalle: string; abrir: () => void }
  const items: Item[] = [
    ...pending.map((r) => ({ uid: r.uid, seccion: 'porConfirmar' as const, nombre: fullName(r.contacto), detalle: whenIn(r.inicio, tz), abrir: () => setAbierta(r.uid) })),
    ...changes.map((n) => ({ uid: n.uid, seccion: 'cambios' as const, nombre: n.nombre, detalle: what(n), abrir: () => open(n) })),
    ...shared.map((s) => ({ uid: s.uid, seccion: 'compartidos' as const, nombre: s.pacientes.join(', '), detalle: t('miDia.avisos.compartidoDe', { nombre: s.de }), abrir: () => openShare(s) })),
  ]
  const MAX = 3
  const secciones = (lista: Item[]) => (['porConfirmar', 'cambios', 'compartidos'] as const).map((k) => [k, lista.filter((x) => x.seccion === k)] as const).filter(([, xs]) => xs.length > 0)

  return (
    <>
      <MenuTrigger>
        <Button className="boton-secundario campana" aria-label={label}>
          <BellIcon />
          {count > 0 && (
            <span className="campana-cuenta" aria-hidden="true">
              {count}
            </span>
          )}
        </Button>
        <Popover className="nuevo-menu campana-menu" placement="bottom end">
          <Menu
            aria-label={t('miDia.avisos.titulo')}
            renderEmptyState={() => <p className="campana-vacio">{t('miDia.avisos.vacio')}</p>}
            onAction={(key) => (key === VER_MAS ? setVerTodo(true) : items.find((x) => x.uid === key)?.abrir())}
          >
            {secciones(items.slice(0, MAX)).map(([k, xs]) => (
              <MenuSection key={k}>
                <Header>{t(`miDia.avisos.${k}`)}</Header>
                {xs.map((x) => (
                  <MenuItem key={x.uid} id={x.uid} textValue={`${x.nombre} ${x.detalle}`}>
                    <strong>{x.nombre}</strong> <span className="detalle">{x.detalle}</span>
                  </MenuItem>
                ))}
              </MenuSection>
            ))}
            {items.length > MAX && (
              <MenuItem id={VER_MAS} className="campana-ver-mas">
                {t('miDia.avisos.verMas')}
              </MenuItem>
            )}
          </Menu>
        </Popover>
      </MenuTrigger>
      <Floating open={verTodo} onClose={() => setVerTodo(false)} className="campana-todos" aria-labelledby="avisos-titulo">
        <h2 id="avisos-titulo">{t('miDia.avisos.titulo')}</h2>
        {secciones(items).map(([k, xs]) => (
          <section key={k} aria-labelledby={`avisos-${k}`}>
            <h3 id={`avisos-${k}`}>{t(`miDia.avisos.${k}`)}</h3>
            <ul className="lista-simple">
              {xs.map((x) => (
                <li key={x.uid}>
                  <button
                    type="button"
                    className="enlace"
                    onClick={() => {
                      setVerTodo(false)
                      x.abrir()
                    }}
                  >
                    {x.nombre}
                  </button>
                  <span className="detalle">{x.detalle}</span>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </Floating>
      <Floating open={pendiente !== undefined} onClose={() => setAbierta(null)} aria-labelledby="solicitud-titulo">
        {pendiente && (
          <RequestPanel
            key={pendiente.uid}
            request={pendiente}
            type={types.data?.find((x) => x.id === pendiente.tipo)}
            therapist={varios ? therapists.data?.find((x) => x.id === pendiente.terapeuta)?.nombre : undefined}
            locations={locations.data ?? []}
            timeZone={tz}
            onDone={() => setAbierta(null)}
          />
        )}
      </Floating>
    </>
  )
}
