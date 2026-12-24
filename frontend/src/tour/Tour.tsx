import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { Button, Dialog, Heading, Popover } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { useLocation, useNavigate } from 'react-router'

import { ApiError, api } from '../api/client'
import type { Role } from '../app/nav'
import { useMe } from '../app/session'
import type { Patient } from '../patients/types'

import './tour.css'

/** Cada globo se posa sobre un elemento con data-tour="<ancla>"; `ruta` lleva ahí antes. */
const STEPS: readonly { ancla: string; texto: string; ruta?: (example: number) => string }[] = [
  { ancla: 'dia', texto: 'recorrido.dia', ruta: () => '/' },
  { ancla: 'pacientes', texto: 'recorrido.pacientes', ruta: () => '/pacientes' },
  { ancla: 'expedientes', texto: 'recorrido.expediente', ruta: (id) => `/pacientes/${id}` },
  // Sin ruta: espera en el expediente que la persona abrió para practicar la nota.
  { ancla: 'nueva-nota', texto: 'recorrido.nota' },
  { ancla: 'agenda', texto: 'recorrido.agenda', ruta: () => '/agenda' },
  { ancla: 'ajustes', texto: 'recorrido.ajustes' },
  { ancla: 'dia', texto: 'recorrido.fin', ruta: () => '/' },
]
const CARE: readonly Role[] = ['admin', 'terapeuta', 'recepcionista']
const DISMISSED = 'monali.recorrido.descartado' // por navegador: solo evita volver a ofrecerlo
const STEP = 'monali.recorrido.paso'

function read(storage: () => Storage, key: string): string | null {
  try {
    return storage().getItem(key)
  } catch {
    return null // navegación privada o almacenamiento bloqueado
  }
}

function write(storage: () => Storage, key: string, value: string | null): void {
  try {
    if (value === null) storage().removeItem(key)
    else storage().setItem(key, value)
  } catch {
    // sin almacenamiento el recorrido funciona igual; solo no se recuerda
  }
}

const shown = (el: Element | null) => (el && el.getClientRects().length > 0 ? (el as HTMLElement) : null)

/** El ancla visible. Si no aparece (menú plegado en el celular), el botón del menú o el contenido. */
function useAnchor(name: string, page: string): HTMLElement | null {
  const key = `${name}|${page}`
  // Con la clave, un ancla de la página anterior no se usa mientras se busca la nueva.
  const [found, setFound] = useState<{ key: string; el: HTMLElement } | null>(null)
  useEffect(() => {
    let frame = 0
    let tries = 0
    const find = () => {
      const target = document.querySelector<HTMLElement>(`[data-tour="${name}"]`)
      const fallback = () => shown(document.querySelector('.menu-boton')) ?? target ?? document.getElementById('contenido')
      const pick = shown(target) ?? (++tries > 30 ? fallback() : null)
      if (pick) setFound({ key, el: pick })
      else frame = requestAnimationFrame(find)
    }
    frame = requestAnimationFrame(find)
    return () => cancelAnimationFrame(frame)
  }, [name, key])
  return found?.key === key ? found.el : null
}

/**
 * Recorrido guiado con un Paciente de ejemplo sintético. El servidor decide si está activo
 * (existe un paciente con `ejemplo`); terminarlo borra el ejemplo con todo lo que se hizo con él.
 */
export function Tour({ role }: { role: Role }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const care = CARE.includes(role)
  // Se pide solo el ejemplo (puede existir junto a pacientes reales si se relanzó) y, para
  // ofrecerlo, si hay alguno. Pedir la lista completa descifraba a todos en cada carga (14d).
  const examples = useQuery({
    queryKey: ['pacientes', 'recorrido', 'ejemplo'],
    queryFn: () => api<Patient[]>('/api/pacientes?ejemplo=true&limite=1'),
    enabled: care,
  })
  const [dismissed, setDismissed] = useState(() => read(() => localStorage, DISMISSED) === '1')
  const anyPatient = useQuery({
    queryKey: ['pacientes', 'recorrido', 'alguno'],
    queryFn: () => api<Patient[]>('/api/pacientes?limite=1'),
    enabled: care && !dismissed,
  })
  const [step, setStep] = useState(() => Number(read(() => sessionStorage, STEP) ?? 0) || 0)
  const example = examples.data?.[0]
  const offer = care && !dismissed && examples.data?.length === 0 && anyPatient.data?.length === 0 && pathname === '/'
  const current = STEPS[Math.min(step, STEPS.length - 1)]
  const anchor = useAnchor(offer ? 'dia' : current.ancla, pathname)
  const triggerRef = useMemo(() => ({ current: anchor }), [anchor])

  const refresh = () => client.invalidateQueries({ queryKey: ['pacientes'] })
  const start = useMutation({
    mutationFn: () => api('/api/pacientes/ejemplo', { method: 'POST' }),
    onSuccess: () => (go(0), refresh()),
  })
  const finish = useMutation({
    mutationFn: () => api('/api/pacientes/ejemplo', { method: 'DELETE' }),
    onSuccess: () => {
      write(() => sessionStorage, STEP, null)
      setStep(0) // si se relanza desde Preferencias, empieza en el paso 1
      dismiss() // sin pacientes reales se volvería a ofrecer
      void refresh()
      navigate('/')
    },
  })

  const dismiss = () => {
    write(() => localStorage, DISMISSED, '1')
    setDismissed(true)
  }
  const go = (next: number) => {
    write(() => sessionStorage, STEP, String(next))
    setStep(next)
    const route = STEPS[next].ruta?.(example?.id ?? 0)
    if (route && example && route !== pathname) navigate(route)
  }

  if (!anchor || (!offer && !example)) return null
  const last = step >= STEPS.length - 1
  return (
    <Popover triggerRef={triggerRef} isOpen isNonModal placement="end top" className="globo">
      <Dialog aria-labelledby="recorrido-titulo">
        {offer ? (
          <>
            <Heading slot="title" id="recorrido-titulo">
              {t('recorrido.ofertaTitulo')}
            </Heading>
            <p>{t('recorrido.oferta')}</p>
            <div className="acciones">
              <Button className="boton" isDisabled={start.isPending} onPress={() => start.mutate()}>
                {t('recorrido.empezar')}
              </Button>
              <Button className="boton-texto" onPress={dismiss}>
                {t('recorrido.ahoraNo')}
              </Button>
            </div>
          </>
        ) : (
          <>
            <Heading slot="title" id="recorrido-titulo">
              {t('recorrido.titulo', { n: step + 1, total: STEPS.length })}
            </Heading>
            <p>{t(current.texto)}</p>
            <div className="acciones">
              {step > 0 && (
                <Button className="boton-secundario" onPress={() => go(step - 1)}>
                  {t('recorrido.anterior')}
                </Button>
              )}
              {last ? (
                <Button className="boton" isDisabled={finish.isPending} onPress={() => finish.mutate()}>
                  {t('recorrido.terminar')}
                </Button>
              ) : (
                <Button className="boton" onPress={() => go(step + 1)}>
                  {t('recorrido.siguiente')}
                </Button>
              )}
            </div>
            {!last && (
              <Button className="boton-texto" isDisabled={finish.isPending} onPress={() => finish.mutate()}>
                {t('recorrido.salir')}
              </Button>
            )}
            {finish.error instanceof ApiError && <p role="alert">{finish.error.detail}</p>}
          </>
        )}
      </Dialog>
    </Popover>
  )
}

/** «Ver el recorrido de nuevo» (Preferencias): crea el ejemplo y vuelve a Mi día, donde empieza. */
export function TourRestart() {
  const { t } = useTranslation()
  const client = useQueryClient()
  const navigate = useNavigate()
  const role = useMe().data?.rol
  const start = useMutation({
    mutationFn: () => api('/api/pacientes/ejemplo', { method: 'POST' }),
    onSuccess: async () => {
      write(() => sessionStorage, STEP, null)
      await client.invalidateQueries({ queryKey: ['pacientes'] })
      navigate('/')
    },
  })
  if (!role || !CARE.includes(role)) return null
  return (
    <div className="campo">
      <Button className="boton-secundario" isDisabled={start.isPending} onPress={() => start.mutate()}>
        {t('recorrido.relanzar')}
      </Button>
      <p className="detalle">{t('recorrido.relanzarTexto')}</p>
    </div>
  )
}
