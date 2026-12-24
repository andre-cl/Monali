import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

import { api } from '../../api/client'
import { formatDate } from '../../ui/format'
import { Empty, Notice, Skeleton } from '../../ui/forms'
import '../../ui/ui.css'
import './record.css'
import { usePatientNames } from '../useRecord'

interface SharedCase {
  uid: string
  responsable: number
  responsable_nombre: string
  pacientes: number[]
  creado: string
  notas: number
  propio: boolean
}

/** Casos compartidos (fase 12g): los expedientes de otros con los que tengo llave. El supervisor
 * no ve la capa A, así que cada caso se reconoce por su responsable y su fecha. */
export function SharedCases() {
  const { t } = useTranslation()
  const list = useQuery({ queryKey: ['expedientes', 'compartidos'], queryFn: () => api<SharedCase[]>('/api/expedientes') })
  const shared = list.data?.filter((r) => !r.propio) ?? []

  return (
    <section className="panel" aria-labelledby="titulo">
      <h1 id="titulo">{t('compartidos.titulo')}</h1>
      <p>{t('compartidos.intro')}</p>
      {list.isPending && <Skeleton />}
      {list.isError && <Notice kind="error">{t('app.error')}</Notice>}
      {list.isSuccess && shared.length === 0 && <Empty>{t('compartidos.vacio')}</Empty>}
      <ul className="lista-simple">
        {shared.map((r) => (
          <Row key={r.uid} item={r} />
        ))}
      </ul>
    </section>
  )
}

function Row({ item }: { item: SharedCase }) {
  const { t } = useTranslation()
  const names = usePatientNames(item.pacientes) // [] para el supervisor: no pide la capa A
  return (
    <li>
      <Link to={`/expedientes/${item.uid}`}>{names.length ? names.join(', ') : t('compartidos.caso', { fecha: formatDate(item.creado) })}</Link>
      <span className="detalle">
        {[
          t('compartidos.responsable', { nombre: item.responsable_nombre || `#${item.responsable}` }),
          t('compartidos.pacientes', { count: item.pacientes.length }),
          t('pacientes.notas', { count: item.notas }),
        ].join(' · ')}
      </span>
    </li>
  )
}
