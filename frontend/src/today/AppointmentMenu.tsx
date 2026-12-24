import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Menu, MenuItem, MenuTrigger, Popover, type Key } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { AppointmentPanel } from '../agenda/AppointmentPanel'
import { NEXT, saveAppointment, useLocations, useTypes, type Appointment } from '../agenda/data'
import { Floating } from '../ui/Floating'
import { useReadOnly } from '../ui/readOnly'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

/** El ⋯ de una cita en Mi día: marcarla al momento; mover o cancelar abren el panel de la agenda, flotando. */
export function AppointmentMenu({ appointment: a, timeZone }: { appointment: Appointment; timeZone: string }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const readOnly = useReadOnly()
  const types = useTypes()
  const locations = useLocations()
  const [panel, setPanel] = useState<'mover' | 'cancelar' | null>(null)
  if (readOnly) return null

  const next = NEXT[a.estado] ?? []
  const label = t('miDia.acciones', { nombre: a.paciente_nombre })
  const act = async (key: Key) => {
    if (key === 'mover' || key === 'cancelar') return setPanel(key)
    try {
      await saveAppointment(client, `/api/agenda/citas/${a.uid}`, { estado: key })
      avisar(t(`agenda.hecho.${String(key)}`))
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }

  return (
    <span className="dia-cita-menu">
      <MenuTrigger>
        {/* Cancelada o completada ya no se modifica, pero su ⋯ sigue ahí (desactivado) para que las filas se vean iguales. */}
        <Button className="dia-cita-mas" aria-label={label} isDisabled={a.estado === 'cancelada' || a.estado === 'completada'}>
          <span aria-hidden="true">⋯</span>
        </Button>
        <Popover className="nuevo-menu" placement="bottom end">
          <Menu
            aria-label={label}
            disabledKeys={(['completada', 'no_asistio'] as const).filter((s) => !next.includes(s))}
            onAction={(key) => void act(key)}
          >
            <MenuItem id="mover">{t('agenda.mover')}</MenuItem>
            <MenuItem id="completada">{t('agenda.marcar.completada')}</MenuItem>
            <MenuItem id="no_asistio">{t('agenda.marcar.no_asistio')}</MenuItem>
            <MenuItem id="cancelar">{t('agenda.cancelarCita')}</MenuItem>
          </Menu>
        </Popover>
      </MenuTrigger>
      <Floating open={panel !== null} onClose={() => setPanel(null)} aria-labelledby="contexto-titulo">
        {panel && (
          <AppointmentPanel
            appointment={a}
            type={types.data?.find((x) => x.id === a.tipo)}
            therapist={undefined}
            locations={locations.data ?? []}
            timeZone={timeZone}
            start={panel}
          />
        )}
      </Floating>
    </span>
  )
}
