import { expect, test } from '@playwright/test'

import { go, signedIn, noSeriousViolations } from './session'

test('sin sesión, un enlace profundo lleva a iniciar sesión', async ({ page }) => {
  await page.goto('/pacientes/5')
  await expect(page.getByRole('heading', { name: 'Iniciar sesión' })).toBeVisible()
  await noSeriousViolations(page)
})

test('Acerca de dice «Basado en Monali» en texto', async ({ page }) => {
  await page.goto('/acerca')
  // La atribución de la AGPL 7(b) es el texto, no la marca de arriba de la pantalla suelta.
  await expect(page.getByRole('main').getByRole('strong')).toHaveText('Basado en Monali')
  await noSeriousViolations(page)
})

test('con sesión: muro con secciones, teclado y sin violaciones graves', async ({ page }) => {
  await signedIn(page)
  await page.keyboard.press('Tab')
  await expect(page.getByRole('link', { name: 'Saltar al contenido' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.locator('#contenido')).toBeFocused()
  const menu = page.getByRole('button', { name: 'Menú' })
  if (await menu.isVisible()) await menu.click()
  await page.getByRole('link', { name: 'Agenda', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Agenda' })).toBeVisible()
  if (await menu.isVisible()) await menu.click() // en celular el menú se cierra al elegir
  await expect(page.getByRole('link', { name: 'Agenda', exact: true })).toHaveAttribute('aria-current', 'page')
  await noSeriousViolations(page)
  // La configuración es una ventana con secciones; Escape la cierra y regresa el foco.
  const engrane = page.getByRole('button', { name: 'Configuración' })
  await engrane.click()
  const ajustes = page.getByRole('dialog', { name: 'Configuración' })
  await expect(ajustes.getByRole('heading', { name: 'Preferencias' })).toBeVisible()
  await expect(page).toHaveURL(/ajustes=preferencias/)
  await noSeriousViolations(page)
  await ajustes.getByRole('tab', { name: 'Organización' }).click()
  await expect(ajustes.getByRole('heading', { name: 'Organización', level: 1 })).toBeVisible()
  await expect(page).toHaveURL(/ajustes=organizacion/)
  await page.keyboard.press('Escape')
  await expect(ajustes).toBeHidden()
  await expect(engrane).toBeFocused()
  // Riel compacto (solo escritorio): quedan los íconos y los enlaces conservan su nombre.
  const compactar = page.getByRole('button', { name: 'Compactar menú' })
  if (await compactar.isVisible()) {
    await compactar.click()
    await expect(compactar).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByRole('link', { name: 'Agenda', exact: true })).toBeVisible()
    await noSeriousViolations(page)
    await compactar.click()
    await expect(compactar).toHaveAttribute('aria-pressed', 'false')
  }
})

test('una ruta que no existe dentro de la app', async ({ page }) => {
  await signedIn(page)
  // Navegación dentro de la app (recargar cerraría las llaves y mostraría la pantalla de bloqueo).
  await page.evaluate(() => window.history.pushState({}, '', '/no-existe'))
  await page.evaluate(() => window.dispatchEvent(new PopStateEvent('popstate')))
  await expect(page.getByRole('heading', { name: 'Esta página no existe' })).toBeVisible()
  await noSeriousViolations(page)
})

test('las preferencias de fecha y hora se guardan', async ({ page }) => {
  await signedIn(page)
  await go(page, '/?ajustes=preferencias')
  const ajustes = page.getByRole('dialog', { name: 'Configuración' })
  await ajustes.getByLabel('Formato de hora').selectOption('24')
  await ajustes.getByLabel('Al escribir fechas').selectOption('ymd')
  await ajustes.getByLabel('Fechas mostradas').selectOption('larga')
  await ajustes.getByLabel('Mostrar el día de la semana').check()
  await ajustes.getByRole('button', { name: 'Acortado (sáb)' }).click()
  await ajustes.getByLabel('La semana empieza en').selectOption('domingo')
  await expect
    .poll(() => page.evaluate(() => JSON.parse(localStorage.getItem('monali.preferencias') ?? '{}')))
    .toEqual({ fecha: 'ymd', hora: '24', vista: 'larga', diaSemana: 'corto', semana: 'domingo' })
  await noSeriousViolations(page)
  await page.evaluate(() => localStorage.removeItem('monali.preferencias'))
})

test('pwa: manifiesto instalable y el service worker solo guarda /assets/', async ({ page, request }) => {
  const res = await request.get('/manifest.webmanifest')
  expect(res.headers()['content-type']).toContain('application/manifest+json')
  const manifest = await res.json()
  expect(manifest).toMatchObject({ name: 'Monali', start_url: '/', display: 'standalone' })
  expect(manifest.icons.map((i: { sizes: string }) => i.sizes)).toEqual(expect.arrayContaining(['192x192', '512x512']))

  await signedIn(page)
  // clients.claim(): el service worker ya controla esta página; lo que sigue pasa por él.
  await page.waitForFunction(() => navigator.serviceWorker.controller !== null)
  await go(page, '/pacientes')
  await expect(page.getByRole('heading', { name: 'Pacientes' })).toBeVisible()
  await go(page, '/agenda')
  await expect(page.getByRole('heading', { name: 'Agenda' })).toBeVisible()
  await page.reload() // los archivos del build se piden otra vez, ahora a través del service worker
  await page.waitForFunction(() => navigator.serviceWorker.controller !== null)
  const guardado = await page.evaluate(async () => {
    const urls: string[] = []
    for (const nombre of await caches.keys()) {
      for (const req of await (await caches.open(nombre)).keys()) urls.push(new URL(req.url).pathname)
    }
    return urls
  })
  expect(guardado.length).toBeGreaterThan(0)
  // Nunca datos: ni /api ni index.html, solo archivos con hash del build.
  expect(guardado.filter((p) => !p.startsWith('/assets/'))).toEqual([])
})
