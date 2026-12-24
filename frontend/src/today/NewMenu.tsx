import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useDeferredValue, useState } from 'react'
import { Button, Menu, MenuItem, MenuTrigger, Popover } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'

import { NewAppointmentDialog } from '../agenda/NewAppointment'
import { api } from '../api/client'
import { NoteIcon, PlusIcon, SectionIcon } from '../app/icons'
import { NewPatientDialog } from '../patients/Patients'
import { fullName, type Patient } from '../patients/types'
import { Floating } from '../ui/Floating'
import { Empty, Field } from '../ui/forms'
import { latestRecord } from './moments'
import { avisarError, mensajeError } from '../ui/avisos'

/** «+ Nuevo»: nota (solo clínicos), cita o paciente. La nota pide antes a quién. */
export function NewMenu({ clinical }: { clinical: boolean }) {
  const { t } = useTranslation()
  const [picking, setPicking] = useState(false)
  const [booking, setBooking] = useState(false)
  const [adding, setAdding] = useState(false)

  return (
    <>
      <MenuTrigger>
        <Button className="boton">
          <PlusIcon />
          {t('miDia.nuevo')}
        </Button>
        <Popover className="nuevo-menu crear-menu" placement="bottom end">
          <Menu
            aria-label={t('miDia.nuevo')}
            onAction={(key) => (key === 'nota' ? setPicking(true) : key === 'cita' ? setBooking(true) : setAdding(true))}
          >
            {clinical && (
              <MenuItem id="nota">
                <NoteIcon />
                {t('miDia.nuevaNota')}
              </MenuItem>
            )}
            <MenuItem id="cita">
              <SectionIcon name="agenda" />
              {t('miDia.nuevaCita')}
            </MenuItem>
            <MenuItem id="paciente">
              <SectionIcon name="pacientes" />
              {t('miDia.nuevoPaciente')}
            </MenuItem>
          </Menu>
        </Popover>
      </MenuTrigger>
      <Floating open={picking} onClose={() => setPicking(false)} aria-labelledby="elegir-paciente">
        <PatientPicker />
      </Floating>
      <NewAppointmentDialog open={booking} onClose={() => setBooking(false)} />
      <NewPatientDialog open={adding} onClose={() => setAdding(false)} />
    </>
  )
}

function PatientPicker() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [q, setQ] = useState('')
  const query = useDeferredValue(q.trim())
  const patients = useQuery({
    queryKey: ['pacientes', query, false],
    queryFn: () => api<Patient[]>(`/api/pacientes?q=${encodeURIComponent(query)}&archivados=false&limite=50`),
    placeholderData: keepPreviousData,
  })

  const pick = async (id: number) => {
    try {
      const uid = latestRecord(await api<{ uid: string; creado: string }[]>(`/api/expedientes?paciente=${id}`))
      // Sin expediente, su ficha: ahí se abre uno.
      navigate(uid ? `/expedientes/${uid}/notas/nueva` : `/pacientes/${id}`)
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }

  return (
    <>
      <h2 id="elegir-paciente">{t('miDia.elegirPaciente')}</h2>
      <Field label={t('miDia.buscarPaciente')} type="search" value={q} onChange={setQ} autoFocus />
      {patients.data?.length === 0 ? (
        <Empty>{t('miDia.sinResultados')}</Empty>
      ) : (
        <ul className="lista-simple flotante-lista">
          {patients.data?.slice(0, 8).map((p) => (
            <li key={p.id}>
              <button type="button" className="enlace" onClick={() => void pick(p.id)}>
                {fullName(p)}
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  )
}
