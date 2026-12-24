import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useState, type ReactNode } from 'react'
import { Button, Form, Label, Radio, RadioGroup } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { ApiError, api } from '../api/client'
import { useMe, useUnlocked } from '../app/session'
import { PasswordPair } from '../auth/PasswordPair'
import { abierta, paquete, reunir } from '../export/exportar'
import { descargar, generarPdf } from '../pdf/generar'
import { formatDateTime } from '../ui/format'
import { Notice } from '../ui/forms'
import '../ui/ui.css'
import './org.css'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

type Tipo = 'paquete' | 'abierta'
interface Solicitud {
  uid: string
  tipo: Tipo
  solicito: string
  creada: string
  caduca: string
  aprobada: boolean
}

/** Exportar lo que uno puede leer (fase 12a): paquete Monali cifrado o copia abierta.
 * En multiusuario la aprueba otro admin antes de que salga nada (12b). */
export function Export() {
  const { t } = useTranslation()
  const client = useQueryClient()
  const me = useMe().data
  const unlocked = useUnlocked()
  const [tipo, setTipo] = useState<Tipo>('paquete')
  const [frase, setFrase] = useState<string | null>(null)
  const [avance, setAvance] = useState('')
  const [busy, setBusy] = useState(false)
  const [continuar, setContinuar] = useState<string | null>(null) // uid de una ya aprobada
  const onFrase = useCallback((v: string | null) => setFrase(v), [])
  const lista = useQuery({
    queryKey: ['exportaciones'],
    queryFn: () => api<{ mias: Solicitud[]; por_aprobar: Solicitud[] }>('/api/exportaciones'),
  })
  const pendientes = lista.data?.mias.filter((e) => !e.aprobada) ?? []
  const listas = lista.data?.mias.filter((e) => e.aprobada) ?? []
  const porAprobar = lista.data?.por_aprobar ?? []

  const aprobar = async (uid: string) => {
    try {
      await api(`/api/exportaciones/${uid}/aprobar`, { method: 'POST' })
      avisar(t('exportar.aprobada'))
    } catch (e) {
      avisarError(e instanceof ApiError && e.status === 0 ? mensajeError(e, t) : e instanceof ApiError && e.detail ? e.detail : t('exportar.error'))
    }
    await client.invalidateQueries({ queryKey: ['exportaciones'] })
  }

  const run = async () => {
    if (!me) return
    setBusy(true)
    try {
      let uid = continuar
      if (!uid) {
        const creada = await api<{ uid: string; aprobada: boolean }>('/api/exportaciones', { method: 'POST', body: { tipo } })
        if (!creada.aprobada) {
          avisar(t('exportar.pedida'))
          return
        }
        uid = creada.uid
      }
      setAvance(t('exportar.reuniendo'))
      const r = await reunir(client, uid, (n) => setAvance(t('exportar.progreso', { n })))
      const quien = { organizacion: me.organizacion?.nombre ?? '', nombre: me.nombre }
      const fecha = new Date().toISOString().slice(0, 10)
      if (tipo === 'paquete' && frase) {
        setAvance(t('exportar.cifrando'))
        const kdf = await api<{ ops: number; mem: number }>('/api/auth/kdf/nuevo')
        descargar(paquete(r, quien, frase, kdf), `${t('exportar.archivo.paquete')}-${fecha}.monali`)
      } else {
        setAvance(t('exportar.armando'))
        descargar(await abierta(r, quien, generarPdf), `${t('exportar.archivo.abierta')}-${fecha}.zip`)
      }
      avisar(r.sinLlave ? t('exportar.listoSinLlave', { n: r.sinLlave }) : t('exportar.listo'))
    } catch (e) {
      avisarError(e instanceof ApiError && e.status === 0 ? mensajeError(e, t) : e instanceof ApiError && e.detail ? e.detail : t('exportar.error'))
    } finally {
      setAvance('')
      setBusy(false)
      setContinuar(null)
      void client.invalidateQueries({ queryKey: ['exportaciones'] })
    }
  }

  const filas = (items: Solicitud[], accion: (e: Solicitud) => ReactNode) => (
    <table className="tabla">
      <thead>
        <tr>
          <th scope="col">{t('exportar.solicito')}</th>
          <th scope="col">{t('exportar.tipo')}</th>
          <th scope="col">{t('exportar.caduca')}</th>
          <th scope="col">
            <span className="sr-only">{t('exportar.accion')}</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {items.map((e) => (
          <tr key={e.uid}>
            <td>{e.solicito}</td>
            <td>{t(`exportar.${e.tipo}`)}</td>
            <td>{formatDateTime(e.caduca)}</td>
            <td>{accion(e)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )

  return (
    <section aria-labelledby="titulo-exportar">
      <div className="encabezado">
        <h1 id="titulo-exportar">{t('exportar.titulo')}</h1>
      </div>
      <p>{t('exportar.intro')}</p>
      {!unlocked && <Notice kind="error">{t('exportar.bloqueado')}</Notice>}
      <Form className="form" onSubmit={(e) => (e.preventDefault(), void run())}>
        <RadioGroup className="campo opciones" value={tipo} onChange={(v) => setTipo(v as Tipo)} isDisabled={!!continuar}>
          <Label className="etiqueta-campo">{t('exportar.tipo')}</Label>
          <Radio value="paquete" aria-describedby="ayuda-paquete">
            {t('exportar.paquete')}
          </Radio>
          <p id="ayuda-paquete" className="ayuda-opcion">
            {t('exportar.paqueteAyuda')}
          </p>
          <Radio value="abierta" aria-describedby="ayuda-abierta">
            {t('exportar.abierta')}
          </Radio>
          <p id="ayuda-abierta" className="ayuda-opcion">
            {t('exportar.abiertaAyuda')}
          </p>
        </RadioGroup>
        {tipo === 'paquete' ? (
          <>
            <p>{t('exportar.fraseAyuda')}</p>
            <PasswordPair userInputs={[me?.email ?? '', me?.nombre ?? '']} onChange={onFrase} />
          </>
        ) : (
          <Notice kind="error">{t('exportar.avisoSinCifrar')}</Notice>
        )}
        <Button type="submit" className="boton" isDisabled={busy || !unlocked || (tipo === 'paquete' && !frase)}>
          {continuar ? t('exportar.descargar') : t('exportar.empezar')}
        </Button>
      </Form>
      <div role="status" aria-live="polite">
        {avance && <p>{avance}</p>}
      </div>
      {listas.length + pendientes.length > 0 && (
        <>
          <h2>{t('exportar.mias')}</h2>
          {filas([...listas, ...pendientes], (e) =>
            e.aprobada ? (
              <Button className="boton" isDisabled={busy || !unlocked} onPress={() => (setTipo(e.tipo), setContinuar(e.uid))}>
                {t('exportar.continuar')}
              </Button>
            ) : (
              t('exportar.esperando')
            ),
          )}
        </>
      )}
      {porAprobar.length > 0 && (
        <>
          <h2>{t('exportar.porAprobar')}</h2>
          <p>{t('exportar.porAprobarAyuda')}</p>
          {filas(porAprobar, (e) => (
            <Button className="boton" onPress={() => void aprobar(e.uid)}>
              {t('exportar.aprobar')}
            </Button>
          ))}
        </>
      )}
    </section>
  )
}
