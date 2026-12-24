import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { api } from '../api/client'
import { avisar, avisarError, mensajeError } from '../ui/avisos'
import { MenuSelect, Skeleton } from '../ui/forms'

interface Mensaje {
  evento: string
  asunto: string
  cuerpo: string
  asunto_defecto: string
  cuerpo_defecto: string
}

// Las mismas que acepta el servidor (backend/apps/notifications/templates.py, VARIABLES).
const VARIABLES = ['consultorio', 'fecha', 'hora', 'terapeuta', 'direccion', 'sala', 'paciente'] as const

/** Texto propio de cada aviso automático, con variables. Vacío = el de por defecto. */
export function Mensajes() {
  const { t } = useTranslation()
  const list = useQuery({ queryKey: ['avisos', 'mensajes'], queryFn: () => api<Mensaje[]>('/api/avisos/mensajes') })
  const [evento, setEvento] = useState('')
  if (!list.data) return <Skeleton rows={3} />
  const actual = list.data.find((m) => m.evento === evento) ?? list.data[0]
  return (
    <div className="consultorio">
      <p className="detalle">{t('avisos.mensajes.ayuda')}</p>
      <MenuSelect
        label={t('avisos.mensajes.evento')}
        value={actual.evento}
        options={list.data.map((m) => ({ id: m.evento, label: t(`avisos.eventos.${m.evento}`) }))}
        onChange={setEvento}
      />
      {/* key: al cambiar de evento el formulario arranca con el texto de ese evento. */}
      <MensajeForm key={actual.evento} mensaje={actual} />
      <h2 className="detalle">{t('avisos.mensajes.variables')}</h2>
      <ul className="detalle">
        {VARIABLES.map((v) => (
          <li key={v}>
            <code>{`{${v}}`}</code> {t(`avisos.mensajes.variable.${v}`)}
          </li>
        ))}
      </ul>
    </div>
  )
}

function MensajeForm({ mensaje }: { mensaje: Mensaje }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const [asunto, setAsunto] = useState(mensaje.asunto)
  const [cuerpo, setCuerpo] = useState(mensaje.cuerpo)
  const [busy, setBusy] = useState(false)

  const save = async (body: { asunto: string; cuerpo: string }) => {
    setBusy(true)
    try {
      await api(`/api/avisos/mensajes/${mensaje.evento}`, { method: 'PUT', body })
      setAsunto(body.asunto)
      setCuerpo(body.cuerpo)
      await client.invalidateQueries({ queryKey: ['avisos', 'mensajes'] })
      avisar(t('avisos.guardado'))
    } catch (e) {
      avisarError(mensajeError(e, t))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Form className="form" onSubmit={(e) => (e.preventDefault(), void save({ asunto, cuerpo }))}>
      <div className="campo">
        <label htmlFor="mensaje-asunto">{t('avisos.mensajes.asunto')}</label>
        <input id="mensaje-asunto" maxLength={200} value={asunto} placeholder={mensaje.asunto_defecto} onChange={(e) => setAsunto(e.target.value)} />
      </div>
      <div className="campo">
        <label htmlFor="mensaje-cuerpo">{t('avisos.mensajes.cuerpo')}</label>
        <textarea id="mensaje-cuerpo" rows={4} maxLength={1000} value={cuerpo} placeholder={mensaje.cuerpo_defecto} onChange={(e) => setCuerpo(e.target.value)} />
      </div>
      <div className="acciones">
        <Button type="submit" className="boton-secundario" isDisabled={busy}>
          {t('avisos.guardar')}
        </Button>
        <Button className="boton-secundario" isDisabled={busy} onPress={() => void save({ asunto: '', cuerpo: '' })}>
          {t('avisos.mensajes.restaurar')}
        </Button>
      </div>
    </Form>
  )
}
