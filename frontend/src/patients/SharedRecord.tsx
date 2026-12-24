import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useDeferredValue, useState } from 'react'
import { Button } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { api } from '../api/client'
import { Field } from '../ui/forms'
import { fullName, type Patient } from './types'

/** Expediente de pareja o familia (fase 12g): este paciente y los que se elijan comparten uno. */
export function SharedRecord({ patientId, pending, onOpen }: { patientId: number; pending: boolean; onOpen: (others: number[]) => void }) {
  const { t } = useTranslation()
  const [q, setQ] = useState('')
  const query = useDeferredValue(q.trim())
  // Los elegidos se guardan con su nombre: siguen a la vista aunque la búsqueda cambie.
  const [chosen, setChosen] = useState<Map<number, string>>(new Map())
  const results = useQuery({
    queryKey: ['pacientes', query, false],
    queryFn: () => api<Patient[]>(`/api/pacientes?q=${encodeURIComponent(query)}&archivados=false&limite=50`),
    placeholderData: keepPreviousData,
  })
  const toggle = (id: number, name: string) =>
    setChosen((prev) => {
      const next = new Map(prev)
      if (!next.delete(id)) next.set(id, name)
      return next
    })
  const others = (results.data ?? []).filter((p) => p.id !== patientId && !chosen.has(p.id))
  const box = (id: number, name: string, checked: boolean) => (
    <li key={id}>
      <label>
        <input type="checkbox" checked={checked} onChange={() => toggle(id, name)} /> {name}
      </label>
    </li>
  )

  return (
    <div className="confirmar-otro">
      <h2 id="compartido-titulo">{t('pacientes.compartido')}</h2>
      <p>{t('pacientes.compartidoTexto')}</p>
      <Field label={t('pacientes.compartidoBuscar')} value={q} onChange={setQ} />
      <ul className="lista-simple">
        {[...chosen].map(([id, name]) => box(id, name, true))}
        {others.map((p) => box(p.id, fullName(p), false))}
      </ul>
      <Button className="boton" isDisabled={chosen.size === 0 || pending} onPress={() => onOpen([...chosen.keys()])}>
        {t('pacientes.compartidoAbrir')}
      </Button>
    </div>
  )
}
