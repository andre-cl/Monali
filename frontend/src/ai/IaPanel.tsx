import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Checkbox, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'

import { ApiError, api } from '../api/client'
import { useMe } from '../app/session'
import { abrirSecciones } from '../pdf/abrir'
import { notaMarkdown } from '../pdf/datos'
import { abrirFirmadas } from '../pdf/usePdf'
import type { RecordDetail } from '../records/useRecord'
import { Field, Notice } from '../ui/forms'
import { chatDirecto } from './directo'
import { desidentificar, reidentificar, type Mapa } from './desidentificar'
import { LIMITE, armarTexto, type Funcion } from './expediente'
import { SinCampoDeTexto, crearBorrador } from './transcribir'
import { Transcripcion } from './Transcripcion'
import type { IaEstado } from './useIaEstado'
import './ia.css'
import { avisarError, mensajeError } from '../ui/avisos'

// `instrucciones`: solo en E2E por la ruta directa (las da el servidor en /reglas).
// `borrador`: el resumen de una transcripción (13e) termina en un borrador nuevo, no en pantalla.
type Borrador = { transcripcion: string; plantilla: number; audio: File | null }
type Vista = { funcion: Funcion; texto: string; mapa: Mapa; instrucciones?: Record<string, string>; borrador?: Borrador }
type Reglas = { patrones: Record<string, string>; nombres: string[]; instrucciones: Record<string, string> }

/**
 * Funciones de IA sobre el expediente (fase 13c). El navegador descifra y arma el texto;
 * el servidor quita los datos identificables; el terapeuta revisa lo que saldrá y confirma; la
 * respuesta se re-identifica aquí. Nada se guarda ni se escribe en una nota.
 *
 * En E2E (13d) el servidor no ve texto claro: el navegador desidentifica con las reglas
 * del país y los nombres que le da /reglas, y manda directo al proveedor local o, si el terapeuta
 * acepta la advertencia, por el servidor (que solo ve el texto enmascarado).
 */
type Props = {
  detail: RecordDetail
  keys: Map<string, Uint8Array>
  estado: IaEstado
  // Llave vigente para escribir: sin ella (solo lectura, supervisor) no hay transcripción.
  latest?: { key: Uint8Array; keyId: string } | null
}

export function IaPanel({ detail, keys, estado, latest = null }: Props) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const me = useMe().data
  const navigate = useNavigate()
  const uid = detail.uid
  const [pregunta, setPregunta] = useState('')
  const [vista, setVista] = useState<Vista | null>(null)
  const [respuesta, setRespuesta] = useState('')
  const [busy, setBusy] = useState(false)
  const [aceptada, setAceptada] = useState(false)
  const e2e = estado.modo === 'e2e'

  const run = async (work: () => Promise<void>) => {
    setBusy(true)
    try {
      await work()
    } catch (e) {
      if (e instanceof SinCampoDeTexto) avisarError(t('ia.transcripcion.sinCampo'))
      else avisarError(mensajeError(e, t))
    } finally {
      setBusy(false)
    }
  }

  const preparar = (funcion: Funcion, borrador?: Borrador) =>
    void run(async () => {
      setRespuesta('')
      let texto: string
      let nombres: string[]
      if (borrador) {
        texto = borrador.transcripcion.slice(0, LIMITE)
        nombres = [me?.nombre ?? ''].filter(Boolean)
      } else {
        const notas = await abrirFirmadas(client, uid, keys)
        texto = armarTexto(funcion, abrirSecciones(uid, detail.secciones, keys), notas.map(notaMarkdown), funcion === 'pregunta' ? pregunta : '')
        // El nombre de los pacientes lo agrega el servidor; aquí, quienes firman las notas.
        nombres = [...new Set([me?.nombre ?? '', ...notas.map((n) => n.nota.autor_nombre)].filter(Boolean))]
      }
      setAceptada(false)
      if (e2e) {
        const reglas = await api<Reglas>(`/api/ia/expedientes/${uid}/reglas`)
        const out = desidentificar(texto, { patrones: reglas.patrones, nombres: [...reglas.nombres, ...nombres] })
        setVista({ funcion, ...out, instrucciones: reglas.instrucciones, borrador })
        return
      }
      const out = await api<{ texto: string; mapa: Mapa }>(`/api/ia/expedientes/${uid}/desidentificar`, { method: 'POST', body: { texto, nombres } })
      setVista({ funcion, ...out, borrador })
    })

  const enviar = (v: Vista) =>
    void run(async () => {
      let respuesta: string
      if (e2e && estado.directo && v.instrucciones) {
        await api(`/api/ia/expedientes/${uid}/uso`, { method: 'POST', body: { funcion: v.funcion } })
        respuesta = await chatDirecto(estado.directo, v.instrucciones[v.funcion], v.texto).catch(() => {
          throw new ApiError(0, { detail: t('ia.panel.directoError') })
        })
      } else {
        const body = { funcion: v.funcion, texto: v.texto, ...(e2e ? { advertencia_aceptada: true } : {}) }
        respuesta = (await api<{ respuesta: string }>(`/api/ia/expedientes/${uid}/consultar`, { method: 'POST', body })).respuesta
      }
      setVista(null)
      if (v.borrador && latest) return abrirBorrador(v.borrador, reidentificar(respuesta, v.mapa))
      setRespuesta(reidentificar(respuesta, v.mapa))
    })

  // Borrador NUEVO con la transcripción (y el resumen): el terapeuta lo revisa y firma él.
  const abrirBorrador = async (b: Borrador, resumen = '') => {
    const nota = await crearBorrador(uid, latest!, b.plantilla, b.transcripcion, resumen, b.audio)
    await client.invalidateQueries({ queryKey: ['notas', uid] })
    navigate(`/expedientes/${uid}/notas/${nota}`)
  }

  return (
    <div className="panel ia-panel">
      <p>{t('ia.panel.intro')}</p>
      <div className="acciones">
        {(['tldr', 'historial', 'temas'] as const).map((f) => (
          <Button key={f} className="boton-secundario" isDisabled={busy} onPress={() => preparar(f)}>
            {t(`ia.panel.funciones.${f}`)}
          </Button>
        ))}
      </div>
      <Form className="form" onSubmit={(e) => (e.preventDefault(), preparar('pregunta'))}>
        <Field label={t('ia.panel.pregunta')} value={pregunta} onChange={setPregunta} isRequired />
        <Button type="submit" className="boton-secundario" isDisabled={busy || !pregunta.trim()}>
          {t('ia.panel.preguntar')}
        </Button>
      </Form>
      <Notice>{busy ? t('ia.panel.trabajando') : ''}</Notice>
      {latest && (
        <Transcripcion
          uid={uid}
          busy={busy}
          onResumir={(transcripcion, plantilla, audio) => preparar('resumen', { transcripcion, plantilla, audio })}
          onGuardar={(transcripcion, plantilla, audio) => void run(() => abrirBorrador({ transcripcion, plantilla, audio }))}
        />
      )}
      {vista && (
        <section aria-labelledby="ia-vista">
          <h2 id="ia-vista">{t('ia.panel.vistaTitulo')}</h2>
          <p>{t('ia.panel.vistaTexto')}</p>
          {e2e && <p className="aviso">{t('ia.panel.sinNer')}</p>}
          <pre className="ia-texto" tabIndex={0}>{vista.texto}</pre>
          {e2e && !estado.directo && (
            <Checkbox className="casilla" isSelected={aceptada} onChange={setAceptada}>
              <span className="caja" aria-hidden="true">
                <svg viewBox="0 0 18 18">
                  <polyline points="3 9.5 7.5 14 15 4.5" />
                </svg>
              </span>
              {t('ia.panel.porServidor')}
            </Checkbox>
          )}
          <div className="acciones">
            <Button className="boton" isDisabled={busy || (e2e && !estado.directo && !aceptada)} onPress={() => enviar(vista)}>
              {t('ia.panel.enviar')}
            </Button>
            <Button className="boton-secundario" isDisabled={busy} onPress={() => setVista(null)}>
              {t('ia.panel.cancelar')}
            </Button>
          </div>
        </section>
      )}
      {respuesta && (
        <section aria-labelledby="ia-respuesta">
          <h2 id="ia-respuesta">{t('ia.panel.respuesta')}</h2>
          <p className="aviso">{t('ia.panel.verifica')}</p>
          <p className="ia-texto">{respuesta}</p>
          <Button className="boton-secundario" onPress={() => void navigator.clipboard.writeText(respuesta)}>
            {t('ia.panel.copiar')}
          </Button>
        </section>
      )}
    </div>
  )
}
