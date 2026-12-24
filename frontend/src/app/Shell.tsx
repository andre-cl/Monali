import { useLayoutEffect, useRef, useState } from 'react'
import { Button } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { Link, NavLink, Navigate, Outlet, useLocation, useSearchParams } from 'react-router'

import { LockScreen } from '../auth/LockScreen'
import { useIdle } from '../auth/idle'
import { keyring } from '../crypto/keyring'
import { Floating } from '../ui/Floating'
import { usePrefs } from '../ui/prefs'
import { CollapseIcon, GearIcon, LogoutIcon, SectionIcon } from './icons'
import { Logo } from './Logo'
import { navFor } from './nav'
import { Status } from './pages/Status'
import { useMe, useSignOut, useUnlocked } from './session'
import { PARAM, SettingsWindow } from './SettingsWindow'
import { Tour } from '../tour/Tour'
import './Shell.css'

const RIEL = 'monali.riel'

export function Shell() {
  const { t } = useTranslation()
  const me = useMe()
  const unlocked = useUnlocked()
  const signOut = useSignOut()
  const location = useLocation()
  const [open, setOpen] = useState(false)
  const [leaving, setLeaving] = useState(false)
  const [, setParams] = useSearchParams()
  const prefs = usePrefs()
  // Cualquier navegación (riel, pie del muro, enlaces del contenido) cierra el menú del celular.
  const [menuPath, setMenuPath] = useState(location.pathname)
  if (menuPath !== location.pathname) {
    setMenuPath(location.pathname)
    setOpen(false)
  }
  const list = useRef<HTMLDivElement>(null)
  // Preferencia de este navegador, no del usuario: si el almacenamiento falla, el riel va completo.
  const [compacto, setCompacto] = useState(() => {
    try {
      return localStorage.getItem(RIEL) === 'compacto'
    } catch {
      return false
    }
  })
  const toggleCompacto = () => {
    setCompacto(!compacto)
    try {
      localStorage.setItem(RIEL, compacto ? 'completo' : 'compacto')
    } catch {
      // sin almacenamiento la preferencia dura lo que la pestaña
    }
  }

  // Lleva el plano activo a la sección actual (también al abrir el menú en celular).
  // El plano se desliza solo al cambiar de sección. Al montar, al abrir el menú y cuando llega
  // la fuente se coloca sin animación. Se vuelve a medir si cambia el tamaño (tablet al girar).
  const lastPath = useRef<string | null>(null)
  useLayoutEffect(() => {
    const frame = list.current
    if (!frame) return
    const place = () => {
      const li = frame.querySelector<HTMLElement>('[aria-current="page"]')?.parentElement
      frame.style.setProperty('--plano-y', `${li?.offsetTop ?? 0}px`)
      frame.style.setProperty('--plano-alto', `${li?.offsetHeight ?? 0}px`)
    }
    const animate = lastPath.current !== null && lastPath.current !== location.pathname
    lastPath.current = location.pathname
    let ready = 0
    const settle = () => {
      frame.dataset.listo = 'false'
      place()
      ready = requestAnimationFrame(() => (frame.dataset.listo = 'true'))
    }
    if (animate) place()
    else settle()
    void (document.fonts?.ready ?? Promise.resolve()).then(settle)
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(settle)
    observer?.observe(frame)
    return () => {
      cancelAnimationFrame(ready)
      observer?.disconnect()
    }
  }, [location.pathname, open, me.data, compacto])

  useIdle(unlocked ? (me.data?.bloqueo_minutos ?? 10) : 0, keyring.lock)

  // Color de marca (fase 12e) en :root, para que también lo tomen las ventanas fuera del shell.
  const color = me.data?.organizacion?.color
  useLayoutEffect(() => {
    if (!color) return
    const root = document.documentElement
    root.style.setProperty('--marca', color)
    root.dataset.marca = ''
    return () => {
      root.style.removeProperty('--marca')
      delete root.dataset.marca
    }
  }, [color])

  if (me.isPending) return <Status kind="cargando" />
  if (me.isError) return <Status kind="error" onRetry={() => void me.refetch()} />
  if (me.data === null || me.data.rol === null || me.data.requiere_2fa) {
    return <Navigate to="/entrar" replace state={{ from: location.pathname }} />
  }
  if (!unlocked) return <LockScreen email={me.data.email} />
  const rail = navFor(me.data.rol, me.data.organizacion?.modo === 'mono')
  const org = me.data.organizacion
  const branded = Boolean(org?.color || org?.logo)

  return (
    <div className="shell" data-compacto={compacto}>
      <a className="saltar" href="#contenido">
        {t('app.saltar')}
      </a>
      <header className="muro">
        <Link to="/" className="marca">
          {org?.logo ? <img className="logo-org" src="/api/org/logo" alt="" /> : <Logo decorative />}
          <span className="etiqueta">{branded ? org?.nombre : t('app.nombre')}</span>
        </Link>
        <Button className="menu-boton" aria-expanded={open} onPress={() => setOpen(!open)}>
          {open ? t('app.cerrarMenu') : t('app.menu')}
        </Button>
        <div className="muro-cuerpo" data-abierto={open}>
          <nav aria-label={t('nav.principal')}>
            <div className="secciones-marco" ref={list}>
              <div className="plano-activo" aria-hidden="true" />
              <ul className="secciones">
              {rail.map((item) => (
                <li key={item.to}>
                  <NavLink to={item.to} end={item.to === '/'} title={compacto ? t(item.label) : undefined} data-tour={item.icon}>
                    {item.icon && <SectionIcon name={item.icon} />}
                    <span className="etiqueta">{t(item.label)}</span>
                  </NavLink>
                </li>
              ))}
              </ul>
            </div>
          </nav>
          <div className="pie">
            <Button className="ajustes-boton compactar" aria-pressed={compacto} aria-label={t('app.compactarMenu')} onPress={toggleCompacto}>
              <CollapseIcon />
            </Button>
            <Button className="ajustes-boton" data-tour="ajustes" aria-label={t('app.configuracion')} onPress={() => setParams((p) => (p.set(PARAM, 'preferencias'), p))}>
              <GearIcon />
            </Button>
            <Button className="ajustes-boton" aria-label={t('app.salir')} onPress={() => setLeaving(true)}>
              <LogoutIcon />
            </Button>
          </div>
          {/* Atribución AGPL 7(b) (NOTICE): obligatoria con marca propia; sin ella el riel ya dice «Monali». */}
          {branded && <p className="atribucion">{t('app.leyenda')}</p>}
        </div>
      </header>
      {/* Franja decorativa; en /inicio/editar el editor pinta aquí su menú. */}
      <div className="marco-ocre" id="marco" />
      <SettingsWindow role={me.data.rol} />
      <Floating open={leaving} onClose={() => setLeaving(false)} aria-labelledby="salir-titulo">
        <h2 id="salir-titulo">{t('app.salirTitulo')}</h2>
        <p>{t('app.salirTexto')}</p>
        <div className="acciones">
          <button type="button" className="boton-secundario" onClick={() => setLeaving(false)}>
            {t('app.cancelar')}
          </button>
          <button type="button" className="boton" onClick={() => void signOut()}>
            {t('app.salir')}
          </button>
        </div>
      </Floating>
      {/* La key repinta el contenido cuando cambia el formato de fecha u hora. */}
      <main id="contenido" key={JSON.stringify(prefs)} className="patio" tabIndex={-1}>
        {keyring.orgIssue() && (
          <p className="aviso-error" role="alert">
            {t(`confianza.${keyring.orgIssue()}`)}
          </p>
        )}
        <Outlet />
        <Tour role={me.data.rol} />
      </main>
    </div>
  )
}
