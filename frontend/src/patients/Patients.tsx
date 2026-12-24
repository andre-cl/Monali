import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query'
import { useDeferredValue, useState } from 'react'
import { Checkbox } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router'

import { api, ApiError } from '../api/client'
import { useMe, useSolo } from '../app/session'
import { PlusIcon } from '../app/icons'
import { formatDate } from '../ui/format'
import { Floating } from '../ui/Floating'
import { Field, MenuSelect, Notice, Skeleton } from '../ui/forms'
import { useReadOnly } from '../ui/readOnly'
import '../ui/ui.css'
import './Patients.css'
import { PatientForm, type PatientDraft } from './PatientForm'
import { fullName, type Patient } from './types'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

// Con miles de pacientes, el servidor solo manda la página que se pide (prueba de carga, 14d).
const TAMANOS = ['10', '25', '50', '100'] as const
const POR_PAGINA = 'monali.pacientes.porPagina'
type Columna = 'nombre' | 'ultima' | 'alta'

function savedSize(): string {
  try {
    const saved = localStorage.getItem(POR_PAGINA) ?? ''
    return (TAMANOS as readonly string[]).includes(saved) ? saved : '10'
  } catch {
    return '10'
  }
}

/** Números de página a mostrar: la primera, la última y las vecinas de la actual; null es «…». */
function pageNumbers(current: number, last: number): (number | null)[] {
  const shown = [...new Set([1, current - 1, current, current + 1, last])].filter((n) => n >= 1 && n <= last).sort((a, b) => a - b)
  return shown.flatMap((n, i) => (i > 0 && n - shown[i - 1] > 1 ? [null, n] : [n]))
}

export function Patients() {
  const { t } = useTranslation()
  const [q, setQ] = useState('')
  const [archived, setArchived] = useState(false)
  const [shared, setShared] = useState(false)
  const [orden, setOrden] = useState('nombre')
  const [size, setSize] = useState(savedSize)
  const [page, setPage] = useState(1)
  const role = useMe().data?.rol
  const solo = useSolo()
  const query = useDeferredValue(q.trim())
  // Otra búsqueda, filtro, orden o tamaño vuelve a la primera página.
  const [shownFor, setShownFor] = useState('')
  const filters = `${query}|${archived}|${shared}|${orden}|${size}`
  if (filters !== shownFor) {
    setShownFor(filters)
    setPage(1)
  }
  const list = useQuery({
    queryKey: ['pacientes', 'pagina', query, archived, shared, orden, size, page],
    queryFn: () =>
      api<{ total: number; pacientes: Patient[] }>(
        `/api/pacientes/pagina?q=${encodeURIComponent(query)}&archivados=${archived}${shared ? '&compartidos=true' : ''}&orden=${orden}&por_pagina=${size}&pagina=${page}`,
      ),
    placeholderData: keepPreviousData,
  })
  const rows = list.data?.pacientes
  const total = list.data?.total ?? 0
  const lastPage = Math.max(1, Math.ceil(total / Number(size)))
  const first = (page - 1) * Number(size)
  const readOnly = useReadOnly()
  const [adding, setAdding] = useState(false)

  const sortable = (column: Columna, label: string) => {
    const active = orden.replace('-', '') === column
    const desc = orden.startsWith('-')
    return (
      <th scope="col" aria-sort={active ? (desc ? 'descending' : 'ascending') : 'none'}>
        <button
          type="button"
          className="orden-columna"
          // En fechas, el primer clic pone lo más reciente arriba; en la activa, invierte.
          onClick={() => setOrden(active ? (desc ? column : `-${column}`) : column === 'nombre' ? column : `-${column}`)}
        >
          {label}
          <span aria-hidden="true" className={active ? 'triangulo activo' : 'triangulo'}>
            {active && desc ? '▼' : '▲'}
          </span>
        </button>
      </th>
    )
  }

  return (
    <section className="pantalla pantalla-pacientes" aria-labelledby="titulo">
      <div className="encabezado">
        <h1 id="titulo">{t('pacientes.titulo')}</h1>
        {!readOnly && (
          <>
            <button type="button" className="boton" onClick={() => setAdding(true)}>
              <PlusIcon />
              {t('pacientes.nuevo')}
            </button>
            <NewPatientDialog open={adding} onClose={() => setAdding(false)} />
          </>
        )}
      </div>
      <div className="filtros buscador" role="search">
        <Field label={t('pacientes.buscar')} type="search" value={q} onChange={setQ} autoComplete="off" />
        <Checkbox className="casilla" isSelected={archived} onChange={setArchived}>
          <span className="caja" aria-hidden="true">
            <svg viewBox="0 0 18 18">
              <polyline points="3 9.5 7.5 14 15 4.5" />
            </svg>
          </span>
          {t('pacientes.archivados')}
        </Checkbox>
        {(role === 'admin' || role === 'terapeuta') && !solo && (
          <Checkbox className="casilla" isSelected={shared} onChange={setShared}>
            <span className="caja" aria-hidden="true">
              <svg viewBox="0 0 18 18">
                <polyline points="3 9.5 7.5 14 15 4.5" />
              </svg>
            </span>
            {t('pacientes.compartidosConmigo')}
          </Checkbox>
        )}
        {rows && (
          <p className="buscador-cuenta" role="status">
            {total > rows.length
              ? t('pacientes.rango', { desde: first + 1, hasta: first + rows.length, count: total })
              : t('pacientes.cuenta', { count: total })}
          </p>
        )}
      </div>
      {list.isPending && <Skeleton />}
      {list.isError && <Notice kind="error">{t('app.error')}</Notice>}
      {rows && rows.length === 0 && <p>{query ? t('pacientes.sinResultados', { q: query }) : t('pacientes.vacio')}</p>}
      {rows && rows.length > 0 && (
        <div className="tabla-desplazable">
          <table className="tabla tabla-pacientes">
            <colgroup>
              <col className="col-nombre" />
              <col span={3} />
            </colgroup>
            <thead>
              <tr>
                {sortable('nombre', t('pacientes.nombre'))}
                <th scope="col">{t('pacientes.campos.telefono')}</th>
                {sortable('ultima', t('pacientes.ultima'))}
                {sortable('alta', t('pacientes.alta'))}
              </tr>
            </thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.id}>
                  <td>
                    <Link to={`/pacientes/${p.id}`}>{fullName(p)}</Link>
                    {p.ejemplo && <span className="etiqueta-estado">{t('recorrido.insignia')}</span>}
                  </td>
                  <td data-etiqueta={t('pacientes.campos.telefono')}>{p.telefono || '—'}</td>
                  <td data-etiqueta={t('pacientes.ultima')}>{formatDate(p.ultima_atencion)}</td>
                  <td data-etiqueta={t('pacientes.alta')}>{formatDate(p.alta)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {total > 0 && (
        <div className="paginacion">
          <MenuSelect
            label={t('pacientes.porPagina')}
            value={size}
            options={TAMANOS.map((n) => ({ id: n, label: n }))}
            onChange={(value) => {
              setSize(value)
              try {
                localStorage.setItem(POR_PAGINA, value)
              } catch {
                // sin almacenamiento (modo privado estricto): solo dura esta visita
              }
            }}
          />
          {lastPage > 1 && (
            <nav aria-label={t('pacientes.paginas')}>
              <button type="button" className="boton-secundario" disabled={page === 1} onClick={() => setPage(page - 1)}>
                {t('pacientes.anterior')}
              </button>
              {pageNumbers(page, lastPage).map((n, i) =>
                n === null ? (
                  <span key={`hueco-${i}`} aria-hidden="true">
                    …
                  </span>
                ) : (
                  <button
                    key={n}
                    type="button"
                    className="pagina"
                    aria-label={t('pacientes.pagina', { n })}
                    aria-current={n === page ? 'page' : undefined}
                    onClick={() => setPage(n)}
                  >
                    {n}
                  </button>
                ),
              )}
              <button type="button" className="boton-secundario" disabled={page === lastPage} onClick={() => setPage(page + 1)}>
                {t('pacientes.siguiente')}
              </button>
            </nav>
          )}
        </div>
      )}
    </section>
  )
}

type Match = Pick<Patient, 'id' | 'nombres' | 'apellidos' | 'fecha_nacimiento' | 'archivado'>

/** Alta de paciente en ventana flotante. Al crearlo, se cierra y lleva a su ficha. Si se parece a
 *  alguien que ya está (409 «duplicado»), lo avisa con enlace a su ficha y deja crear de todos modos. */
export function NewPatientDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const client = useQueryClient()
  const [dup, setDup] = useState<{ draft: PatientDraft; matches: Match[] } | null>(null)
  const close = () => (setDup(null), onClose())
  const create = async (draft: PatientDraft, forzar = false) => {
    const created = await api<Patient>('/api/pacientes', { method: 'POST', body: forzar ? { ...draft, forzar } : draft })
    void client.invalidateQueries({ queryKey: ['pacientes'] })
    avisar(t('mensajes.pacienteCreado'))
    close()
    navigate(`/pacientes/${created.id}`)
  }
  return (
    <Floating open={open} onClose={close} aria-labelledby="nuevo-paciente-titulo" className="nuevo-paciente">
      <h2 id="nuevo-paciente-titulo">{t('pacientes.nuevo')}</h2>
      {dup && (
        <div className="aviso-reintentar">
          <Notice kind="error">{t('pacientes.duplicado.texto')}</Notice>
          <ul>
            {dup.matches.map((m) => (
              <li key={m.id}>
                <Link to={`/pacientes/${m.id}`} onClick={close}>
                  {fullName(m)} · {formatDate(m.fecha_nacimiento)}
                  {m.archivado && ` · ${t('pacientes.duplicado.archivado')}`}
                </Link>
              </li>
            ))}
          </ul>
          <div className="acciones">
            <button type="button" className="boton" onClick={() => create(dup.draft, true).catch((e) => avisarError(mensajeError(e, t)))}>
              {t('pacientes.duplicado.crearIgual')}
            </button>
            <button type="button" className="boton-secundario" onClick={() => setDup(null)}>
              {t('pacientes.duplicado.corregir')}
            </button>
          </div>
        </div>
      )}
      <PatientForm
        submitLabel={t('pacientes.crear')}
        onSubmit={async (draft) => {
          try {
            await create(draft)
          } catch (e) {
            if (!(e instanceof ApiError && e.code === 'duplicado')) throw e
            setDup({ draft, matches: e.extra.coincidencias as Match[] })
          }
        }}
        onCancel={close}
      />
    </Floating>
  )
}
