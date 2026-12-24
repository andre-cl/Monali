import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'

import { roomNames, useLocations, useTherapists } from '../agenda/data'
import { api } from '../api/client'
import { useMe } from '../app/session'
import { formatDate, formatMoney } from '../ui/format'
import { DateInput, Empty, LoadError, Skeleton } from '../ui/forms'
import { useReadOnly } from '../ui/readOnly'
import '../ui/ui.css'
import { CATEGORIAS, type Categoria, type GastoIn, type GastoOut, type GastosOut } from './finanzas'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

// Los mismos roles que finanzas.ver y finanzas.gastos en la matriz del backend.
const VEN = ['admin', 'terapeuta', 'auditor']
const REGISTRAN = ['admin', 'terapeuta']

const hoy = () => new Date().toLocaleDateString('en-CA')
const NUEVO = (): GastoIn => ({
  concepto: '',
  categoria: 'renta',
  monto: '',
  fecha: hoy(),
  terapeuta: null,
  sala: null,
  mensual: false,
  hasta: null,
})

/** Gastos del consultorio en [desde, hasta) (fase 11d); el resumen lo dan los widgets de Estadísticas. */
export function Gastos({ desde, hasta }: { desde: string; hasta: string }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const readOnly = useReadOnly()
  const rol = useMe().data?.rol ?? null
  const puede = rol !== null && VEN.includes(rol)
  const registra = rol !== null && REGISTRAN.includes(rol) && !readOnly
  const periodo = `desde=${desde}&hasta=${hasta}`
  const gastos = useQuery({
    queryKey: ['gastos', desde, hasta],
    queryFn: () => api<GastosOut>(`/api/finanzas/gastos?${periodo}`),
    enabled: puede,
    placeholderData: keepPreviousData,
  })
  // null = sin formulario; uid '' = gasto nuevo.
  const [editando, setEditando] = useState<GastoOut | null>(null)
  const [borrando, setBorrando] = useState<string | null>(null)

  if (rol === null) return null
  if (!puede) return <p>{t('finanzas.sinPermiso')}</p>

  const run = async (accion: () => Promise<unknown>, hecho: string) => {
    try {
      await accion()
      avisar(hecho)
      await Promise.all([client.invalidateQueries({ queryKey: ['gastos'] }), client.invalidateQueries({ queryKey: ['resumen'] })])
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }

  const guardar = (cambios: Partial<GastoIn>) =>
    void run(async () => {
      if (!editando?.uid) await api('/api/finanzas/gastos', { method: 'POST', body: cambios })
      else if (Object.keys(cambios).length)
        await api(`/api/finanzas/gastos/${editando.uid}`, {
          method: 'PATCH',
          body: cambios,
        })
      setEditando(null)
    }, t('finanzas.guardado'))

  const borrar = (uid: string) =>
    void run(async () => {
      await api(`/api/finanzas/gastos/${uid}`, { method: 'DELETE' })
      setBorrando(null)
    }, t('finanzas.borrado'))

  const moneda = gastos.data?.moneda ?? ''
  const dinero = (v: string | null | undefined) => formatMoney(v, moneda)

  return (
    <section aria-labelledby="titulo-gastos">
      <div className="encabezado">
        <h2 id="titulo-gastos">{t('finanzas.gastosDelPeriodo')}</h2>
        {registra && !editando && (
          <button type="button" className="boton-secundario" onClick={() => setEditando({ uid: '', ...NUEVO() })}>
            {t('finanzas.nuevo')}
          </button>
        )}
      </div>
      {editando && (
        <FormGasto key={editando.uid} inicial={editando} admin={rol === 'admin'} onGuardar={guardar} onCancelar={() => setEditando(null)} />
      )}
      {gastos.isPending && <Skeleton />}
      {gastos.isError && <LoadError error={gastos.error} onRetry={() => void gastos.refetch()} />}
      {gastos.data?.gastos.length === 0 && <Empty>{t('finanzas.sinGastos')}</Empty>}
      {gastos.data && gastos.data.gastos.length > 0 && (
        <table className="tabla tabla-apilable">
          <thead>
            <tr>
              <th scope="col">{t('finanzas.fecha')}</th>
              <th scope="col">{t('finanzas.concepto')}</th>
              <th scope="col">{t('finanzas.categoria')}</th>
              <th scope="col">{t('finanzas.monto')}</th>
              <th scope="col">{t('finanzas.repite')}</th>
              {registra && <th scope="col">{t('finanzas.acciones')}</th>}
            </tr>
          </thead>
          <tbody>
            {gastos.data.gastos.map((g) => (
              <tr key={g.uid}>
                <td data-etiqueta={t('finanzas.fecha')}>{formatDate(g.fecha)}</td>
                <td data-etiqueta={t('finanzas.concepto')}>{g.concepto}</td>
                <td data-etiqueta={t('finanzas.categoria')}>{t(`finanzas.categorias.${g.categoria}`)}</td>
                <td data-etiqueta={t('finanzas.monto')}>{dinero(g.monto)}</td>
                <td data-etiqueta={t('finanzas.repite')}>
                  {!g.mensual
                    ? '—'
                    : g.hasta
                      ? t('finanzas.mensualHasta', {
                          fecha: formatDate(g.hasta),
                        })
                      : t('finanzas.mensualSinFin')}
                </td>
                {registra && (
                  <td data-etiqueta={t('finanzas.acciones')}>
                    {borrando === g.uid ? (
                      <div className="acciones">
                        <span role="alert">{t('finanzas.borrarConfirmar')}</span>
                        <button type="button" className="boton-peligro" onClick={() => borrar(g.uid)}>
                          {t('finanzas.siBorrar')}
                        </button>
                        <button type="button" className="boton-secundario" onClick={() => setBorrando(null)}>
                          {t('app.cancelar')}
                        </button>
                      </div>
                    ) : (
                      <div className="acciones">
                        <button
                          type="button"
                          className="boton-secundario"
                          aria-label={t('finanzas.editarDe', {
                            concepto: g.concepto,
                          })}
                          onClick={() => setEditando(g)}
                        >
                          {t('finanzas.editar')}
                        </button>
                        <button
                          type="button"
                          className="boton-secundario"
                          aria-label={t('finanzas.borrarDe', {
                            concepto: g.concepto,
                          })}
                          onClick={() => setBorrando(g.uid)}
                        >
                          {t('finanzas.borrar')}
                        </button>
                      </div>
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

interface FormProps {
  inicial: GastoOut
  admin: boolean
  onGuardar: (cambios: Partial<GastoIn>) => void
  onCancelar: () => void
}

/** Alta o edición. Al editar solo se mandan los campos que cambiaron. */
function FormGasto({ inicial, admin, onGuardar, onCancelar }: FormProps) {
  const { t } = useTranslation()
  const { uid, ...antes } = inicial
  const [g, setG] = useState<GastoIn>(antes)
  const set = <K extends keyof GastoIn>(k: K, v: GastoIn[K]) => setG((prev) => ({ ...prev, [k]: v }))

  const enviar = (e: FormEvent) => {
    e.preventDefault()
    const todo: GastoIn = { ...g, hasta: g.mensual ? g.hasta : null }
    const cambios = uid ? Object.fromEntries(Object.entries(todo).filter(([k, v]) => antes[k as keyof GastoIn] !== v)) : todo
    onGuardar(cambios)
  }

  return (
    <form className="form" onSubmit={enviar} aria-label={t(uid ? 'finanzas.editarGasto' : 'finanzas.nuevo')}>
      <div className="rejilla-campos">
        <div className="campo">
          <label htmlFor="gasto-concepto">{t('finanzas.concepto')}</label>
          <input id="gasto-concepto" required maxLength={200} value={g.concepto} onChange={(e) => set('concepto', e.target.value)} />
        </div>
        <div className="campo">
          <label htmlFor="gasto-categoria">{t('finanzas.categoria')}</label>
          <select id="gasto-categoria" value={g.categoria} onChange={(e) => set('categoria', e.target.value as Categoria)}>
            {CATEGORIAS.map((c) => (
              <option key={c} value={c}>
                {t(`finanzas.categorias.${c}`)}
              </option>
            ))}
          </select>
        </div>
        <div className="campo">
          <label htmlFor="gasto-monto">{t('finanzas.monto')}</label>
          <input id="gasto-monto" inputMode="decimal" required value={g.monto} onChange={(e) => set('monto', e.target.value)} />
        </div>
        <DateInput label={t('finanzas.fecha')} value={g.fecha} onChange={(v) => set('fecha', v)} isRequired />
        {admin && <Asignacion g={g} set={set} />}
      </div>
      <label className="casilla-simple">
        <input type="checkbox" checked={g.mensual} onChange={(e) => set('mensual', e.target.checked)} />
        {t('finanzas.mensual')}
      </label>
      {g.mensual && <DateInput label={t('finanzas.hasta')} value={g.hasta ?? ''} onChange={(v) => set('hasta', v || null)} />}
      <div className="acciones">
        <button type="submit" className="boton">
          {t('finanzas.guardar')}
        </button>
        <button type="button" className="boton-secundario" onClick={onCancelar}>
          {t('app.cancelar')}
        </button>
      </div>
    </form>
  )
}

/** Sala y terapeuta del gasto: solo el admin los elige (el terapeuta registra todo a su nombre). */
function Asignacion({ g, set }: { g: GastoIn; set: <K extends keyof GastoIn>(k: K, v: GastoIn[K]) => void }) {
  const { t } = useTranslation()
  const salas = roomNames(useLocations().data)
  const terapeutas = useTherapists().data ?? []
  const num = (v: string) => (v ? Number(v) : null)
  return (
    <>
      <div className="campo">
        <label htmlFor="gasto-sala">{t('finanzas.sala')}</label>
        <select id="gasto-sala" value={g.sala ?? ''} onChange={(e) => set('sala', num(e.target.value))}>
          <option value="">{t('finanzas.ninguna')}</option>
          {[...salas].map(([id, nombre]) => (
            <option key={id} value={id}>
              {nombre}
            </option>
          ))}
        </select>
      </div>
      <div className="campo">
        <label htmlFor="gasto-terapeuta">{t('finanzas.terapeuta')}</label>
        <select id="gasto-terapeuta" value={g.terapeuta ?? ''} onChange={(e) => set('terapeuta', num(e.target.value))}>
          <option value="">{t('finanzas.todoElConsultorio')}</option>
          {terapeutas.map((p) => (
            <option key={p.id} value={p.id}>
              {p.nombre}
            </option>
          ))}
        </select>
      </div>
    </>
  )
}
