import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'

import { api } from '../api/client'
import { useMe } from '../app/session'
import { construirRecibo, nombreArchivo } from '../pdf/datos'
import { descargar, generarPdf } from '../pdf/generar'
import { Empty } from '../ui/forms'
import { formatMoney } from '../ui/format'
import { useReadOnly } from '../ui/readOnly'
import { METODOS, TIPOS, resumenPath, type PagoOut, type ReciboOut, type Resumen, type Tipo } from './pagos'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

// Quien puede ver pagos: el mismo rol que la agenda. Supervisor y auditor no.
const CON_PAGOS = ['admin', 'terapeuta', 'recepcionista']

/** Anticipos y pagos de una cita, su saldo y el recibo en PDF. */
export function PagosCita({ cita, cancelada, onRegistrar }: { cita: string; cancelada: boolean; onRegistrar?: () => void }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const readOnly = useReadOnly()
  const me = useMe()
  const sesion = me.data ?? null
  const puede = sesion?.rol != null && CON_PAGOS.includes(sesion.rol)
  const resumen = useQuery({
    queryKey: ['pagos', cita],
    queryFn: () => api<Resumen>(resumenPath(cita)),
    enabled: puede,
  })
  const [anulando, setAnulando] = useState<string | null>(null)

  if (!puede || !sesion) return null

  const run = async (accion: () => Promise<unknown>, hecho: string) => {
    try {
      await accion()
      avisar(hecho)
      await client.invalidateQueries({ queryKey: ['pagos', cita] })
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }

  const anular = (p: PagoOut) =>
    void run(async () => {
      await api(`/api/agenda/pagos/${p.uid}/anular`, { method: 'POST' })
      setAnulando(null)
    }, t('pagos.anulado'))

  const recibo = async (p: PagoOut) => {
    try {
      // Primero la bitácora (regla 5): si el servidor no la registra, no hay PDF.
      const datos: ReciboOut = await api(`/api/agenda/pagos/${p.uid}/recibo`, { method: 'POST' })
      const ahora = new Date().toISOString()
      const pdf = construirRecibo({
        organizacion: sesion.organizacion?.nombre ?? '',
        yo: { nombre: sesion.nombre, cedula: sesion.cedula },
        recibo: datos,
        ahora,
      })
      descargar(await generarPdf(pdf, sesion.organizacion?.logo), nombreArchivo('recibo', ahora))
    } catch {
      avisarError(t('pdf.error'))
    }
  }

  const moneda = resumen.data?.moneda ?? ''
  return (
    // Plegado: el estado y las acciones de la cita van primero. Se abre solo si queda saldo por cobrar.
    <details className="pagos" open={Number(resumen.data?.saldo) > 0}>
      <summary>{resumen.data ? t('pagos.conSaldo', { saldo: formatMoney(resumen.data.saldo, moneda) }) : t('pagos.titulo')}</summary>
      {resumen.data && (
        <dl className="ficha">
          <dt>{t('pagos.precio')}</dt>
          <dd>{formatMoney(resumen.data.precio, moneda)}</dd>
          <dt>{t('pagos.pagado')}</dt>
          <dd>{formatMoney(resumen.data.pagado, moneda)}</dd>
          <dt>{t('pagos.saldo')}</dt>
          <dd>{formatMoney(resumen.data.saldo, moneda)}</dd>
        </dl>
      )}
      {resumen.data?.pagos.length === 0 && <Empty>{t('pagos.sinPagos')}</Empty>}
      {resumen.data?.pagos.map((p) => (
        <div key={p.uid} className="pago-fila">
          <p>
            {t('pagos.numero', { numero: p.numero })} · {t(`pagos.tipos.${p.tipo}`)} · {formatMoney(p.monto, moneda)} ·{' '}
            {t(`pagos.metodos.${p.metodo}`)}
            {p.anulado && ` · ${t('pagos.anuladoEtiqueta')}`}
          </p>
          <div className="acciones">
            <button type="button" className="boton-secundario" onClick={() => void recibo(p)}>
              {t('pagos.recibo')}
            </button>
            {!p.anulado && sesion.rol === 'admin' && !readOnly && (
              <button type="button" className="boton-secundario" onClick={() => setAnulando(p.uid)}>
                {t('pagos.anular')}
              </button>
            )}
          </div>
          {anulando === p.uid && (
            <div className="acciones">
              <span role="alert">{t('pagos.anularConfirmar')}</span>
              <button type="button" className="boton-peligro" onClick={() => anular(p)}>
                {t('pagos.siAnular')}
              </button>
              <button type="button" className="boton-secundario" onClick={() => setAnulando(null)}>
                {t('app.cancelar')}
              </button>
            </div>
          )}
        </div>
      ))}
      {!readOnly && !cancelada && onRegistrar && (
        <button type="button" className="boton-secundario" onClick={onRegistrar}>
          {t('pagos.registrar')}
        </button>
      )}
    </details>
  )
}

/** Vista de cobro del panel de la cita: el saldo y el formulario, nada más. */
export function FormPago({ cita, onDone }: { cita: string; onDone: () => void }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const resumen = useQuery({ queryKey: ['pagos', cita], queryFn: () => api<Resumen>(resumenPath(cita)) })
  const [monto, setMonto] = useState('')
  const [tipo, setTipo] = useState<Tipo>('anticipo')
  const [metodo, setMetodo] = useState<string>('efectivo')

  const registrar = async (e: FormEvent) => {
    e.preventDefault()
    try {
      await api(resumenPath(cita), { method: 'POST', body: { monto, tipo, metodo } })
      avisar(t('pagos.registrado'))
      await client.invalidateQueries({ queryKey: ['pagos', cita] })
      onDone()
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }

  return (
    <>
      {resumen.data && (
        <dl className="ficha">
          <dt>{t('pagos.saldo')}</dt>
          <dd>{formatMoney(resumen.data.saldo, resumen.data.moneda)}</dd>
        </dl>
      )}
      <form className="form" onSubmit={(e) => void registrar(e)}>
        <div className="campo">
          <label htmlFor="pago-monto">{t('pagos.monto')}</label>
          <input id="pago-monto" autoFocus inputMode="decimal" required value={monto} onChange={(e) => setMonto(e.target.value)} />
        </div>
        <div className="campo">
          <label htmlFor="pago-tipo">{t('pagos.tipo')}</label>
          <select id="pago-tipo" value={tipo} onChange={(e) => setTipo(e.target.value as Tipo)}>
            {TIPOS.map((v) => (
              <option key={v} value={v}>
                {t(`pagos.tipos.${v}`)}
              </option>
            ))}
          </select>
        </div>
        <div className="campo">
          <label htmlFor="pago-metodo">{t('pagos.metodo')}</label>
          <select id="pago-metodo" value={metodo} onChange={(e) => setMetodo(e.target.value)}>
            {METODOS.map((v) => (
              <option key={v} value={v}>
                {t(`pagos.metodos.${v}`)}
              </option>
            ))}
          </select>
        </div>
        <div className="acciones">
          <button type="submit" className="boton">
            {t('pagos.registrar')}
          </button>
          <button type="button" className="boton-secundario" onClick={onDone}>
            {t('pagos.volver')}
          </button>
        </div>
      </form>
    </>
  )
}
