import { expect, test, type Locator, type Page } from '@playwright/test'

import { go, noSeriousViolations, shot, signedIn } from './session'

/** Arrastra con el ratón de un punto a otro, en pasos: el editor sigue el puntero celda por celda. */
async function drag(page: Page, from: { x: number; y: number }, to: { x: number; y: number }) {
  await page.mouse.move(from.x, from.y)
  await page.mouse.down()
  await page.mouse.move(to.x, to.y, { steps: 8 })
  await page.mouse.up()
}

const center = async (l: Locator) => {
  const b = (await l.boundingBox())!
  return { x: b.x + b.width / 2, y: b.y + b.height / 2 }
}

test('editar Inicio: desde Opciones, arrastrar del menú, redimensionar por una esquina, deshacer y guardar', async ({ page }, info) => {
  test.skip(info.project.name !== 'escritorio', 'Inicio se edita en escritorio')
  await signedIn(page)
  // Partir del acomodo de fábrica, sea cual sea el que dejó otra prueba.
  await page.evaluate(async () => {
    const csrf = document.cookie.match(/(?:^|; )(?:__Host-)?csrftoken=([^;]+)/)?.[1] ?? ''
    await fetch('/api/panel', { method: 'DELETE', headers: { 'X-CSRFToken': csrf } })
  })
  await go(page, '/?ajustes=inicio')
  await page.getByRole('link', { name: 'Editar inicio' }).click()
  await expect(page.getByRole('heading', { name: 'Editar inicio', level: 1 })).toBeVisible()
  const menu = page.getByRole('complementary', { name: 'Subpaneles' })
  await expect(menu.getByRole('button', { name: 'Guardar' })).toBeDisabled()

  // Quitar «Ya pasaron» deja un hueco; del menú se arrastra «Ya pasaron» de vuelta, a otro lugar libre.
  const pasadas = page.getByRole('listitem', { name: /^Ya pasaron:/ })
  await pasadas.getByRole('button', { name: 'Quitar Ya pasaron' }).click()
  await expect(pasadas).toHaveCount(0)
  const hueco = page.locator('.inicio-hueco').nth(4 * 12) // columna 1, fila 5: donde estaba
  await drag(page, await center(menu.getByRole('button', { name: 'Ya pasaron' })), await center(hueco))
  await expect(pasadas).toHaveAttribute('aria-label', /columna 1, fila 5, 8 de ancho por 4 de alto/)

  // La esquina inferior derecha de «Para la siguiente sesión» sube una fila (debajo, las notas sin firmar).
  const siguiente = page.getByRole('listitem', { name: /^Para la siguiente sesión:/ })
  const esquina = siguiente.locator('[data-esquina="se"]')
  const fila = (await page.locator('.inicio-hueco').first().boundingBox())!.height
  const desde = await center(esquina)
  await drag(page, desde, { x: desde.x, y: desde.y - fila - 12 })
  await expect(siguiente).toHaveAttribute('aria-label', /4 de ancho por 3 de alto/)

  // Encimar no se puede: soltarla sobre «Citas de hoy» la deja donde estaba.
  await drag(page, await center(siguiente), await center(page.getByRole('listitem', { name: /^Citas de hoy:/ })))
  await expect(siguiente).toHaveAttribute('aria-label', /columna 9, fila 1/)

  await noSeriousViolations(page)
  await shot(page, 'inicio-editar', info.project.name)
  await menu.getByRole('button', { name: 'Deshacer' }).click()
  await expect(siguiente).toHaveAttribute('aria-label', /4 de ancho por 4 de alto/)
  await menu.getByRole('button', { name: 'Rehacer' }).click()
  await menu.getByRole('button', { name: 'Guardar' }).click()

  await expect(page.getByRole('heading', { name: 'Inicio', level: 1 })).toBeVisible()
  await expect(page.locator('.inicio-celda', { has: page.locator('#widget-siguiente_sesion') })).toHaveAttribute('style', /--h: 3/)
  // Quedó en el servidor (recargar cerraría las llaves: se pregunta directo).
  const saved = await page.evaluate(() => fetch('/api/panel').then((r) => r.json() as Promise<{ widgets: { id: string; h: number }[] }>))
  expect(saved.widgets.find((c) => c.id === 'siguiente_sesion')?.h).toBe(3)

  // De vuelta al acomodo de fábrica para las demás pruebas.
  await go(page, '/inicio/editar')
  await page.getByRole('complementary', { name: 'Subpaneles' }).getByRole('button', { name: 'Restablecer' }).click()
  await expect(page.getByText('Se restableció el inicio de tu rol.')).toBeVisible()
})

test('Inicio en escritorio: una sola pantalla, sin scroll, de orilla a orilla', async ({ page }, info) => {
  test.skip(info.project.name !== 'escritorio', 'en tablet y celular Inicio va en una columna y desplaza')
  await signedIn(page)
  await page.evaluate(async () => {
    const csrf = document.cookie.match(/(?:^|; )(?:__Host-)?csrftoken=([^;]+)/)?.[1] ?? ''
    await fetch('/api/panel', { method: 'DELETE', headers: { 'X-CSRFToken': csrf } })
  })
  await go(page, '/')
  const rejilla = page.locator('.inicio-cuadricula')
  await expect(rejilla).toBeVisible()

  const medidas = await page.evaluate(() => {
    const patio = document.querySelector('main.patio')!
    return {
      pagina: document.scrollingElement!.scrollHeight - innerHeight,
      patio: patio.scrollHeight - patio.clientHeight,
      patioDer: patio.getBoundingClientRect().right,
    }
  })
  expect(medidas.pagina).toBeLessThanOrEqual(0)
  expect(medidas.patio).toBeLessThanOrEqual(0)
  // La cuadrícula llega casi a la orilla de abajo y a la derecha del patio: no hay márgenes anchos.
  const caja = (await rejilla.boundingBox())!
  const alto = page.viewportSize()!.height
  expect(alto - (caja.y + caja.height)).toBeLessThanOrEqual(32)
  expect(medidas.patioDer - (caja.x + caja.width)).toBeLessThanOrEqual(32)
  await shot(page, 'inicio-una-pantalla', info.project.name)
})

test('las cifras no desplazan, ni en una pantalla baja (Inicio y Estadísticas)', async ({ page }, info) => {
  test.skip(info.project.name !== 'escritorio', 'en tablet y celular todo va en una columna, sin cajas de alto fijo')
  await signedIn(page)
  await page.evaluate(async () => {
    const csrf = document.cookie.match(/(?:^|; )(?:__Host-)?csrftoken=([^;]+)/)?.[1] ?? ''
    await fetch('/api/panel', { method: 'DELETE', headers: { 'X-CSRFToken': csrf } })
  })
  // 640: la comparación sube al renglón de la cifra; 800: todo apilado.
  for (const [alto, ruta] of [640, 800].flatMap((a) => ['/', '/estadisticas'].map((r) => [a, r] as const))) {
    await page.setViewportSize({ width: 1280, height: alto })
    await go(page, ruta)
    const cifras = page.locator('.widget-cifra')
    // Primero que haya cifras: sin ninguna (el panel aún cargando), el not.toHaveText pasaría solo.
    await expect(cifras.first()).toBeVisible()
    await expect(cifras.first().locator('.widget-comparacion')).not.toHaveText('…')
    // Ya asentado: al montar una pestaña de Estadísticas, Alertas desborda unos px un instante.
    await expect
      .poll(async () => (await cifras.evaluateAll((ws) => ws.map((w) => w.scrollHeight - w.clientHeight))).filter((d) => d > 0), { message: `${alto} ${ruta}` })
      .toEqual([])
  }
})
