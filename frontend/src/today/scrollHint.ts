/** Ref de un plano que desplaza: marca data-mas-abajo mientras queda contenido abajo (MyDay.css dibuja la ↓). */
export function scrollHint(el: HTMLElement | null) {
  if (!el) return
  const update = () => {
    el.dataset.masAbajo = String(el.scrollTop + el.clientHeight < el.scrollHeight - 1)
  }
  update()
  el.addEventListener('scroll', update, { passive: true })
  // Los hijos cambian de alto al cargar datos o abrir un día de la semana; el plano, al cambiar la ventana.
  const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(update)
  for (const node of [el, ...el.children]) observer?.observe(node)
  return () => {
    el.removeEventListener('scroll', update)
    observer?.disconnect()
  }
}
