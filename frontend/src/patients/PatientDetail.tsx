import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams } from 'react-router'

import { api } from '../api/client'
import { BackIcon } from '../app/icons'
import { NewAppointmentDialog } from '../agenda/NewAppointment'
import { useMe } from '../app/session'
import { openRecord } from '../records/openRecord'
import { Floating } from '../ui/Floating'
import { formatDate } from '../ui/format'
import { Empty, Field, LoadError, Skeleton } from '../ui/forms'
import { useReadOnly } from '../ui/readOnly'
import '../ui/ui.css'
import './Patients.css'
import { PatientForm } from './PatientForm'
import { SharedRecord } from './SharedRecord'
import { fullName, type Patient } from './types'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

interface RecordSummary {
  uid: string
  creado: string
  notas: number
  propio: boolean
  pacientes: number[]
  responsable_nombre: string
}

const CLINICAL = ['admin', 'terapeuta', 'supervisor']
// Telegram no lleva switch: lo decide la invitación. Cada canal y el dato que usa.
const AVISOS = [['email', 'email'], ['whatsapp', 'telefono']] as const

export function PatientDetail() {
  const { t } = useTranslation()
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const client = useQueryClient()
  const role = useMe().data?.rol ?? null
  const readOnly = useReadOnly()
  const [editing, setEditing] = useState(false)
  const [confirmBlock, setConfirmBlock] = useState(false)
  const [confirmArchive, setConfirmArchive] = useState(false)
  const [sharing, setSharing] = useState(false)
  const [booking, setBooking] = useState(false)
  const [reason, setReason] = useState('')
  const [telegramLink, setTelegramLink] = useState('')
  const patient = useQuery({ queryKey: ['paciente', id], queryFn: () => api<Patient>(`/api/pacientes/${id}`), retry: false })
  const clinical = role !== null && CLINICAL.includes(role)
  const activos = useQuery({ queryKey: ['avisos-activos'], queryFn: () => api<string[]>('/api/avisos/activos') })
  const records = useQuery({
    queryKey: ['expedientes', id],
    queryFn: () => api<RecordSummary[]>(`/api/expedientes?paciente=${id}`),
    enabled: clinical,
    // Al volver de escribir notas: el conteo y los expedientes nuevos, al día.
    staleTime: 0,
    refetchOnMount: 'always',
  })
  // La lista también: un nombre editado o un archivado debe verse en ella al volver.
  const refresh = () => {
    void client.invalidateQueries({ queryKey: ['paciente', id] })
    void client.invalidateQueries({ queryKey: ['pacientes'] })
  }
  const act = useMutation({
    mutationFn: (path: string) => api(`/api/pacientes/${id}/${path}`, { method: 'POST', body: path === 'bloquear' ? { motivo: reason } : {} }),
    onSuccess: (_d, path) => {
      refresh()
      avisar(t(`mensajes.paciente.${path}`))
      if (path === 'bloquear') navigate('/pacientes', { replace: true })
    },
    onError: (e) => avisarError(mensajeError(e, t)),
  })
  const invite = useMutation({
    mutationFn: () => api<{ link: string }>(`/api/avisos/pacientes/${id}/telegram`, { method: 'POST' }),
    onSuccess: (out) => {
      setTelegramLink(out.link)
      avisar(t('mensajes.enlaceCreado'))
    },
    onError: (e) => avisarError(mensajeError(e, t)),
  })
  const avisos = useMutation({
    mutationFn: (off: string[]) => api(`/api/pacientes/${id}`, { method: 'PATCH', body: { avisos_off: off } }),
    onSuccess: () => {
      refresh()
      avisar(t('mensajes.cambiosGuardados'))
    },
    onError: (e) => avisarError(mensajeError(e, t)),
  })
  const create = useMutation({
    // Con otros pacientes es un expediente de pareja o familia (12g).
    mutationFn: (others: number[]) => openRecord([Number(id), ...others]),
    onSuccess: (uid) => {
      // Sin esto, al volver la ficha cree que no hay expediente y ofrece abrir otro (duplicado).
      void client.invalidateQueries({ queryKey: ['expedientes', id] })
      avisar(t('mensajes.expedienteAbierto'))
      navigate(`/expedientes/${uid}`)
    },
    onError: (e) => avisarError(mensajeError(e, t)),
  })

  if (patient.isPending) return <Skeleton />
  if (patient.isError) return <LoadError error={patient.error} onRetry={() => void patient.refetch()} />
  const p = patient.data
  // Con uno solo, entrar es lo principal; con varios, se elige de la lista (cada uno con sus notas).
  const only = records.data?.length === 1 ? records.data[0] : undefined
  // Un individual propio por paciente: lo compartido por otro y lo de pareja o familia no cuentan.
  const own = records.data?.filter((r) => r.propio && r.pacientes.length === 1).length
  const canEdit = !readOnly && role !== null && ['admin', 'terapeuta', 'recepcionista'].includes(role)
  const canales = AVISOS.filter(([canal]) => activos.data?.includes(canal))
  const off = p.avisos_off ?? []
  const rows: [string, string][] = [
    [t('pacientes.campos.fecha_nacimiento'), formatDate(p.fecha_nacimiento)],
    [t('pacientes.campos.sexo'), t(`pacientes.sexos.${p.sexo ?? ''}`)],
    [t('pacientes.campos.telefono'), p.telefono || '—'],
    [t('pacientes.campos.email'), p.email || '—'],
    [t('pacientes.campos.domicilio'), p.domicilio || '—'],
    [t('pacientes.campos.liga'), p.liga || '—'],
    [t('pacientes.telegram'), p.telegram ? t('pacientes.telegramSuscrito') : '—'],
    [t('pacientes.campos.curp'), p.pais?.curp || '—'],
    [t('pacientes.ultima'), formatDate(p.ultima_atencion)],
  ]

  return (
    <div className="con-contexto">
      <section className="trabajo" aria-labelledby="titulo">
        <div className="encabezado">
          <div>
            <Link to="/pacientes" className="boton-icono" aria-label={t('pacientes.volver')}>
              <BackIcon />
            </Link>
            <h1 id="titulo">{fullName(p)}</h1>
            <p className="detalle">{t('pacientes.altaEl', { fecha: formatDate(p.alta) })}</p>
            {p.ejemplo && <span className="etiqueta-estado">{t('recorrido.insignia')}</span>}
          </div>
          {p.archivado ? (
            <span className="etiqueta-estado">{t('pacientes.archivado')}</span>
          ) : (
            canEdit && (
              <>
                <button type="button" className="boton-secundario" onClick={() => setBooking(true)}>
                  {t('pacientes.agendar')}
                </button>
                <NewAppointmentDialog open={booking} onClose={() => setBooking(false)} paciente={p.id} />
              </>
            )
          )}
        </div>
        <h2 className="seccion-titulo">{t('pacientes.datos')}</h2>
        {editing ? (
          <PatientForm
            initial={p}
            submitLabel={t('pacientes.guardar')}
            onSubmit={async (draft) => {
              await api(`/api/pacientes/${id}`, { method: 'PATCH', body: draft })
              setEditing(false)
              refresh()
              avisar(t('mensajes.cambiosGuardados'))
            }}
            onCancel={() => setEditing(false)}
          />
        ) : (
          <>
            <dl className="ficha">
              {rows.map(([k, v]) => (
                <div key={k} style={{ display: 'contents' }}>
                  <dt>{k}</dt>
                  <dd>{v}</dd>
                </div>
              ))}
            </dl>
            {canEdit && (
              <div className="acciones">
                <Button className="boton-secundario" onPress={() => setEditing(true)}>
                  {t('pacientes.editar')}
                </Button>
                {!p.archivado && (
                  <Button className="boton-secundario" isDisabled={invite.isPending} onPress={() => invite.mutate()}>
                    {t('pacientes.telegramInvitar')}
                  </Button>
                )}
              </div>
            )}
            {canEdit && !p.archivado && canales.length > 0 && (
              <fieldset className="interruptores">
                <legend>{t('pacientes.avisos')}</legend>
                {canales.map(([canal, campo]) => (
                    <label key={canal} className="casilla-simple">
                      <input
                        type="checkbox"
                        role="switch"
                        checked={!off.includes(canal)}
                        disabled={!p[campo] || avisos.isPending}
                        onChange={(e) => avisos.mutate(e.target.checked ? off.filter((c) => c !== canal) : [...off, canal])}
                      />
                      {t(`pacientes.avisosCanal.${canal}`)}
                      {!p[campo] && <span className="detalle"> · {t('pacientes.avisosSinDato')}</span>}
                    </label>
                ))}
              </fieldset>
            )}
            {telegramLink && (
              <div className="aviso-ical">
                <p>{t('pacientes.telegramTexto')}</p>
                <label htmlFor="telegram-link">{t('pacientes.telegramLink')}</label>
                <input id="telegram-link" readOnly value={telegramLink} onFocus={(e) => e.target.select()} />
                <button type="button" className="boton-secundario" onClick={() => void navigator.clipboard?.writeText(telegramLink)}>
                  {t('pruebas.copiar')}
                </button>
              </div>
            )}
          </>
        )}
        {!readOnly && (role === 'admin' || role === 'terapeuta') && (
          <div className="zona-peligro">
            <p>{t('pacientes.archivarTexto')}</p>
            {confirmArchive && !p.archivado ? (
              <div className="acciones">
                <span role="alert">{t('pacientes.archivarConfirmar')}</span>
                <Button
                  className="boton"
                  onPress={() => {
                    setConfirmArchive(false)
                    act.mutate('archivar')
                  }}
                >
                  {t('pacientes.siArchivar')}
                </Button>
                <Button className="boton-secundario" onPress={() => setConfirmArchive(false)}>
                  {t('app.cancelar')}
                </Button>
              </div>
            ) : (
              <Button className="boton-secundario" onPress={() => (p.archivado ? act.mutate('desarchivar') : setConfirmArchive(true))}>
                {p.archivado ? t('pacientes.desarchivar') : t('pacientes.archivar')}
              </Button>
            )}
            {/* ARCO no se deshace y es rarísimo: plegado aparte para que no pese igual que Archivar. */}
            {role === 'admin' && (
              <details className="arco">
                <summary>{t('pacientes.bloquear')}</summary>
                <p>{t('pacientes.bloquearTexto')}</p>
                {confirmBlock ? (
                  <>
                    <Field label={t('pacientes.bloquearMotivo')} value={reason} onChange={setReason} />
                    <div className="acciones">
                      <Button className="boton-peligro" onPress={() => act.mutate('bloquear')}>
                        {t('pacientes.bloquearConfirmar')}
                      </Button>
                      <Button className="boton-secundario" onPress={() => setConfirmBlock(false)}>
                        {t('app.cancelar')}
                      </Button>
                    </div>
                  </>
                ) : (
                  <Button className="boton-secundario" onPress={() => setConfirmBlock(true)}>
                    {t('pacientes.bloquearSeguir')}
                  </Button>
                )}
              </details>
            )}
          </div>
        )}
      </section>
      {clinical && (
        <aside className="contexto ficha-expedientes" aria-labelledby="expedientes" data-tour="expedientes">
          <h2 id="expedientes">{t('pacientes.expedientes')}</h2>
          {records.data?.length === 0 && <Empty>{t('pacientes.sinExpedientes')}</Empty>}
          <ul className="lista-simple">
            {records.data?.map((r) => (
              <li key={r.uid}>
                {/* Con uno solo, el botón «Ver expediente» ya lleva a él: no dos accesos al mismo. */}
                {!only && <Link to={`/expedientes/${r.uid}`}>{t('pacientes.expedienteDe', { fecha: formatDate(r.creado) })}</Link>}
                <span className="detalle">{t('pacientes.notas', { count: r.notas })}</span>
                {!r.propio && <span className="detalle">{t('pacientes.compartidoPor', { nombre: r.responsable_nombre })}</span>}
              </li>
            ))}
          </ul>
          {/* Con expediente, lo principal es entrar a él. */}
          {only && (
            <Link className="boton" to={`/expedientes/${only.uid}`}>
              {t('pacientes.verExpediente')}
            </Link>
          )}
          {!readOnly && role !== 'supervisor' && own === 0 && (
            <Button className="boton" isDisabled={create.isPending} onPress={() => create.mutate([])}>
              {t('pacientes.nuevoExpediente')}
            </Button>
          )}
          {!readOnly && (role === 'admin' || role === 'terapeuta') && (
            <>
              <Button className="boton-secundario" onPress={() => setSharing(true)}>
                {t('pacientes.compartido')}
              </Button>
              <Floating open={sharing} onClose={() => setSharing(false)} aria-labelledby="compartido-titulo">
                <SharedRecord patientId={Number(id)} pending={create.isPending} onOpen={(others) => create.mutate(others)} />
              </Floating>
            </>
          )}
        </aside>
      )}
    </div>
  )
}
