import { expect, test, type Page, type TestInfo } from '@playwright/test'

import { fillDate, fillTime, focusAlwaysVisible, go, newPatient, noSeriousViolations, shot, signedIn } from './session'

// Fase 8d: aplicar una prueba es una cita. La prueba no depende del orden de los
// archivos: crea su propia sala, horario y tipo de cita. Los tipos se llaman «Tamizaje …» para
// ordenarse después de «Sesión …», que otra prueba usa como el primer tipo activo.

/** Sufijo propio de cada intento: la base es una sola y el reintento encuentra lo que dejó el anterior. */
const attempt = (info: TestInfo) => (info.retry ? `${info.project.name} intento ${info.retry + 1}` : info.project.name)
/** Una hora libre por dispositivo e intento. */
const slot = (info: TestInfo, minutes: string) => `${String((info.project.name === 'escritorio' ? 9 : 11) + info.retry).padStart(2, '0')}:${minutes}`

const today = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Mexico_City' }).format(new Date())

/** Sala y horario de lunes a domingo (si ya existían de otra corrida, se reemplazan igual). */
async function readyToBook(page: Page, project: string) {
  await go(page, '/?ajustes=organizacion')
  const place = page.getByRole('region', { name: `Pruebas ${project}`, exact: true })
  // isVisible no espera: sin esto, si la lista aún no llega se crea un consultorio repetido.
  await page.waitForLoadState('networkidle')
  if (!(await place.isVisible())) {
    await page.getByRole('button', { name: 'Agregar consultorio' }).click()
    await page.getByLabel('Consultorio nuevo').fill(`Pruebas ${project}`)
    await page.getByRole('button', { name: 'Agregar consultorio' }).click()
    await place.getByRole('button', { name: `Editar Pruebas ${project}` }).click()
    await place.getByRole('button', { name: 'Nueva sala' }).click()
    await place.getByLabel('Sala nueva').fill('Sala de pruebas')
    await place.getByRole('button', { name: 'Agregar sala' }).click()
    await expect(place.getByText('Sala de pruebas')).toBeVisible()
  }
  await go(page, '/?ajustes=horario')
  const removeRule = page.getByRole('button', { name: /^Quitar (Lunes|Martes|Miércoles|Jueves|Viernes|Sábado|Domingo) de/ })
  while ((await removeRule.count()) > 0) await removeRule.first().click()
  for (let i = 0; i < 7; i++) await page.getByRole('button', { name: 'Agregar horario' }).click()
  await page.getByRole('button', { name: 'Guardar horario' }).click()
  await expect(page.getByText('Horario guardado.')).toBeVisible()
}

async function testType(page: Page, name: string, test: string, modality: 'presencial' | 'en_linea') {
  await go(page, '/?ajustes=tipos')
  await page.waitForLoadState('networkidle')
  if (await page.getByRole('cell', { name: new RegExp(`^${name}`) }).isVisible()) return
  await page.getByRole('button', { name: 'Nuevo tipo de cita' }).click()
  await page.getByLabel('Nombre', { exact: true }).fill(name)
  await page.getByLabel('Duración (minutos)').fill('20')
  await page.getByLabel('Modalidad').selectOption(modality)
  await page.getByLabel('Prueba que se aplica').selectOption({ label: test })
  await noSeriousViolations(page)
  await page.getByRole('button', { name: 'Agregar tipo de cita' }).click()
  const row = page.getByRole('row', { name: new RegExp(`^${name}`) })
  await expect(row.getByRole('cell', { name: test })).toBeVisible()
  // La prueba de un tipo se cambia (o se quita) con el lápiz de su fila.
  for (const choice of ['Ninguna (cita normal)', test]) {
    await page.getByRole('button', { name: `Editar ${name}` }).click()
    await page.getByLabel('Prueba que se aplica').selectOption({ label: choice })
    await page.getByRole('button', { name: 'Guardar cambios' }).click()
    await expect(row.getByRole('cell', { name: choice })).toBeVisible()
  }
}

async function bookToday(page: Page, patient: string, type: string, modality: string, hhmm: string) {
  await newPatient(page)
  const [first, ...rest] = patient.split(' ')
  await page.getByLabel('Nombres').fill(first)
  await page.getByLabel('Apellidos').fill(rest.join(' '))
  await page.getByRole('button', { name: 'Dar de alta' }).click()
  await page.getByRole('button', { name: 'Abrir expediente' }).click() // la cita de prueba necesita expediente
  await expect(page.getByRole('heading', { name: `Expediente de ${patient}` })).toBeVisible()
  await page.goBack()
  await page.getByRole('button', { name: 'Agendar cita' }).click()
  await page.getByLabel('Tipo de cita').selectOption({ label: `${type} (${modality}) – 20 min` })
  await fillDate(page, 'Fecha', today())
  await fillTime(page, 'Hora', hhmm)
  await page.getByRole('dialog').getByRole('button', { name: 'Agendar cita' }).click()
  await expect(page.getByRole('dialog').getByRole('heading', { name: patient })).toBeVisible()
}

const row = (page: Page, patient: string) => page.locator('.plano-hoy .dia-cita, .plano-pasadas .dia-cita', { hasText: patient })

test('cita de prueba presencial: subir el escaneo y capturar el PHQ-9 desde Mi día', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  const project = info.project.name
  const patient = `Ivo Papel ${attempt(info)}`
  const type = `Tamizaje PHQ-9 ${attempt(info)}`
  await signedIn(page)
  await readyToBook(page, attempt(info))
  await testType(page, type, 'PHQ-9 (depresión)', 'presencial')
  await bookToday(page, patient, type, 'Presencial', slot(info, '00'))

  await go(page, '/')
  await row(page, patient).getByRole('link', { name: 'Subir prueba' }).click()
  await expect(page.getByRole('heading', { name: 'PHQ-9 (depresión)', level: 1 })).toBeVisible()
  await page.getByLabel('Archivo de la prueba en papel').setInputFiles({
    name: 'phq9-papel.pdf',
    mimeType: 'application/pdf',
    buffer: Buffer.from('%PDF-1.4\n%%EOF\n'),
  })
  await page.getByRole('button', { name: 'Capturar también las respuestas' }).click()
  const items = page.getByRole('radiogroup')
  await expect(items).toHaveCount(9)
  // Con el teclado: un clic podía caer en la «×» de un aviso que flota encima y el reactivo quedaba sin contestar.
  for (let i = 0; i < 9; i++) await items.nth(i).getByRole('radio', { name: 'Varios días' }).press('Space')
  await expect(page.getByText('9 de 9 contestados')).toBeVisible()
  await noSeriousViolations(page)
  await shot(page, 'prueba-papel', project)
  await page.getByRole('button', { name: 'Guardar resultado' }).click()
  await expect(page.getByText('Resultado guardado en el expediente.')).toBeVisible()

  // En Mi día la cita ya lleva al resultado; en el expediente solo se ve, no se aplica.
  await go(page, '/')
  await expect(row(page, patient).getByRole('link', { name: 'Ver resultado' })).toBeVisible()
  await row(page, patient).getByRole('link', { name: 'Ver resultado' }).click()
  await page.getByRole('tab', { name: 'Pruebas' }).click()
  await expect(page.getByText('Alerta: reactivo 9')).toBeVisible()
  await expect(page.getByText(/en papel/)).toBeVisible()
  await expect(page.getByRole('button', { name: /Descargar archivo/ })).toBeVisible()
  await expect(page.getByText('La gráfica aparece desde la segunda aplicación.')).toBeVisible() // una sola aplicación
  await expect(page.getByRole('button', { name: 'Aplicar' })).toHaveCount(0)
  await noSeriousViolations(page)
  await shot(page, 'pruebas', project)
})

test('cita de prueba en línea: link de un solo uso, sin sesión, al historial', async ({ page, browser }, info) => {
  test.skip(info.project.name === 'celular', 'el link se manda desde la computadora')
  const patient = `Eva Remota ${attempt(info)}`
  const type = `Tamizaje GAD-7 ${attempt(info)}`
  await signedIn(page)
  await readyToBook(page, attempt(info))
  await testType(page, type, 'GAD-7 (ansiedad)', 'en_linea')
  await bookToday(page, patient, type, 'En línea', slot(info, '30'))

  await go(page, '/')
  await row(page, patient).getByRole('button', { name: 'Aplicar prueba' }).click()
  await page.getByRole('menuitem', { name: 'Enviar link al paciente' }).click()
  await page.getByLabel('Caduca en').selectOption({ label: '3 días' })
  await page.getByRole('button', { name: 'Enviar link' }).click()
  const url = await page.getByLabel('Link para el paciente').inputValue()
  expect(url).toMatch(/\/p\/[\w-]{22}$/)
  await expect(page.getByRole('button', { name: /Revocar el link de GAD-7/ })).toBeVisible()
  await noSeriousViolations(page)

  // El paciente: otro contexto, sin cookies de sesión.
  const remote = await (await browser.newContext({ locale: 'es-MX' })).newPage()
  await remote.goto(url)
  await expect(remote.getByRole('heading', { name: 'Cuestionario de tu terapeuta' })).toBeVisible()
  const items = remote.getByRole('radiogroup')
  await expect(items).toHaveCount(7)
  for (let i = 0; i < 7; i++) await items.nth(i).getByText('Varios días').click()
  await noSeriousViolations(remote)
  await remote.getByRole('button', { name: 'Guardar resultado' }).click()
  await expect(remote.getByText(/Tus respuestas se enviaron/)).toBeVisible()
  // Otra vez el mismo link: mensaje amable, sin formulario.
  await remote.goto(url)
  await expect(remote.getByText(/Este link ya no está disponible/)).toBeVisible()
  await expect(remote.getByRole('radiogroup')).toHaveCount(0)
  await remote.context().close()

  await go(page, '/')
  await row(page, patient).getByRole('link', { name: 'Ver resultado' }).click()
  await page.getByRole('tab', { name: 'Pruebas' }).click()
  await expect(page.getByText(/Total: 7 .*remota/)).toBeVisible()
  await expect(page.getByRole('button', { name: /Revocar el link/ })).toHaveCount(0)
})

test('apagar una prueba en mis preferencias', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  await signedIn(page)
  await go(page, '/?ajustes=preferencias')
  const mine = page.getByRole('group', { name: /Pruebas que uso/ })
  // La casilla cambia cuando el servidor confirma: click y esperar, no uncheck().
  await mine.getByLabel('PHQ-9 (depresión)').click()
  await expect(mine.getByLabel('PHQ-9 (depresión)')).not.toBeChecked()
  await noSeriousViolations(page)
  await mine.getByLabel('PHQ-9 (depresión)').click() // deja la instalación de pruebas como estaba
  await expect(mine.getByLabel('PHQ-9 (depresión)')).toBeChecked()
})

test('prueba propia: constructor tipo formulario con vista previa', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  const name = `Ánimo semanal ${info.project.name}`
  await signedIn(page)
  await go(page, '/?ajustes=pruebas')
  await page.getByRole('link', { name: 'Nueva prueba' }).click()
  await page.getByLabel('Nombre de la prueba').fill(name)
  await page.getByLabel('Pregunta 1').fill('¿Dormiste bien?')
  await page.getByLabel('Opción 1').fill('No')
  await page.getByLabel('Opción 2').fill('Sí')
  await page.getByRole('button', { name: 'Agregar pregunta' }).click()
  await page.getByLabel('Pregunta 2').fill('¿Qué te preocupa?')
  await page.getByLabel('Tipo de respuesta').nth(1).selectOption('texto')
  // La vista previa es el mismo formulario que verá quien conteste.
  const preview = page.getByRole('region', { name: 'Vista previa' })
  await expect(preview.getByRole('radiogroup', { name: /¿Dormiste bien\?/ })).toBeVisible()
  await expect(preview.getByLabel(/¿Qué te preocupa\?/)).toBeVisible()
  await noSeriousViolations(page)
  await focusAlwaysVisible(page)
  await page.getByRole('button', { name: 'Crear prueba' }).click()
  await expect(page.getByText('Guardada como versión 1.')).toBeVisible()
  await go(page, '/?ajustes=pruebas')
  await expect(page.getByRole('link', { name })).toBeVisible()
})
