import { expect, test, type Page } from '@playwright/test'

import { EMAIL, PASSWORD, initialRecoveryKey, signIn, signedIn, totp, noSeriousViolations } from './session'

async function openSettings(page: Page) {
  const menu = page.getByRole('button', { name: 'Menú' })
  if (await menu.isVisible()) await menu.click()
  await page.getByRole('button', { name: 'Configuración' }).click()
}

test('contraseña equivocada: mensaje claro y nada se abre', async ({ page }) => {
  await page.goto('/entrar')
  await noSeriousViolations(page)
  await page.getByLabel('Correo', { exact: true }).fill(EMAIL())
  await page.getByLabel('Contraseña', { exact: true }).fill('no es la contraseña correcta')
  await page.getByRole('button', { name: 'Entrar' }).click()
  await expect(page.getByRole('alert')).toHaveText('Correo o contraseña incorrectos.', { timeout: 20_000 })
})

test('bloqueo por inactividad y desbloqueo sin salir de la sesión', async ({ page }) => {
  await page.clock.install()
  await signedIn(page)
  await page.clock.fastForward('10:01') // MONALI_BLOQUEO_MINUTOS = 10
  await expect(page.getByRole('heading', { name: 'Expiró tu sesión' })).toBeVisible()
  await noSeriousViolations(page)
  await page.getByLabel('Contraseña', { exact: true }).fill('otra cosa')
  await page.getByRole('button', { name: 'Abrir' }).click()
  await expect(page.getByRole('alert')).toHaveText(/^Esa contraseña no abre tus llaves\. Si no la recuerdas/, { timeout: 20_000 })
  await page.getByLabel('Contraseña', { exact: true }).fill(PASSWORD())
  await page.getByRole('button', { name: 'Abrir' }).click()
  await expect(page.getByRole('heading', { name: 'Inicio' })).toBeVisible({ timeout: 20_000 })
})

test('en el bloqueo, quien olvidó su contraseña sale y llega a recuperar con su kit', async ({ page }) => {
  await signedIn(page)
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Expiró tu sesión' })).toBeVisible()
  await page.getByRole('link', { name: 'Olvidé mi contraseña' }).click()
  await expect(page.getByRole('heading', { name: 'Recuperar con tu kit' })).toBeVisible()
  await expect(page).toHaveURL(/\/recuperar$/)
  // Salió de verdad: sin sesión, la app manda a entrar en lugar de al bloqueo.
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Iniciar sesión' })).toBeVisible()
})

test('recargar la página cierra las llaves', async ({ page }) => {
  await signedIn(page)
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Expiró tu sesión' })).toBeVisible()
})

test('activar la app de autenticación y entrar con el código; luego quitarla', async ({ page }) => {
  await signedIn(page)
  await openSettings(page)
  await page.getByRole('tab', { name: 'Mi cuenta' }).click()
  await expect(page.getByRole('heading', { name: 'Mi cuenta' })).toBeVisible()
  await expect(page.getByLabel('Tu huella de firma')).toHaveText(/^([0-9a-f]{4} ){7}[0-9a-f]{4}$/)
  await noSeriousViolations(page)
  await page.getByRole('button', { name: 'Agregar app de autenticación' }).click()
  const secret = (await page.locator('code.llave-kit').textContent())!.replace(/\s/g, '')
  await page.getByLabel('Código', { exact: true }).fill(totp(secret))
  await page.getByRole('button', { name: 'Activar' }).click()
  await expect(page.getByText('App de autenticación', { exact: true })).toBeVisible()
  // Tener un factor no basta: se pide al entrar solo con la casilla encendida.
  const ask = page.getByLabel('Pedir segundo factor al entrar')
  await expect(ask).not.toBeChecked()
  await ask.click() // se marca cuando responde el servidor
  await expect(ask).toBeChecked()

  // Salir y volver: ahora pide el segundo paso. Salir está en el riel y pide confirmación.
  await page.keyboard.press('Escape')
  const salir = page.getByRole('button', { name: 'Salir' })
  if (!(await salir.isVisible())) await page.getByRole('button', { name: 'Menú' }).click() // celular: el menú pudo quedar abierto
  await salir.click()
  const confirm = page.getByRole('dialog', { name: '¿Salir de Monali?' })
  await noSeriousViolations(page)
  await confirm.getByRole('button', { name: 'Salir' }).click()
  await signIn(page, { goto: false }) // "Salir" ya lleva a /entrar
  await expect(page.getByRole('heading', { name: 'Segundo paso' })).toBeVisible({ timeout: 20_000 })
  await noSeriousViolations(page)
  await page.getByLabel('Código', { exact: true }).fill('000000')
  await page.getByRole('button', { name: 'Verificar' }).click()
  await expect(page.getByRole('alert')).toHaveText('Ese código no es correcto o ya se usó.')
  // El código del intervalo actual ya se usó al activar: va el siguiente. Si la máquina está lenta
  // y el intervalo cambió entretanto, se intenta con el de después (django-otp acepta ±1).
  for (const offset of [1, 2]) {
    await page.waitForTimeout(2_500) // django-otp frena el intento siguiente a uno fallido (fuerza bruta)
    await page.getByLabel('Código', { exact: true }).fill(totp(secret, offset))
    await page.getByRole('button', { name: 'Verificar' }).click()
    const done = await page
      .getByRole('heading', { name: 'Inicio' })
      .waitFor({ timeout: 10_000 })
      .then(() => true)
      .catch(() => false)
    if (done) break
  }
  await expect(page.getByRole('heading', { name: 'Inicio' })).toBeVisible({ timeout: 20_000 })

  // Dejar la cuenta como estaba para las demás pruebas.
  await openSettings(page)
  await page.getByRole('tab', { name: 'Mi cuenta' }).click()
  await page.getByRole('button', { name: 'Quitar' }).click()
  await page.getByRole('button', { name: 'Quitar' }).click()
  await expect(page.getByText('Todavía no tienes un segundo factor')).toBeVisible()
})

test('la bienvenida no se repite en una instalación ya configurada', async ({ page }) => {
  await page.goto('/bienvenida')
  await expect(page).toHaveURL(/\/entrar$/)
  await expect(page.getByRole('heading', { name: 'Iniciar sesión' })).toBeVisible()
  await noSeriousViolations(page)
})

test('una invitación inválida lo dice claro', async ({ page }) => {
  await page.goto('/invitacion/no-existe')
  await expect(page.getByRole('alert')).toContainText('no existe, ya se usó o venció')
  await noSeriousViolations(page)
})

test('recuperar con el kit: contraseña nueva y kit nuevo', async ({ page }, info) => {
  test.skip(info.project.name !== 'escritorio', 'cambia el kit: una sola vez por corrida')
  await page.goto('/recuperar')
  await noSeriousViolations(page)
  await page.getByLabel('Correo', { exact: true }).fill(EMAIL())
  await page.getByLabel('Llave de recuperación').fill(initialRecoveryKey())
  await page.getByRole('button', { name: 'Seguir' }).click()
  await expect(page.getByRole('heading', { name: 'Elige una contraseña nueva' })).toBeVisible({ timeout: 20_000 })
  // La misma contraseña de siempre sirve (lo que cambia es el kit); débil no.
  await page.getByLabel('Contraseña nueva').fill('mariposa')
  await expect(page.getByText(/fácil de adivinar|al menos 12/)).toBeVisible()
  await page.getByLabel('Contraseña nueva').fill(PASSWORD())
  await page.getByLabel('Repite la contraseña').fill(PASSWORD())
  await expect(page.getByText('Contraseña fuerte.')).toBeVisible()
  await page.getByRole('button', { name: 'Guardar contraseña' }).click()
  await expect(page.getByRole('heading', { name: 'Guarda tu llave de recuperación' })).toBeVisible({ timeout: 20_000 })
  await noSeriousViolations(page)
  const continuar = page.getByRole('button', { name: 'Continuar' })
  await expect(continuar).toBeDisabled()
  await expect(page.getByRole('checkbox')).toBeDisabled() // sin descargar ni imprimir, no se confirma
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Descargar como archivo' }).click()
  await download
  await page.getByText('La guardé en un lugar seguro').click()
  await continuar.click()
  await signedIn(page) // sigue entrando y abre las mismas llaves
})

test('cambiar la contraseña con la actual y volver a la anterior (ASVS B-01)', async ({ page }) => {
  await signedIn(page)
  await openSettings(page)
  await page.getByRole('tab', { name: 'Mi cuenta' }).click()
  const change = async (current: string, next: string) => {
    await page.getByLabel('Contraseña actual', { exact: true }).fill(current)
    await page.getByLabel('Contraseña nueva').fill(next)
    await page.getByLabel('Repite la contraseña').fill(next)
    await page.getByRole('button', { name: 'Cambiar contraseña' }).click()
    const listo = page.locator('.toast-exito', { hasText: 'Contraseña cambiada.' })
    await expect(listo).toBeVisible({ timeout: 20_000 })
    // Se cierra: si siguiera a la vista, el cambio siguiente lo daría por hecho antes de tiempo.
    await listo.getByRole('button', { name: 'Cerrar' }).click()
    await expect(listo).toHaveCount(0)
  }
  const other = 'una contraseña temporal distinta 2026'
  await page.getByLabel('Contraseña actual', { exact: true }).fill('no es la actual')
  await page.getByLabel('Contraseña nueva').fill(other)
  await page.getByLabel('Repite la contraseña').fill(other)
  await page.getByRole('button', { name: 'Cambiar contraseña' }).click()
  await expect(page.getByText('La contraseña actual no es correcta.')).toBeVisible({ timeout: 20_000 })
  await change(PASSWORD(), other)
  await noSeriousViolations(page)
  await change(other, PASSWORD()) // abrir la privada con la nueva prueba que quedó bien envuelta
})

test('ver las sesiones abiertas y cerrar las demás (ASVS B-03)', async ({ page, browser }) => {
  const otherContext = await browser.newContext()
  const other = await otherContext.newPage()
  await signedIn(other)
  await signedIn(page)
  await openSettings(page)
  await page.getByRole('tab', { name: 'Mi cuenta' }).click()
  await expect(page.getByRole('heading', { name: 'Sesiones abiertas' })).toBeVisible()
  await expect(page.getByText('Este navegador')).toBeVisible()
  await noSeriousViolations(page)
  await page.getByRole('button', { name: 'Cerrar las demás sesiones' }).click()
  await expect(page.getByText(/Se cerr(ó|aron) \d+ sesi/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Cerrar las demás sesiones' })).toHaveCount(0)
  // La otra pestaña pierde la sesión en su siguiente petición al servidor.
  expect((await other.request.get('/api/auth/me')).status()).toBe(401)
  await otherContext.close()
})

test('agregar una passkey y entrar con ella; luego quitarla', async ({ page, context }, info) => {
  test.skip(info.project.name !== 'escritorio', 'el flujo no cambia con la pantalla')
  // Autenticador virtual de Chromium (DevTools → WebAuthn): firma como una llave real.
  const cdp = await context.newCDPSession(page)
  await cdp.send('WebAuthn.enable')
  await cdp.send('WebAuthn.addVirtualAuthenticator', {
    options: { protocol: 'ctap2', transport: 'internal', hasResidentKey: true, hasUserVerification: true, isUserVerified: true },
  })
  // WebAuthn no acepta una IP como RP ID: esta prueba entra por localhost.
  await page.goto(`http://localhost:${process.env.E2E_PORT}/entrar`)
  await signedIn(page, { goto: false })
  await openSettings(page)
  await page.getByRole('tab', { name: 'Mi cuenta' }).click()
  await page.getByRole('button', { name: 'Agregar llave de acceso (passkey)' }).click()
  await expect(page.getByText('Llave de acceso', { exact: true })).toBeVisible()
  const ask = page.getByLabel('Pedir segundo factor al entrar')
  await ask.click()
  await expect(ask).toBeChecked()

  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Salir' }).click()
  await page.getByRole('dialog', { name: '¿Salir de Monali?' }).getByRole('button', { name: 'Salir' }).click()
  await signIn(page, { goto: false })
  await expect(page.getByRole('heading', { name: 'Segundo paso' })).toBeVisible({ timeout: 20_000 })
  await page.getByRole('button', { name: 'Usar mi llave de acceso (passkey)' }).click()
  await expect(page.getByRole('heading', { name: 'Inicio' })).toBeVisible({ timeout: 20_000 })

  // Dejar la cuenta como estaba para las demás pruebas.
  await openSettings(page)
  await page.getByRole('tab', { name: 'Mi cuenta' }).click()
  await page.getByRole('button', { name: 'Quitar' }).click()
  await page.getByRole('button', { name: 'Quitar' }).click()
  await expect(page.getByText('Todavía no tienes un segundo factor')).toBeVisible()
})
