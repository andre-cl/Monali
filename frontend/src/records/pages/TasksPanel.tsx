import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Checkbox, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { api } from '../../api/client'
import { formatDate } from '../../ui/format'
import { DateInput, Empty, Field } from '../../ui/forms'
import { decryptTask, encryptTask } from '../client'
import { keyOf } from '../useRecord'
import { writeError } from './errors'
import { avisar, avisarError } from '../../ui/avisos'

interface Task {
  uid: string
  paciente: number | null
  rev: number
  sobre: string
  fecha_limite: string | null
  estado: 'pendiente' | 'hecha' | 'cancelada'
  enviar_al_paciente: boolean
}

export function TasksPanel({ uid, keys, latest, canWrite }: { uid: string; keys: Map<string, Uint8Array>; latest: { keyId: string; key: Uint8Array } | null; canWrite: boolean }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const tasks = useQuery({ queryKey: ['tareas', uid], queryFn: () => api<Task[]>(`/api/expedientes/${uid}/tareas`) })
  const [text, setText] = useState('')
  const [due, setDue] = useState('')
  const [send, setSend] = useState(false)

  const put = async (taskUid: string, rev: number, body: string, meta: Partial<Task>) => {
    if (!latest) return
    try {
      await api(`/api/expedientes/${uid}/tareas/${taskUid}`, {
        method: 'PUT',
        body: { ...encryptTask(latest.key, latest.keyId, uid, taskUid, rev, body), ...meta },
      })
      avisar(t('mensajes.cambiosGuardados'))
    } catch (e) {
      avisarError(writeError(e, t))
    } finally {
      await client.invalidateQueries({ queryKey: ['tareas', uid] })
    }
  }

  const description = (task: Task) => {
    const key = keyOf(keys, task.sobre)
    return key ? decryptTask(key, uid, task.uid, task.rev, task.sobre) : ''
  }

  return (
    <div className="panel">
      {tasks.data?.length === 0 && <Empty>{t('expediente.tareas.sinTareas')}</Empty>}
      <ul className="lista-simple">
        {tasks.data?.map((task) => {
          const body = description(task)
          const next = task.estado === 'pendiente' ? 'hecha' : 'pendiente'
          return (
            <li key={task.uid}>
              <span>
                <strong>{body}</strong>
                <span className="detalle">
                  {' '}
                  · {t(`expediente.tareas.estados.${task.estado}`)}
                  {task.fecha_limite ? ` · ${formatDate(task.fecha_limite)}` : ''}
                </span>
              </span>
              {canWrite && latest && (
                <Button
                  className="boton-secundario"
                  onPress={() =>
                    void put(task.uid, task.rev + 1, body, {
                      estado: next,
                      fecha_limite: task.fecha_limite,
                      enviar_al_paciente: task.enviar_al_paciente,
                      paciente: task.paciente,
                    })
                  }
                >
                  {t('expediente.tareas.marcar', { estado: t(`expediente.tareas.estados.${next}`).toLowerCase() })}
                </Button>
              )}
            </li>
          )
        })}
      </ul>
      {canWrite && latest && (
        <Form
          className="form"
          onSubmit={(e) => {
            e.preventDefault()
            void put(crypto.randomUUID(), 1, text, { estado: 'pendiente', fecha_limite: due || null, enviar_al_paciente: send }).then(() => {
              setText('')
              setDue('')
              setSend(false)
            })
          }}
        >
          <h2>{t('expediente.tareas.nueva')}</h2>
          <Field label={t('expediente.tareas.descripcion')} value={text} onChange={setText} isRequired />
          <DateInput label={t('expediente.tareas.limite')} value={due} onChange={setDue} />
          <Checkbox className="casilla" isSelected={send} onChange={setSend}>
            <span className="caja" aria-hidden="true">
              <svg viewBox="0 0 18 18">
                <polyline points="3 9.5 7.5 14 15 4.5" />
              </svg>
            </span>
            {t('expediente.tareas.enviar')}
          </Checkbox>
          <Button type="submit" className="boton">
            {t('expediente.tareas.crear')}
          </Button>
        </Form>
      )}
    </div>
  )
}
