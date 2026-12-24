import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

import { useOrg } from '../agenda/data'
import { api } from '../api/client'
import { canSeePatients } from '../app/nav'
import { useMe } from '../app/session'
import { formatDateTime } from '../ui/format'
import { DateInput, Empty, LoadError, MenuSelect, Skeleton } from '../ui/forms'
import '../ui/ui.css'
import { splitAuditData } from './auditData'
import './org.css'

interface AuditEvent {
  id: number
  created_at: string
  actor_id: number | null
  action: string
  object_type: string
  object_id: string
  ip: string | null
  data: Record<string, unknown>
}

const PAGE = 50
const NO_FILTERS = { actor: '', accion: '', desde: '', hasta: '' }

const split = (e: AuditEvent) => splitAuditData(e.data)

/** Lo legible a la vista; hashes, identificadores e IP en un desplegable para quien audita a fondo. */
function Detail({ shown, technical }: { shown: string; technical: string }) {
  const { t } = useTranslation()
  if (!shown && !technical) return <span>—</span>
  return (
    <span>
      {shown}
      {technical && (
        <details className="tecnicos">
          <summary>{t('bitacora.tecnicos')}</summary>
          <span className="detalle">{technical}</span>
        </details>
      )}
    </span>
  )
}

/** La bitácora: quién hizo qué y cuándo. Nunca trae datos clínicos (el servidor no los anota). */
export function AuditLog() {
  const { t } = useTranslation()
  const [page, setPage] = useState(0)
  const [filters, setFilters] = useState(NO_FILTERS)
  const filtered = Object.values(filters).some(Boolean)
  const filter = (k: keyof typeof NO_FILTERS) => (v: string) => {
    setFilters({ ...filters, [k]: v })
    setPage(0)
  }
  const query = new URLSearchParams({ limit: String(PAGE), offset: String(page * PAGE) })
  for (const [k, v] of Object.entries(filters)) if (v) query.set(k, v)
  const tz = useOrg().data?.zona_horaria
  const patientLinks = canSeePatients(useMe().data?.rol)
  const events = useQuery({
    queryKey: ['bitacora', page, filters],
    queryFn: () => api<AuditEvent[]>(`/api/bitacora?${query}`),
    placeholderData: keepPreviousData,
  })
  const members = useQuery({ queryKey: ['miembros'], queryFn: () => api<{ usuario: number; nombre: string; email: string }[]>('/api/org/miembros') })
  const kinds = Object.entries(t('bitacora.categorias', { returnObjects: true }) as Record<string, string>)
    .map(([id, label]) => ({ id, label }))
    .sort((a, b) => a.label.localeCompare(b.label))
  // "scheduling.AppointmentSeries" → "Serie de citas"; un tipo sin traducción se muestra tal cual.
  const objectName = (type: string) => {
    const model = type.split('.').pop() ?? type
    return t(`bitacora.objetos.${model}`, { defaultValue: model })
  }
  const who = new Map(members.data?.map((m) => [m.usuario, m.nombre || m.email]))
  const person = (id: number | null) => (id === null ? t('bitacora.sistema') : (who.get(id) ?? `#${id}`))
  const value = (k: string, v: unknown) =>
    typeof v === 'boolean'
      ? t(v ? 'bitacora.si' : 'bitacora.no')
      : (k === 'usuario' || k === 'terapeuta') && typeof v === 'number'
        ? person(v)
        : Array.isArray(v)
          ? v.join(', ')
          : typeof v === 'object' && v !== null
            ? JSON.stringify(v)
            : String(v)
  const line = (entries: [string, unknown][]) =>
    entries.map(([k, v]) => `${t(`bitacora.datos.${k}`, { defaultValue: k })}: ${value(k, v)}`).join(' · ')

  return (
    <section aria-labelledby="titulo-bitacora">
      <div className="encabezado">
        <h1 id="titulo-bitacora">{t('bitacora.titulo')}</h1>
      </div>
      <p className="detalle">{t('bitacora.intro')}</p>
      <div className="filtros bitacora-filtros" role="group" aria-label={t('bitacora.filtros.titulo')}>
        <MenuSelect
          label={t('bitacora.filtros.persona')}
          value={filters.actor || '*'}
          options={[{ id: '*', label: t('bitacora.filtros.todas') }, ...(members.data ?? []).map((m) => ({ id: String(m.usuario), label: m.nombre || m.email }))]}
          onChange={(v) => filter('actor')(v === '*' ? '' : v)}
        />
        <MenuSelect
          label={t('bitacora.filtros.tipo')}
          value={filters.accion || '*'}
          options={[{ id: '*', label: t('bitacora.filtros.todos') }, ...kinds]}
          onChange={(v) => filter('accion')(v === '*' ? '' : v)}
        />
        <DateInput label={t('bitacora.filtros.desde')} value={filters.desde} onChange={filter('desde')} />
        <DateInput label={t('bitacora.filtros.hasta')} value={filters.hasta} onChange={filter('hasta')} />
        {filtered && (
          <button type="button" className="boton-secundario" onClick={() => (setFilters(NO_FILTERS), setPage(0))}>
            {t('bitacora.filtros.quitar')}
          </button>
        )}
      </div>
      {events.isPending && <Skeleton />}
      {events.isError && <LoadError error={events.error} onRetry={() => events.refetch()} />}
      {events.data && events.data.length === 0 && <Empty>{t(filtered ? 'bitacora.filtros.vacio' : 'bitacora.vacio')}</Empty>}
      {events.data && events.data.length > 0 && (
        <table className="tabla tabla-apilable bitacora">
          <thead>
            <tr>
              <th scope="col">{t('bitacora.cuando')}</th>
              <th scope="col">{t('bitacora.quien')}</th>
              <th scope="col">{t('bitacora.accion')}</th>
              <th scope="col">{t('bitacora.objeto')}</th>
              <th scope="col">{t('bitacora.detalle')}</th>
            </tr>
          </thead>
          <tbody>
            {events.data.map((e) => (
              <tr key={e.id}>
                <td data-etiqueta={t('bitacora.cuando')}>{formatDateTime(e.created_at, tz)}</td>
                <td data-etiqueta={t('bitacora.quien')}>{person(e.actor_id)}</td>
                <td data-etiqueta={t('bitacora.accion')}>{t(`bitacora.acciones.${e.action}`, { defaultValue: e.action })}</td>
                <td data-etiqueta={t('bitacora.objeto')}>
                  {!e.object_type ? (
                    '—'
                  ) : e.object_type === 'patients.Patient' && patientLinks ? (
                    // Solo el ID: el nombre no entra a la bitácora (decisión de privacidad, fase 15e).
                    <Link to={`/pacientes/${e.object_id}`} aria-label={t('bitacora.filtros.abrir', { id: e.object_id })}>
                      {`${objectName(e.object_type)} ${e.object_id}`}
                    </Link>
                  ) : (
                    `${objectName(e.object_type)} ${e.object_id}`
                  )}
                </td>
                <td className="datos" data-etiqueta={t('bitacora.detalle')}>
                  <Detail shown={line(split(e).shown)} technical={[line(split(e).technical), e.ip ? `IP: ${e.ip}` : ''].filter(Boolean).join(' · ')} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="acciones paginas">
        <button type="button" className="boton-secundario" disabled={page === 0} onClick={() => setPage(page - 1)}>
          {t('bitacora.recientes')}
        </button>
        <button type="button" className="boton-secundario" disabled={(events.data?.length ?? 0) < PAGE} onClick={() => setPage(page + 1)}>
          {t('bitacora.anteriores')}
        </button>
      </div>
    </section>
  )
}
