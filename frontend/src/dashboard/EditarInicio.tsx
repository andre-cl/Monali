import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { Link, useBlocker, useNavigate } from 'react-router'

import { api } from '../api/client'
import { Floating } from '../ui/Floating'
import { LoadError, Notice, Skeleton } from '../ui/forms'
import { useReadOnly } from '../ui/readOnly'
import '../ui/ui.css'
import '../today/MyDay.css'
import './Inicio.css'
import { aplicar, cabe, COLUMNAS, deshacer, FILAS, enOrden, historial, mover, primerHueco, redimensionar, rehacer, type Caja, type Esquina } from './acomodo'
import { MenuWidget } from './MenuWidget'
import { conMenu, conocido, posicion, usePanel, type PanelOut } from './panel'
import { Subpanel } from './Subpanel'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

const ESQUINAS: Esquina[] = ['nw', 'ne', 'sw', 'se']

type Modo = 'mover' | 'nuevo' | Esquina

/** La celda bajo el puntero, medida en la cuadrícula tal como se pinta. */
function celdaEn(rejilla: HTMLElement, cx: number, cy: number) {
  const r = rejilla.getBoundingClientRect()
  const s = getComputedStyle(rejilla)
  const hueco = parseFloat(s.columnGap) || 0
  // El alto de fila sale de una celda pintada: --fila depende del alto de la pantalla.
  const fila = rejilla.querySelector('.inicio-hueco')?.getBoundingClientRect().height || 1
  return {
    x: Math.floor((cx - r.left) / ((r.width + hueco) / COLUMNAS)),
    y: Math.floor((cy - r.top) / (fila + hueco)),
    dentro: cx >= r.left && cx <= r.right && cy >= r.top && cy <= r.bottom,
  }
}

/** /inicio/editar: mover, redimensionar, agregar y quitar subpaneles; guardar al final. */
export function EditarInicio() {
  const { t } = useTranslation()
  const panel = usePanel()
  const readOnly = useReadOnly()
  if (readOnly)
    return (
      <div className="pantalla">
        <div className="encabezado">
          <h1>{t('inicio.editarTitulo')}</h1>
        </div>
        <Notice kind="info">
          {t('inicio.soloEscritorio')} <Link to="/">{t('inicio.volver')}</Link>
        </Notice>
      </div>
    )
  if (panel.isPending) return <Skeleton />
  if (panel.isError) return <LoadError error={panel.error} onRetry={() => void panel.refetch()} />
  return <Editor datos={panel.data} />
}

function Editor({ datos }: { datos: PanelOut }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const navigate = useNavigate()
  const [h, setH] = useState(() => historial(datos.widgets.filter((c) => conocido(c.id))))
  const [guardado, setGuardado] = useState(() => JSON.stringify(h.presente))
  const [abierto, setAbierto] = useState(true)
  const [propuesta, setPropuesta] = useState<{ caja: Caja; cabe: boolean } | null>(null)
  const [aviso, setAviso] = useState('')
  // El menú vive en la franja lila del Shell (#marco); sin Shell (pruebas), dentro de la página.
  const [destino] = useState(() => document.getElementById('marco'))
  const rejilla = useRef<HTMLUListElement>(null)
  const sesion = useRef<{ base: Caja; modo: Modo; x: number; y: number; movido: boolean } | null>(null)
  const recienArrastrado = useRef(false)
  const enfocar = useRef<string | null>(null)
  const saliendo = useRef(false)

  const sucio = JSON.stringify(h.presente) !== guardado
  const blocker = useBlocker(() => sucio && !saliendo.current)
  const nombre = (id: string) => t(`panel.widgets.${id}`)
  const puestos = new Set(h.presente.map((c) => c.id))
  const disponibles = datos.ofrecidos.filter((o) => conocido(o.id) && !puestos.has(o.id))
  const cajas = enOrden(h.presente)

  // Al reordenarse la lista, la caja movida con el teclado conserva el foco.
  useEffect(() => {
    if (enfocar.current) rejilla.current?.querySelector<HTMLElement>(`[data-id="${enfocar.current}"]`)?.focus()
    enfocar.current = null
  })

  const posicionDe = (c: Caja) => t('inicio.posicion', { nombre: nombre(c.id), columna: c.x + 1, fila: c.y + 1, ancho: c.w, alto: c.h })

  const cambiar = (nueva: Caja) => {
    const otras = h.presente.filter((c) => c.id !== nueva.id)
    setH(aplicar(h, [...otras, nueva]))
    setAviso(posicionDe(nueva))
  }

  const quitar = (id: string) => {
    setH(aplicar(h, h.presente.filter((c) => c.id !== id)))
    setAviso(t('inicio.quitado', { nombre: nombre(id) }))
  }

  const agregar = (o: { id: string; w: number; h: number }) => {
    const nueva = primerHueco(h.presente, o.id, o.w, o.h)
    if (nueva.y + nueva.h > FILAS) avisar(t('inicio.sinLugar', { nombre: nombre(o.id) }))
    else cambiar(nueva)
  }

  // Un solo camino para mover, redimensionar y traer del menú: el puntero queda capturado por quien
  // empezó, así los eventos siguen llegando aunque salga de la cuadrícula.
  const arrastre = (base: Caja, modo: Modo) => ({
    onPointerDown: (e: PointerEvent<HTMLElement>) => {
      if (e.button !== 0 || !rejilla.current) return
      e.stopPropagation()
      e.currentTarget.setPointerCapture?.(e.pointerId)
      const c = celdaEn(rejilla.current, e.clientX, e.clientY)
      sesion.current = { base, modo, x: c.x, y: c.y, movido: false }
    },
    onPointerMove: (e: PointerEvent<HTMLElement>) => {
      const s = sesion.current
      if (!s || !rejilla.current) return
      const c = celdaEn(rejilla.current, e.clientX, e.clientY)
      const [dx, dy] = [c.x - s.x, c.y - s.y]
      if (!dx && !dy && !s.movido) return
      s.movido = true
      let caja: Caja | null
      if (s.modo === 'mover') caja = mover(s.base, dx, dy)
      else if (s.modo === 'nuevo') caja = c.dentro ? mover({ ...s.base, x: 0, y: 0 }, c.x, c.y) : null
      else caja = redimensionar(s.base, s.modo, dx, dy)
      setPropuesta(caja && { caja, cabe: cabe(h.presente, caja) })
    },
    onPointerUp: () => {
      const s = sesion.current
      sesion.current = null
      if (s?.movido) {
        recienArrastrado.current = true
        if (propuesta?.cabe && JSON.stringify(propuesta.caja) !== JSON.stringify(s.base)) cambiar(propuesta.caja)
      }
      setPropuesta(null)
    },
    onPointerCancel: () => {
      sesion.current = null
      setPropuesta(null)
    },
  })

  // Teclado: flechas mueven, Mayús+flechas cambian el tamaño, Supr quita.
  const teclas = (c: Caja) => (e: KeyboardEvent) => {
    if (e.target !== e.currentTarget) return
    if (e.key === 'Delete' || e.key === 'Backspace') {
      e.preventDefault()
      quitar(c.id)
      return
    }
    const flecha = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key]
    if (!flecha) return
    e.preventDefault()
    const nueva = e.shiftKey ? redimensionar(c, 'se', flecha[0], flecha[1]) : mover(c, flecha[0], flecha[1])
    if (JSON.stringify(nueva) === JSON.stringify(c)) return
    if (!cabe(h.presente, nueva)) {
      setAviso(t('inicio.noCabe', { nombre: nombre(c.id) }))
      return
    }
    enfocar.current = c.id
    cambiar(nueva)
  }

  const guardar = async (accion: Promise<PanelOut>, salir: boolean) => {
    try {
      const res = await accion
      client.setQueryData(['panel'], res)
      const presente = res.widgets.filter((c) => conocido(c.id))
      setGuardado(JSON.stringify(presente))
      if (salir) {
        avisar(t('mensajes.cambiosGuardados'))
        saliendo.current = true
        navigate('/')
      } else {
        setH(aplicar(h, presente))
        avisar(t('inicio.restablecido'))
      }
    } catch (e) {
      avisarError(mensajeError(e, t))
    }
  }

  const menu = (
    <aside className="inicio-menu" data-abierto={abierto} aria-label={t('inicio.menu')}>
      <button
        type="button"
        className="inicio-menu-boton"
        aria-expanded={abierto}
        aria-controls="inicio-menu-cuerpo"
        aria-label={t(abierto ? 'inicio.plegar' : 'inicio.desplegar')}
        onClick={() => setAbierto(!abierto)}
      >
        <span aria-hidden="true">{abierto ? '›' : '‹'}</span>
      </button>
      <div id="inicio-menu-cuerpo" hidden={!abierto}>
        <div className="inicio-menu-acciones">
          <button type="button" className="boton" disabled={!sucio} onClick={() => void guardar(api('/api/panel', { method: 'PUT', body: { widgets: h.presente } }), true)}>
            {t('inicio.guardar')}
          </button>
          <button type="button" className="boton-secundario" disabled={!h.pasado.length} onClick={() => setH(deshacer(h))}>
            {t('inicio.deshacer')}
          </button>
          <button type="button" className="boton-secundario" disabled={!h.futuro.length} onClick={() => setH(rehacer(h))}>
            {t('inicio.rehacer')}
          </button>
        </div>
        <h2>{t('inicio.agregar')}</h2>
        <p className="detalle">{t('inicio.agregarAyuda')}</p>
        {disponibles.length === 0 ? (
          <p className="detalle">{t('inicio.todoPuesto')}</p>
        ) : (
          <ul className="inicio-piezas">
            {disponibles.map((o) => (
              <li key={o.id}>
                <button
                  type="button"
                  className="inicio-pieza"
                  {...arrastre({ id: o.id, x: 0, y: 0, w: o.w, h: o.h }, 'nuevo')}
                  onClick={() => {
                    // Un arrastre que termina también dispara clic: ese no agrega otra vez.
                    if (recienArrastrado.current) recienArrastrado.current = false
                    else agregar(o)
                  }}
                >
                  {nombre(o.id)}
                </button>
              </li>
            ))}
          </ul>
        )}
        <div className="inicio-menu-acciones">
          <button type="button" className="boton-secundario" onClick={() => void guardar(api('/api/panel', { method: 'DELETE' }), false)}>
            {t('inicio.restablecer')}
          </button>
          <Link className="boton-secundario" to="/">
            {t('inicio.salir')}
          </Link>
        </div>
      </div>
    </aside>
  )

  return (
    <div className="inicio inicio-editar pantalla">
      <div className="encabezado">
        <h1 id="titulo">{t('inicio.editarTitulo')}</h1>
      </div>
      <p id="inicio-ayuda" className="detalle">
        {t('inicio.ayuda')}
      </p>
      <p className="sr-only" aria-live="polite">
        {aviso}
      </p>
      <ul ref={rejilla} className="inicio-cuadricula" data-editando="true" style={{ gridTemplateRows: `repeat(${FILAS}, var(--fila))` }}>
        {Array.from({ length: FILAS * COLUMNAS }, (_, i) => (
          <li key={`hueco-${i}`} aria-hidden="true" className="inicio-hueco" style={posicion({ id: '', x: i % COLUMNAS, y: Math.floor(i / COLUMNAS), w: 1, h: 1 })} />
        ))}
        {cajas.map((c) => (
          <li
            key={c.id}
            data-id={c.id}
            className="inicio-celda inicio-pieza-puesta"
            data-arrastrando={propuesta?.caja.id === c.id}
            style={posicion(c)}
            tabIndex={0}
            aria-label={posicionDe(c)}
            aria-describedby="inicio-ayuda"
            onKeyDown={teclas(c)}
            {...arrastre(c, 'mover')}
          >
            {/* La vista real, sin que se pueda pulsar: aquí el subpanel solo se acomoda. */}
            <div className="inicio-vista" inert>
              <Subpanel caja={c} />
            </div>
            <button type="button" className="inicio-quitar" aria-label={t('inicio.quitar', { nombre: nombre(c.id) })} onPointerDown={(e) => e.stopPropagation()} onClick={() => quitar(c.id)}>
              <span aria-hidden="true">×</span>
            </button>
            {conMenu(c.id) && (
              // Fuera de la vista inerte; el puntero no empieza un arrastre de la caja.
              <div className="inicio-periodo" onPointerDown={(e) => e.stopPropagation()}>
                <MenuWidget caja={c} onCambio={cambiar} />
              </div>
            )}
            {ESQUINAS.map((esq) => (
              <span key={esq} aria-hidden="true" className="inicio-esquina" data-esquina={esq} {...arrastre(c, esq)} />
            ))}
          </li>
        ))}
        {propuesta && <li aria-hidden="true" className="inicio-fantasma" data-cabe={propuesta.cabe} style={posicion(propuesta.caja)} />}
      </ul>
      {destino ? createPortal(menu, destino) : menu}
      <Floating open={blocker.state === 'blocked'} onClose={() => blocker.reset?.()} aria-labelledby="inicio-salir-titulo">
        <h2 id="inicio-salir-titulo">{t('inicio.sinGuardarTitulo')}</h2>
        <p>{t('inicio.sinGuardarTexto')}</p>
        <div className="acciones">
          <button type="button" className="boton-secundario" onClick={() => blocker.reset?.()}>
            {t('inicio.seguir')}
          </button>
          <button type="button" className="boton" onClick={() => blocker.proceed?.()}>
            {t('inicio.descartar')}
          </button>
        </div>
      </Floating>
    </div>
  )
}
