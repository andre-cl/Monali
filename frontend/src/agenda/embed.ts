/**
 * La página de reserva dentro de <monali-booking> (fase 10c). El widget
 * (public/monali-booking.js) solo pone un iframe; esta página le avisa su alto y su título.
 */
import { useEffect } from 'react'
import { useLocation } from 'react-router'

export const embedded = (): boolean => window.self !== window.top

/** `?color=` del sitio que incrusta, solo si es un hexadecimal de 6 dígitos. */
export function color(search: string): string | null {
  const value = new URLSearchParams(search).get('color') ?? ''
  return /^#?[0-9a-f]{6}$/i.test(value) ? `#${value.replace('#', '')}` : null
}

/** Dentro de un iframe: aplica el color y avisa al widget el alto. Devuelve el `?...` que los
 * enlaces deben conservar. */
export function useEmbed(title: string): string {
  const { search } = useLocation()
  useEffect(() => {
    if (!embedded()) return
    const accent = color(search)
    if (accent) document.documentElement.style.setProperty('--morado', accent)
    // Sin '*' no llegaría: no sabemos el dominio del sitio. Solo viajan el alto y el título.
    // nosemgrep: wildcard-postmessage-configuration
    const tell = () => window.parent.postMessage({ monali: 'reserva', alto: document.documentElement.scrollHeight, titulo: title }, '*')
    const watch = new ResizeObserver(tell)
    watch.observe(document.body)
    tell()
    return () => watch.disconnect()
  }, [search, title])
  return search
}
