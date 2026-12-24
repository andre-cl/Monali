/*
 * <monali-booking direccion="mi-consultorio" color="#6a3fb0"></monali-booking>
 *
 * La página de reservas de Monali dentro de cualquier sitio (fase 10c). Sin
 * dependencias: un iframe a /r/<dirección>. Monali solo deja incrustarla en los dominios que
 * autorizó la organización (frame-ancestors); en otro dominio el navegador no la muestra.
 */
;(() => {
  // Al cargar, el script sabe de dónde vino: ese es el servidor de Monali.
  const origin = new URL(document.currentScript?.src ?? location.href).origin

  class MonaliBooking extends HTMLElement {
    connectedCallback() {
      if (this.shadowRoot) return this.listen() // se movió de lugar en la página
      const url = new URL(`/r/${encodeURIComponent(this.getAttribute('direccion') ?? '')}`, origin)
      const color = this.getAttribute('color')
      if (color) url.searchParams.set('color', color)
      const frame = document.createElement('iframe')
      frame.src = url.href
      frame.style.cssText = 'border:0;width:100%;height:40rem;display:block'
      this.attachShadow({ mode: 'open' }).append(frame)
      this.frame = frame
      this.listen()
    }

    listen() {
      this.stop = new AbortController()
      window.addEventListener(
        'message',
        (e) => {
          // Solo la página de Monali en este iframe; cualquier otro mensaje se ignora.
          if (e.origin !== origin || e.source !== this.frame.contentWindow || e.data?.monali !== 'reserva') return
          if (Number.isFinite(e.data.alto)) this.frame.style.height = `${Math.ceil(e.data.alto)}px`
          if (typeof e.data.titulo === 'string') this.frame.title = e.data.titulo
        },
        { signal: this.stop.signal },
      )
    }

    disconnectedCallback() {
      this.stop?.abort()
      this.stop = null
    }
  }

  if (!customElements.get('monali-booking')) customElements.define('monali-booking', MonaliBooking)
})()
