import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Checkbox } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

import { api } from '../api/client'
import { canEditTemplates } from '../app/nav'
import { useMe } from '../app/session'
import { useLabel } from '../notes/label'
import { Empty, Skeleton } from '../ui/forms'
import { useReadOnly } from '../ui/readOnly'
import { testsQuery, type TestOut } from './types'
import './assessments.css'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

/** Interruptores de pruebas y de la aplicación remota: de toda la organización (admin) o solo míos. */
export function AssessmentSwitches({ scope }: { scope: 'org' | 'mio' }) {
  const { t } = useTranslation()
  const label = useLabel()
  const client = useQueryClient()
  const tests = useQuery(testsQuery)
  const url = scope === 'org' ? '/api/org' : '/api/pruebas/mis-interruptores'
  const off = useQuery({
    queryKey: ['interruptores', scope],
    queryFn: () =>
      api<{ pruebas_desactivadas?: string[]; desactivadas?: string[] }>(url).then((d) => d.pruebas_desactivadas ?? d.desactivadas ?? []),
  })
  if (!tests.data || !off.data) return <Skeleton />
  const disabled = off.data

  const toggle = async (key: string, on: boolean) => {
    const next = on ? disabled.filter((k) => k !== key) : [...disabled, key]
    try {
      await api(url, scope === 'org' ? { method: 'PATCH', body: { pruebas_desactivadas: next } } : { method: 'PUT', body: { desactivadas: next } })
      avisar(t('mensajes.cambiosGuardados'))
    } catch (e) {
      avisarError(mensajeError(e, t))
    } finally {
      await client.invalidateQueries({ queryKey: ['interruptores'] })
      await client.invalidateQueries({ queryKey: ['pruebas'] })
    }
  }

  const items = [...tests.data.map((x) => ({ key: x.clave, name: label(x.nombre) })), { key: 'remota', name: t('pruebas.aplicacionRemota') }, { key: 'consentimiento_remoto', name: t('expediente.consentimientos.porLink') }]
  return (
    <fieldset className="interruptores">
      <legend>{t(scope === 'org' ? 'pruebas.interruptoresOrg' : 'pruebas.interruptoresMios')}</legend>
      {items.map(({ key, name }) => (
        <label key={key} className="casilla-simple">
          <input type="checkbox" checked={!disabled.includes(key)} onChange={(e) => void toggle(key, e.target.checked)} />
          {name}
        </label>
      ))}
    </fieldset>
  )
}

/** Sección Configuración → Pruebas: las incluidas y las propias (fase 8d) y, para el admin, qué
 * pruebas y funciones están activas en la organización. */
export function AssessmentSettings() {
  const { t } = useTranslation()
  const label = useLabel()
  const me = useMe()
  const readOnly = useReadOnly()
  const [archived, setArchived] = useState(false)
  const list = useQuery({ queryKey: ['pruebas', archived], queryFn: () => api<TestOut[]>(`/api/pruebas?archivadas=${archived}`) })
  return (
    <section aria-labelledby="titulo-pruebas">
      <h1 id="titulo-pruebas">{t('pruebas.titulo')}</h1>
      <p className="detalle">{t('pruebas.intro')}</p>
      <div className="filtros">
        <Checkbox className="casilla" isSelected={archived} onChange={setArchived}>
          <span className="caja" aria-hidden="true">
            <svg viewBox="0 0 18 18">
              <polyline points="3 9.5 7.5 14 15 4.5" />
            </svg>
          </span>
          {t('pruebas.archivadas')}
        </Checkbox>
      </div>
      {list.isPending && <Skeleton />}
      {list.data?.length === 0 && <Empty>{t('pruebas.vacio')}</Empty>}
      {list.data && list.data.length > 0 && (
        <div className="tabla-desplazable" role="region" aria-label={t('pruebas.titulo')} tabIndex={0}>
          <table className="tabla">
            <thead>
              <tr>
                <th scope="col">{t('plantillas.nombre')}</th>
                <th scope="col">{t('plantillas.origen')}</th>
                <th scope="col">{t('plantillas.version')}</th>
              </tr>
            </thead>
            <tbody>
              {list.data.map((p) => (
                <tr key={p.id}>
                  <td>
                    <Link to={`/pruebas/${p.id}`}>{label(p.nombre)}</Link>
                  </td>
                  <td>{p.incluida ? t('plantillas.incluida') : t('plantillas.propia')}</td>
                  <td>{p.version}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {canEditTemplates(me.data?.rol) && !readOnly && (
        <div className="acciones pie-lista">
          <Link className="boton" to="/pruebas/nueva">
            {t('pruebas.nueva')}
          </Link>
        </div>
      )}
      {me.data?.rol === 'admin' && (
        <>
          <p className="detalle">{t('pruebas.configuracionTexto')}</p>
          <AssessmentSwitches scope="org" />
        </>
      )}
    </section>
  )
}
