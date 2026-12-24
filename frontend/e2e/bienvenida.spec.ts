import { readFileSync } from 'node:fs'

import { expect, test } from '@playwright/test'

import { focusAlwaysVisible, noSeriousViolations, totp } from './session'

/**
 * Instalación nueva (segundo servidor, sin organización): asistente en E2E y multi, kit
 * obligatorio, segundo factor exigido por omisión (ASVS B-02), primera llave de organización
 * creada por el navegador y recorrido guiado.
 * Corre una sola vez: el asistente solo se puede usar una vez por instalación.
 */
test.use({ baseURL: `http://127.0.0.1:${process.env.E2E_SETUP_PORT}` })

test('primer arranque en E2E con recorrido guiado', async ({ page }, info) => {
  test.skip(info.project.name !== 'escritorio', 'el asistente es de un solo uso')
  const status = await (await page.request.get('/api/setup')).json()
  test.skip(!status.pendiente, 'la instalación de prueba ya está configurada (servidor reutilizado)')
  const token = readFileSync(process.env.E2E_SETUP_TOKEN!, 'utf8').match(/[0-9a-f]{32}/)![0]
  const email = 'bienvenida@ejemplo.mx'
  const password = 'otra contraseña larga de prueba 2026'

  await page.goto('/bienvenida')
  await page.getByLabel('Token de instalación').fill(token)
  await page.getByLabel('Nombre del consultorio o clínica').fill('Clínica Sintética')
  await page.getByText('Varias personas (clínica o equipo)').click()
  await page.getByText('De extremo a extremo', { exact: true }).click()
  await expect(page.getByRole('radio', { name: 'De extremo a extremo' })).toBeChecked()
  await expect(page.getByRole('checkbox', { name: /segundo factor/ })).toBeChecked()
  await noSeriousViolations(page)
  await focusAlwaysVisible(page, 15)
  await page.getByRole('button', { name: 'Siguiente' }).click()
  await page.getByLabel('Tu nombre').fill('Mariana Sintética')
  await page.getByLabel('Cédula profesional').fill('1234567')
  await page.getByLabel('Correo', { exact: true }).fill(email)
  await page.getByLabel('Contraseña nueva').fill(password)
  await page.getByLabel('Repite la contraseña').fill(password)
  await page.getByRole('button', { name: 'Crear' }).click()
  // Nombre y cédula ya no cambian: se revisan antes de crear la cuenta.
  await expect(page.getByText('no se podrán cambiar después', { exact: false })).toBeVisible()
  await expect(page.getByText('1234567', { exact: true })).toBeVisible()
  await noSeriousViolations(page)
  await page.getByRole('button', { name: 'Son correctos' }).click()

  await expect(page.getByRole('heading', { name: 'Guarda tu llave de recuperación' })).toBeVisible({ timeout: 20_000 })
  await expect(page.getByRole('checkbox')).toBeDisabled()
  await page.getByRole('button', { name: 'Copiar' }).click().catch(() => {}) // sin permiso de portapapeles da igual
  await expect(page.getByRole('checkbox')).toBeDisabled()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Descargar como archivo' }).click()
  await download
  await page.getByText('La guardé en un lugar seguro', { exact: false }).click()
  await expect(page.getByRole('checkbox')).toBeChecked()
  await page.getByRole('button', { name: 'Continuar' }).click()

  await page.getByLabel('Correo', { exact: true }).fill(email)
  await page.getByLabel('Contraseña', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Entrar' }).click()
  // La organización exige segundo factor y aún no tiene uno: se inscribe al entrar.
  const secret = (await page.locator('code.llave-kit').textContent({ timeout: 20_000 }))!.replace(/\s/g, '')
  await page.getByLabel('Código', { exact: true }).fill(totp(secret))
  await page.getByRole('button', { name: 'Activar' }).click()
  await expect(page.getByRole('heading', { name: 'Inicio' })).toBeVisible({ timeout: 20_000 })
  await expect(page.getByRole('alert')).toHaveCount(0) // la entrega E2E la firmó una persona
  const keys = await (await page.request.get('/api/crypto/llaves')).json()
  expect(keys.cifrado).toBe('e2e')
  expect(keys.organizacion.firmado_por).toBe(keys.usuario) // la creó este navegador, no el servidor

  await page.getByRole('button', { name: 'Empezar el recorrido' }).click()
  const balloon = page.getByRole('dialog', { name: /Recorrido: paso/ })
  for (let step = 1; step < 7; step++) {
    await expect(balloon).toContainText(`paso ${step} de 7`)
    await expect(balloon).toBeFocused() // el lector anuncia cada paso y Tab sigue dentro del globo
    await balloon.getByRole('button', { name: 'Siguiente' }).click()
  }
  await noSeriousViolations(page)
  await balloon.getByRole('button', { name: 'Terminar y borrar el ejemplo' }).click()
  await expect(balloon).toHaveCount(0)
  await page.getByRole('link', { name: 'Pacientes', exact: true }).click()
  await expect(page.getByText('Todavía no hay pacientes')).toBeVisible()
})
