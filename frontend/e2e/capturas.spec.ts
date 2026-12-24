import { test } from '@playwright/test'

import { signedIn } from './session'

// Solo con CAPTURAS=1: guarda pantallas en .impeccable/review/ para revisar el diseño.
test.skip(!process.env.CAPTURAS, 'solo para revisión de diseño')

test('capturas', async ({ page }, info) => {
  const out = `../.impeccable/review/${info.project.name}`
  await page.goto('/entrar')
  await page.screenshot({ path: `${out}-entrar.png`, fullPage: true })
  await page.goto('/acerca')
  await page.screenshot({ path: `${out}-acerca.png`, fullPage: true })
  await signedIn(page)
  await page.evaluate(() => document.fonts.ready)
  await page.waitForTimeout(300)
  await page.screenshot({ path: `${out}-inicio.png`, fullPage: true })
  const menu = page.getByRole('button', { name: 'Menú' })
  if (await menu.isVisible()) {
    await menu.click()
    await page.waitForTimeout(300)
    await page.screenshot({ path: `${out}-menu.png`, fullPage: true })
  }
})

test('capturas para la revisión final (1440 y 390)', async ({ page }, info) => {
  test.skip(info.project.name === 'tablet')
  const desktop = info.project.name === 'escritorio'
  await page.setViewportSize(desktop ? { width: 1440, height: 900 } : { width: 390, height: 844 })
  await page.goto('/acerca')
  await signedIn(page)
  await page.evaluate(() => document.fonts.ready)
  await page.waitForTimeout(300)
  await page.screenshot({ path: `../.impeccable/review/${desktop ? 'desktop' : 'mobile'}.png`, fullPage: true })
})

test('capturas de acceso', async ({ page }, info) => {
  const out = `../.impeccable/review/${info.project.name}`
  await page.goto('/recuperar')
  await page.screenshot({ path: `${out}-recuperar.png`, fullPage: true })
  await page.clock.install()
  await signedIn(page)
  await page.clock.fastForward('10:01')
  await page.getByRole('heading', { name: 'Expiró tu sesión' }).waitFor()
  await page.screenshot({ path: `${out}-bloqueo.png`, fullPage: true })
})

