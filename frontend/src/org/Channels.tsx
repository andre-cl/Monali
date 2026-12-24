import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Checkbox, Form, Tab, TabList, TabPanel, Tabs } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { api } from '../api/client'
import { Empty, Field, Skeleton } from '../ui/forms'
import '../ui/ui.css'
import './org.css'
import { avisar, avisarError, mensajeError } from '../ui/avisos'
import { Mensajes } from './Mensajes'

interface Entrega {
  evento: string
  estado: string
  canal: string
  error: string
  creado: string
  enviado: string | null
}

export interface ChannelInfo {
  canal: string
  activo: boolean
  campos: { nombre: string; secreto: boolean }[]
  valores: Record<string, string>
  guardados: string[] // secretos que ya están guardados; el servidor nunca los devuelve
}

/** Canales de aviso (solo admin): credenciales de cada canal y un mensaje de prueba. */
export function Channels() {
  const { t } = useTranslation()
  const list = useQuery({ queryKey: ['avisos'], queryFn: () => api<ChannelInfo[]>('/api/avisos') })
  return (
    <section aria-labelledby="titulo-avisos">
      <div className="encabezado">
        <h1 id="titulo-avisos">{t('avisos.titulo')}</h1>
      </div>
      <p>{t('avisos.intro')}</p>
      {!list.data ? (
        <Skeleton rows={4} />
      ) : (
        // Un canal a la vez: las cuatro tarjetas y el registro apilados saturaban la página.
        <Tabs className="pestanas">
          <TabList aria-label={t('avisos.titulo')}>
            {list.data.map((c) => (
              <Tab key={c.canal} id={c.canal}>
                {t(`avisos.canales.${c.canal}`)}
              </Tab>
            ))}
            <Tab id="mensajes">{t('avisos.mensajes.titulo')}</Tab>
            <Tab id="registro">{t('avisos.registro.titulo')}</Tab>
          </TabList>
          {list.data.map((c) => (
            <TabPanel key={c.canal} id={c.canal}>
              <ChannelCard channel={c} />
            </TabPanel>
          ))}
          <TabPanel id="mensajes">
            <Mensajes />
          </TabPanel>
          <TabPanel id="registro">
            <Registro />
          </TabPanel>
        </Tabs>
      )}
    </section>
  )
}

/** Cada aviso automático con su estado. El servidor no devuelve el texto ni el destino. */
function Registro() {
  const { t } = useTranslation()
  const entregas = useQuery({ queryKey: ['avisos', 'entregas'], queryFn: () => api<Entrega[]>('/api/avisos/entregas') })
  return (
    <div className="consultorio">
      <p className="detalle">{t('avisos.registro.ayuda')}</p>
      {!entregas.data ? (
        <Skeleton rows={2} />
      ) : entregas.data.length === 0 ? (
        <Empty>{t('avisos.registro.vacio')}</Empty>
      ) : (
        <table className="registro-avisos">
          <thead>
            <tr>
              <th scope="col">{t('avisos.registro.columnas.fecha')}</th>
              <th scope="col">{t('avisos.registro.columnas.evento')}</th>
              <th scope="col">{t('avisos.registro.columnas.canal')}</th>
              <th scope="col">{t('avisos.registro.columnas.estado')}</th>
            </tr>
          </thead>
          <tbody>
            {entregas.data.map((e, i) => (
              <tr key={i}>
                <td>{new Date(e.creado).toLocaleString()}</td>
                <td>{t(`avisos.eventos.${e.evento}`)}</td>
                <td>{e.canal ? t(`avisos.canales.${e.canal}`) : '—'}</td>
                <td>{t(`avisos.estados.${e.estado}`)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}

function ChannelCard({ channel }: { channel: ChannelInfo }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const [active, setActive] = useState(channel.activo)
  const [values, setValues] = useState<Record<string, string>>(channel.valores)
  const [to, setTo] = useState('')
  const [link, setLink] = useState('')
  const [busy, setBusy] = useState(false)

  const run = async (work: () => Promise<string>) => {
    setLink('')
    setBusy(true)
    try {
      avisar(await work())
    } catch (e) {
      avisarError(mensajeError(e, t))
    } finally {
      setBusy(false)
    }
  }
  const save = () =>
    void run(async () => {
      await api(`/api/avisos/${channel.canal}`, { method: 'PUT', body: { activo: active, valores: values } })
      // Los secretos escritos ya están guardados: se vacían para no reenviarlos.
      setValues((v) => Object.fromEntries(Object.entries(v).filter(([k]) => !channel.campos.find((c) => c.nombre === k)?.secreto)))
      await client.invalidateQueries({ queryKey: ['avisos'] })
      return t('avisos.guardado')
    })
  const test = () =>
    void run(async () => {
      const out = await api<{ link: string; bot?: string }>(`/api/avisos/${channel.canal}/prueba`, { method: 'POST', body: { destino: to } })
      setLink(out.link)
      return out.bot ? t('avisos.botListo', { bot: out.bot }) : t('avisos.pruebaLista')
    })

  return (
    <div className="consultorio">
      <p className="detalle">{t(`avisos.ayuda.${channel.canal}`)}</p>
      <Form className="form" onSubmit={(e) => (e.preventDefault(), save())}>
        <Checkbox className="casilla" isSelected={active} onChange={setActive}>
          <span className="caja" aria-hidden="true">
            <svg viewBox="0 0 18 18">
              <polyline points="3 9.5 7.5 14 15 4.5" />
            </svg>
          </span>
          {t('avisos.activo')}
        </Checkbox>
        {/* Los campos aparecen al marcar Activo; Guardar se queda para poder guardar el apagado. */}
        {active &&
          channel.campos.map((f) => (
            <Field
              key={f.nombre}
              label={t(`avisos.campos.${f.nombre}`)}
              type={f.secreto ? 'password' : 'text'}
              autoComplete="off"
              value={values[f.nombre] ?? ''}
              onChange={(v) => setValues((old) => ({ ...old, [f.nombre]: v }))}
              description={f.secreto && channel.guardados.includes(f.nombre) ? t('avisos.secretoGuardado') : undefined}
            />
          ))}
        <Button type="submit" className="boton-secundario" isDisabled={busy}>
          {t('avisos.guardar')}
        </Button>
      </Form>
      {channel.activo && (
        <Form className="form" onSubmit={(e) => (e.preventDefault(), test())}>
          <Field label={t(`avisos.destino.${channel.canal}`)} value={to} onChange={setTo} />
          <Button type="submit" className="boton-secundario" isDisabled={busy}>
            {t('avisos.probar')}
          </Button>
        </Form>
      )}
      {link && (
        <p>
          <a href={link} target="_blank" rel="noreferrer">
            {t('avisos.abrirWhatsApp')}
          </a>
        </p>
      )}
    </div>
  )
}
