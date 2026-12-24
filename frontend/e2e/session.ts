import { createHmac } from 'node:crypto'
import { readFileSync } from 'node:fs'

import AxeBuilder from '@axe-core/playwright'
import { expect, type Locator, type Page } from '@playwright/test'

export const EMAIL = () => process.env.E2E_EMAIL!
export const PASSWORD = () => process.env.E2E_PASSWORD!

/** Entra por la pantalla real: el navegador deriva con Argon2id y abre sus llaves. */
export async function signIn(page: Page, { goto = true } = {}) {
  // El globo del recorrido (bienvenida.spec.ts) taparía la interfaz que prueban las demás.
  await page.addInitScript(() => localStorage.setItem('monali.recorrido.descartado', '1'))
  if (goto) await page.goto('/entrar')
  await expect(page.getByRole('heading', { name: 'Iniciar sesión' })).toBeVisible()
  await page.getByLabel('Correo', { exact: true }).fill(EMAIL())
  await page.getByLabel('Contraseña', { exact: true }).fill(PASSWORD())
  await page.getByRole('button', { name: 'Entrar' }).click()
}

export async function signedIn(page: Page, { goto = true } = {}) {
  await signIn(page, { goto })
  await expect(page.getByRole('heading', { name: 'Inicio' })).toBeVisible({ timeout: 20_000 })
  // La entrega de la llave de organización se verificó (firma del servidor en modo estándar):
  // si no, el patio mostraría un aviso de confianza.
  await expect(page.getByRole('alert')).toHaveCount(0)
}

/** Código TOTP (RFC 6238) a partir de la clave base32 que muestra la pantalla. */
export function totp(secretBase32: string, offset = 0): string {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'
  let bits = ''
  for (const ch of secretBase32.replace(/[\s=]/g, '').toUpperCase()) bits += alphabet.indexOf(ch).toString(2).padStart(5, '0')
  const key = Buffer.from(bits.match(/.{8}/g)!.map((b) => parseInt(b, 2)))
  const counter = Buffer.alloc(8)
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000) + offset))
  const hmac = createHmac('sha1', key).update(counter).digest()
  const start = hmac[hmac.length - 1] & 0xf
  return String((hmac.readUInt32BE(start) & 0x7fffffff) % 1_000_000).padStart(6, '0')
}

/** La llave de recuperación que imprimió monali_init (e2e/server.sh). */
export function initialRecoveryKey(): string {
  const out = readFileSync(process.env.E2E_KIT!, 'utf8')
  return out.match(/Llave de recuperación[^:]*:\s*([A-Z2-7 \n-]+)/)![1].trim()
}

export async function noSeriousViolations(page: Page) {
  // A media transición (p. ej. el fondo de la pestaña activa al montar) axe mide un color intermedio.
  await page.waitForFunction(() => document.getAnimations().every((a) => !(a instanceof CSSTransition)))
  const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze()
  // region y heading-order son «best-practice» (moderate), fuera de las etiquetas WCAG: se piden aparte.
  const extra = await new AxeBuilder({ page }).withRules(['region', 'heading-order']).analyze()
  const serious = [...results.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical'), ...extra.violations]
  expect(serious.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)).toEqual([])
  await nothingGlued(page) // aquí, porque esta función ya pasa por cada pantalla y ventana
}

/** Nada pegado en vertical (ritmo): entre lo que se ve de dos hermanos apilados hay al menos 6 px.
 * Mide la tinta (texto, controles, planos con fondo), no las cajas: dos párrafos sin margen dejan ~4 px. */
export async function nothingGlued(page: Page) {
  const glued = await page.evaluate(() => {
    // Densos a propósito: tablas, listas de renglones, menús, pestañas, calendarios y los subpaneles de Inicio.
    const DENSE = 'table, ul, ol, svg, details:not([open]), [role=menu], [role=listbox], [role=tablist], .semana, .mes, .salas-desplazable, .inicio-cuadricula, .markdown, .texto-rico, .esqueleto, .toasts, .muro, .globo, [data-live-announcer]'
    // Pegados por diseño: la franja del marco a sus vecinos, las pestañas a su carpeta, el botón a la franja del menú.
    const JOINED = '.suelta-ocre, .marco-ocre, .patio, [role=tablist], .inicio-menu-boton'
    type Ink = { top: number; bottom: number; left: number; right: number }
    const join = (boxes: Ink[]): Ink | null =>
      boxes.length
        ? { top: Math.min(...boxes.map((b) => b.top)), bottom: Math.max(...boxes.map((b) => b.bottom)), left: Math.min(...boxes.map((b) => b.left)), right: Math.max(...boxes.map((b) => b.right)) }
        : null
    const cache = new Map<Element, Ink | null>()
    const ink = (el: Element): Ink | null => {
      if (!cache.has(el)) cache.set(el, measure(el))
      return cache.get(el)!
    }
    const measure = (el: Element): Ink | null => {
      const s = getComputedStyle(el)
      const box = el.getBoundingClientRect()
      if (s.display === 'none' || s.visibility === 'hidden' || s.clipPath !== 'none' || s.position === 'absolute' || s.position === 'fixed') return null
      const plane = s.backgroundColor !== 'rgba(0, 0, 0, 0)' || (parseFloat(s.borderTopWidth) > 0 && parseFloat(s.borderLeftWidth) > 0)
      if (box.height > 0 && (plane || el.matches('input, select, textarea, button, img, svg, canvas, audio'))) return box
      const parts = [...el.childNodes].flatMap((n) => {
        if (n instanceof Element) return ink(n) ?? []
        if (n.nodeType !== Node.TEXT_NODE || !n.textContent?.trim()) return []
        const range = document.createRange()
        range.selectNodeContents(n)
        return [...range.getClientRects()]
      })
      return join(parts)
    }
    const name = (el: Element) => `${el.tagName.toLowerCase()}${[...el.classList].map((c) => `.${c}`).join('')} «${(el.textContent ?? '').trim().slice(0, 25)}»`
    // Con una ventana abierta, lo de atrás no cuenta (ya se midió solo).
    const root = [...document.querySelectorAll('.flotante')].at(-1) ?? document.body
    const found: string[] = []
    for (const parent of [root, ...root.querySelectorAll('*')]) {
      if (parent.closest(DENSE) || getComputedStyle(parent).display.startsWith('inline')) continue
      const kids = [...parent.children].filter((k) => !k.matches(JOINED)).filter((k) => !getComputedStyle(k).display.startsWith('inline') || getComputedStyle(parent).display !== 'block')
      const boxes = kids.map((k) => ({ k, b: ink(k) })).filter((x): x is { k: Element; b: Ink } => x.b !== null)
      for (const [i, { k, b }] of boxes.entries())
        for (const { k: k2, b: b2 } of boxes.slice(i + 1)) {
          const gap = b2.top - b.bottom
          if (gap > -4 && gap < 6 && b.left < b2.right && b2.left < b.right) found.push(`${gap.toFixed(1)} px: ${name(k)} / ${name(k2)}`)
        }
    }
    return [...new Set(found)]
  })
  expect(glued, 'bloques pegados en vertical').toEqual([])
}

export async function shot(page: Page, name: string, project: string) {
  if (process.env.CAPTURAS) await page.screenshot({ path: `../.impeccable/review/${project}-${name}.png`, fullPage: true })
}

/** Pone un acomodo de Inicio (o, con null, el de fábrica) y vuelve a entrar: el panel se queda en caché. */
export async function withPanel(page: Page, widgets: { id: string; x: number; y: number; w: number; h: number }[] | null) {
  await page.evaluate(async (w) => {
    const csrf = document.cookie.match(/(?:^|; )(?:__Host-)?csrftoken=([^;]+)/)?.[1] ?? ''
    const r = await fetch('/api/panel', { method: w ? 'PUT' : 'DELETE', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf }, body: w ? JSON.stringify({ widgets: w }) : undefined })
    if (!r.ok) throw new Error(`/api/panel ${r.status}`)
  }, widgets)
  await page.context().clearCookies()
  await signedIn(page)
}

/** El acomodo de antes de partir «Expedientes»: con «Esta semana», que ya no viene de fábrica. */
export const CON_SEMANA = [
  { id: 'citas_hoy', x: 0, y: 0, w: 8, h: 4 },
  { id: 'semana', x: 8, y: 0, w: 4, h: 4 },
  { id: 'ya_pasaron', x: 0, y: 4, w: 8, h: 4 },
  { id: 'notas_sin_firmar', x: 8, y: 4, w: 4, h: 2 },
  { id: 'tareas_vencidas', x: 8, y: 6, w: 4, h: 2 },
]

export async function go(page: Page, path: string) {
  // Navegar sin recargar: recargar cerraría las llaves (pantalla de bloqueo).
  await page.evaluate((p) => {
    window.history.pushState({}, '', p)
    window.dispatchEvent(new PopStateEvent('popstate'))
  }, path)
}

/** Escribe una fecha en un DateInput de la casa: AAAA-MM-DD → teclea dd mm aaaa (react-aria salta solo al siguiente segmento). */
export async function fillDate(page: Page, label: string | RegExp, iso: string) {
  const [y, m, d] = iso.split('-')
  await page.getByRole('group', { name: label }).first().getByRole('spinbutton').first().click()
  await page.keyboard.type(`${d}${m}${y}`)
}

/** TimeInput: teclea hh mm y, si el idioma usa 12 h, la a/p del periodo. */
export async function fillTime(scope: Page | Locator, label: string, hhmm: string) {
  const [h, m] = hhmm.split(':').map(Number)
  const segments = scope.getByRole('group', { name: label, exact: true }).first().getByRole('spinbutton')
  const twelve = (await segments.count()) === 3
  const hour = twelve ? h % 12 || 12 : h
  await segments.first().pressSequentially(`${String(hour).padStart(2, '0')}${String(m).padStart(2, '0')}${twelve ? (h < 12 ? 'a' : 'p') : ''}`)
}

/** Nuevo paciente es una ventana flotante sobre la lista. */
export async function newPatient(page: Page) {
  await go(page, '/pacientes')
  await page.getByRole('button', { name: 'Nuevo paciente' }).click()
  await expect(page.getByRole('dialog').getByRole('heading', { name: 'Nuevo paciente' })).toBeVisible()
}

/** Barrido de teclado: Tab por los primeros `presses` controles; cada uno debe mostrar su foco
 * (contorno o sombra en él, en lo que dibuja su envoltura de react-aria o en su caja). */
export async function focusAlwaysVisible(page: Page, presses = 25) {
  await page.locator('body').focus()
  const missing: string[] = []
  for (let i = 0; i < presses; i++) {
    await page.keyboard.press('Tab')
    const bad = await page.evaluate(async () => {
      // Dos cuadros: CodeMirror marca su foco (.cm-focused) en el siguiente.
      for (let i = 0; i < 2; i++) await new Promise(requestAnimationFrame)
      const el = document.activeElement as HTMLElement | null
      if (!el || el === document.body) return null
      const host = (el.closest('[data-focus-visible]') as HTMLElement | null) ?? el
      const shows = (e: Element) => {
        const s = getComputedStyle(e)
        return (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0) || s.boxShadow !== 'none'
      }
      // Hasta 3 ancestros: fecha, hora y editor marcan el foco en su caja (:focus-within).
      const near = [host, ...host.querySelectorAll('*')]
      for (let p = host.parentElement, n = 0; p && n < 3; p = p.parentElement, n++) near.push(p)
      if (near.some(shows)) return null
      return `${el.tagName.toLowerCase()}${el.className ? '.' + String(el.className).split(' ')[0] : ''} «${(el.getAttribute('aria-label') ?? el.textContent ?? '').trim().slice(0, 30)}»`
    })
    if (bad && !missing.includes(bad)) missing.push(bad)
  }
  expect(missing, 'controles sin foco visible').toEqual([])
}
