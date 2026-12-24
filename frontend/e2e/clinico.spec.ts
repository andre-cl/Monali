import { expect, test } from '@playwright/test'

import { focusAlwaysVisible, go, newPatient, noSeriousViolations, shot, signedIn } from './session'

test('paciente → expediente → nota con riesgo → firmar → anexo → alerta en el expediente', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  const name = `Sintética ${info.project.name}`
  await signedIn(page)
  await newPatient(page)
  await page.getByLabel('Nombres').fill('Zoe')
  await page.getByLabel('Apellidos').fill(name)
  await page.getByLabel('CURP', { exact: true }).fill('') // el buscador del fondo también dice «CURP»
  await noSeriousViolations(page)
  await page.getByRole('button', { name: 'Dar de alta' }).click()
  await expect(page.getByRole('heading', { name: `Zoe ${name}` })).toBeVisible()
  await noSeriousViolations(page)
  await shot(page, 'ficha', info.project.name)

  await page.getByRole('button', { name: 'Abrir expediente' }).click()
  await expect(page.getByRole('heading', { name: `Expediente de Zoe ${name}` })).toBeVisible()
  await noSeriousViolations(page)
  await focusAlwaysVisible(page)

  await page.getByRole('link', { name: 'Nueva nota' }).click()
  await expect(page.getByRole('heading', { name: `Zoe ${name}`, level: 1 })).toBeVisible()
  await expect(page.getByText(/Creada el/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Negritas' }).first()).toBeVisible()
  await page.getByLabel('Plantilla').selectOption({ label: 'SOAP' })
  // Firmar con huecos: dice todo lo que falta de una vez, antes de preguntar, y lleva a cada campo.
  await page.getByRole('button', { name: 'Firmar nota' }).click()
  const faltan = page.getByRole('alert').filter({ hasText: 'Para firmar, falta llenar 4 campos' })
  await expect(faltan).toBeFocused()
  await expect(page.getByRole('button', { name: 'Sí, firmar' })).toHaveCount(0)
  await faltan.getByRole('link', { name: 'Subjetivo' }).click()
  await expect(page.getByRole('textbox', { name: 'Subjetivo *' })).toBeFocused()
  await expect(page.getByRole('textbox', { name: 'Subjetivo *' })).toHaveAttribute('aria-invalid', 'true')
  await page.getByRole('textbox', { name: 'Subjetivo *' }).fill('Refiere que durmió mejor tres noches.')
  await page.getByRole('textbox', { name: 'Análisis *' }).fill('Menos anticipación ansiosa.')
  await page.getByRole('textbox', { name: 'Plan *' }).fill('Continuar registro de pensamientos.')
  await page.getByRole('radiogroup', { name: 'Riesgo suicida' }).getByText('Sí').click()
  await expect(page.getByText('Para firmar')).toHaveCount(0) // la lista se vacía al llenar
  await expect(page.getByText(/Borrador guardado/)).toBeVisible({ timeout: 10_000 })
  await noSeriousViolations(page)
  await focusAlwaysVisible(page)
  await shot(page, 'nota', info.project.name)

  // Cambiar de plantilla con texto escrito pide confirmar; cancelar no toca nada.
  const plantilla = page.getByLabel('Plantilla')
  const otra = await plantilla.locator('option:not(:checked)').first().getAttribute('value')
  await plantilla.selectOption(otra!)
  await expect(page.locator('section[role=alertdialog]')).toContainText('¿Cambiar de plantilla?')
  await noSeriousViolations(page)
  await page.locator('section[role=alertdialog]').getByRole('button', { name: 'Cancelar' }).click()
  await expect(plantilla.locator('option:checked')).toHaveText('SOAP')
  await expect(page.getByRole('textbox', { name: 'Plan *' })).toContainText('Continuar registro de pensamientos.')

  await page.getByRole('button', { name: 'Firmar nota' }).click()
  await page.getByRole('button', { name: 'Sí, firmar' }).click()
  await expect(page.getByText(/Nota firmada \(/)).toBeFocused() // arriba y anunciada, no fuera de pantalla
  await expect(page.getByText(/Firmada el/)).toBeVisible()
  await expect(page.getByText('Firma verificada')).toBeVisible()
  await expect(page.getByText('Alerta: Riesgo suicida')).toBeVisible()
  await expect(page.getByText('Sí · alerta')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Firmar nota' })).toHaveCount(0) // ya no cambia

  await page.getByLabel('Texto del anexo').fill('Aclaración: la tarea era diaria.')
  await page.getByRole('button', { name: 'Agregar anexo con fecha de hoy' }).click()
  await expect(page.getByText('Aclaración: la tarea era diaria.')).toBeVisible()
  await noSeriousViolations(page)
  await shot(page, 'nota-firmada', info.project.name)
  await page.getByRole('button', { name: 'Volver' }).click()
  await expect(page.getByText('Firma verificada')).toBeVisible()
  await shot(page, 'expediente', info.project.name)

  // Inicio es un tablero de un vistazo: las alertas viven en el expediente, no ahí.
  await go(page, '/')
  await expect(page.getByRole('heading', { name: 'Inicio', level: 1 })).toBeVisible()
  await expect(page.getByText('Alertas en la última nota')).toHaveCount(0)
})

test('descartar un borrador pide confirmar en una ventana flotante', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  const name = `Descarte ${info.project.name} ${Date.now() % 100_000}`
  await signedIn(page)
  await newPatient(page)
  await page.getByLabel('Nombres').fill('Ana')
  await page.getByLabel('Apellidos').fill(name)
  await page.getByRole('button', { name: 'Dar de alta' }).click()
  await page.getByRole('button', { name: 'Abrir expediente' }).click()
  await page.getByRole('link', { name: 'Nueva nota' }).click()
  await page.getByLabel('Plantilla').selectOption({ label: 'SOAP' })
  await page.getByRole('textbox', { name: 'Subjetivo *' }).fill('Borrador para descartar.')
  await expect(page.getByText(/Borrador guardado/)).toBeVisible({ timeout: 10_000 })
  await page.getByRole('button', { name: 'Descartar borrador' }).click()
  const dialog = page.locator('section[role=alertdialog]')
  await expect(dialog).toContainText('¿Descartar este borrador?')
  await noSeriousViolations(page)
  await shot(page, 'descartar', info.project.name)
  await dialog.getByRole('button', { name: 'Descartar borrador' }).click()
  await expect(page.getByRole('heading', { name: `Expediente de Ana ${name}` })).toBeVisible()
  await expect(page.getByText('Borrador para descartar.')).toHaveCount(0)
})

test('un borrador guardado aparece en la lista al volver al expediente', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  const name = `Borrador ${info.project.name} ${Date.now() % 100_000}`
  await signedIn(page)
  await newPatient(page)
  await page.getByLabel('Nombres').fill('Ana')
  await page.getByLabel('Apellidos').fill(name)
  await page.getByRole('button', { name: 'Dar de alta' }).click()
  await page.getByRole('button', { name: 'Abrir expediente' }).click()
  await expect(page.getByText('Sin notas todavía.')).toBeVisible() // la lista ya está en caché, vacía
  await page.getByRole('link', { name: 'Nueva nota' }).click()
  await page.getByLabel('Plantilla').selectOption({ label: 'SOAP' })
  await page.getByRole('textbox', { name: 'Subjetivo *' }).fill('Borrador que debe verse.')
  await expect(page.getByText(/Borrador guardado/)).toBeVisible({ timeout: 10_000 })
  await page.getByRole('button', { name: 'Volver' }).click()
  await expect(page.getByText('Borrador que debe verse.')).toBeVisible()
})

test('el expediente abre en Resumen: lo último de cada categoría, cada título lleva a su pestaña', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  const name = `Resumen ${info.project.name} ${Date.now() % 100_000}`
  await signedIn(page)
  await newPatient(page)
  await page.getByLabel('Nombres').fill('Ines')
  await page.getByLabel('Apellidos').fill(name)
  await page.getByRole('button', { name: 'Dar de alta' }).click()
  await page.getByRole('button', { name: 'Abrir expediente' }).click()
  await expect(page.getByRole('tab', { name: 'Resumen' })).toHaveAttribute('aria-selected', 'true')
  await expect(page.getByRole('button', { name: 'Tareas' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Consentimientos' })).toBeVisible()
  await page.getByRole('link', { name: 'Nueva nota' }).click()
  await page.getByLabel('Plantilla').selectOption({ label: 'SOAP' })
  await page.getByRole('textbox', { name: 'Subjetivo *' }).fill('Lo último que se escribió.')
  await expect(page.getByText(/Borrador guardado/)).toBeVisible({ timeout: 10_000 })
  await page.getByRole('button', { name: 'Volver' }).click()
  const resumen = page.getByRole('tabpanel', { name: 'Resumen' })
  await expect(resumen.getByText('Lo último que se escribió.')).toBeVisible()
  await noSeriousViolations(page)
  await resumen.getByRole('button', { name: 'Notas' }).click()
  await expect(page.getByRole('tab', { name: 'Notas' })).toHaveAttribute('aria-selected', 'true')
  // Volver regresa a donde estabas (la ficha del paciente), no a una ruta fija.
  await page.getByRole('button', { name: 'Volver' }).click()
  await expect(page.getByRole('heading', { name: `Ines ${name}` })).toBeVisible()
})

test('con expediente, la ficha lleva a él; abrir otro se confirma', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  const name = `Otro ${info.project.name} ${Date.now() % 100_000}`
  await signedIn(page)
  await newPatient(page)
  await page.getByLabel('Nombres').fill('Eva')
  await page.getByLabel('Apellidos').fill(name)
  await page.getByRole('button', { name: 'Dar de alta' }).click()
  await page.getByRole('button', { name: 'Abrir expediente' }).click()
  await expect(page.getByRole('heading', { name: `Expediente de Eva ${name}` })).toBeVisible()
  await page.goBack()
  // Ya no se ofrece «Abrir expediente»: eso creaba un duplicado al querer solo entrar.
  await expect(page.getByRole('button', { name: 'Abrir expediente' })).toHaveCount(0)
  await expect(page.getByText('0 notas')).toBeVisible()
  // Un solo expediente individual por paciente: no hay «Abrir otro».
  await expect(page.getByRole('button', { name: 'Abrir otro expediente' })).toHaveCount(0)
  await noSeriousViolations(page)
  // Con un solo expediente, el botón es el único acceso: sin el enlace repetido.
  await expect(page.getByRole('link', { name: /Expediente desde/ })).toHaveCount(0)
  await page.getByRole('link', { name: 'Ver expediente' }).click()
  await expect(page.getByRole('heading', { name: `Expediente de Eva ${name}` })).toBeVisible()
  // Lo de cada sesión primero; la ficha clínica después.
  await expect(page.getByRole('tab')).toHaveText([
    'Resumen',
    'Notas',
    'Pruebas',
    'Para la siguiente sesión',
    'Tareas',
    'Adjuntos',
    'Historia clínica',
    'Diagnósticos',
    'Medicación',
    'Consentimientos',
    'Contactos de emergencia',
  ])
})

test('consentimiento en sesión: texto con el nombre, trazo, vigente y revocado (fase 9b)', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  const name = `Consiente ${info.project.name} ${Date.now() % 100_000}`
  await signedIn(page)
  await newPatient(page)
  await page.getByLabel('Nombres').fill('Iris')
  await page.getByLabel('Apellidos').fill(name)
  await page.getByRole('button', { name: 'Dar de alta' }).click()
  await page.getByRole('button', { name: 'Abrir expediente' }).click()
  await page.getByRole('tab', { name: 'Consentimientos' }).click()
  await expect(page.getByText('Sin consentimientos firmados.')).toBeVisible()
  await page.getByRole('button', { name: 'Firmar en sesión' }).click()
  await page.getByRole('button', { name: /Plantilla$/ }).click()
  await page.getByRole('option', { name: 'Consentimiento informado para psicoterapia' }).click()
  // El paciente lee el texto ya con su nombre.
  await expect(page.locator('.consentimiento').getByText(`Iris ${name}`)).toBeVisible()
  await page.getByLabel('Nombre completo de quien consiente').fill(`Iris ${name}`)
  const pad = page.getByRole('img', { name: 'Firma trazada (opcional)' })
  await pad.scrollIntoViewIfNeeded()
  const box = (await pad.boundingBox())!
  await page.mouse.move(box.x + 20, box.y + 40)
  await page.mouse.down()
  await page.mouse.move(box.x + 120, box.y + 60, { steps: 5 })
  await page.mouse.up()
  await noSeriousViolations(page)
  await page.getByRole('button', { name: 'Acepto y firmo' }).click()
  await expect(page.getByText(/en sesión · .* · vigente/)).toBeVisible()
  await page.getByRole('button', { name: 'Ver', exact: true }).click()
  await expect(page.getByText('El texto es el mismo que se firmó.')).toBeVisible()
  await expect(page.getByRole('img', { name: `Firma trazada de Iris ${name}` })).toBeVisible()
  await shot(page, 'consentimiento', info.project.name)
  await page.getByRole('button', { name: 'Revocar' }).click()
  await expect(page.getByText(/revocado el/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Revocar' })).toHaveCount(0)
})

test('consentimiento por link: sin sesión, el nombre que escribe, íntegro y el link ya no sirve (fase 9c)', async ({ page, browser }, info) => {
  test.skip(info.project.name === 'celular', 'el link se manda desde la computadora')
  const name = `Link ${info.project.name} ${Date.now() % 100_000}`
  await signedIn(page)
  await newPatient(page)
  await page.getByLabel('Nombres').fill('Iris')
  await page.getByLabel('Apellidos').fill(name)
  await page.getByRole('button', { name: 'Dar de alta' }).click()
  await page.getByRole('button', { name: 'Abrir expediente' }).click()
  await page.getByRole('tab', { name: 'Consentimientos' }).click()
  await page.getByRole('button', { name: 'Enviar link para firmar' }).click()
  await page.getByRole('button', { name: /Plantilla$/ }).click()
  await page.getByRole('option', { name: 'Consentimiento informado para psicoterapia' }).click()
  await page.getByRole('button', { name: 'Crear link' }).click()
  const url = await page.getByLabel('Link para el paciente').inputValue()
  expect(url).toMatch(/\/c\/[\w-]{22}$/)
  await page.getByRole('button', { name: 'Listo' }).click()
  await expect(page.getByRole('button', { name: /Revocar el link de Tratamiento/ })).toBeVisible()

  // El paciente: otro contexto, sin cookies de sesión.
  const remote = await (await browser.newContext({ locale: 'es-MX' })).newPage()
  await remote.goto(url)
  await remote.getByLabel('Nombre completo de quien consiente').fill(`Iris ${name}`)
  await expect(remote.locator('.consentimiento').getByText(`Iris ${name}`)).toBeVisible()
  await noSeriousViolations(remote)
  await remote.getByRole('button', { name: 'Acepto y firmo' }).click()
  await expect(remote.getByText(/Tu consentimiento firmado se envió/)).toBeVisible()
  // Otra vez el mismo link: mensaje amable, sin formulario.
  await remote.goto(url)
  await expect(remote.getByText(/Este link ya no está disponible/)).toBeVisible()
  await expect(remote.getByRole('button', { name: 'Acepto y firmo' })).toHaveCount(0)
  await remote.context().close()

  // El terapeuta vuelve al expediente (sin recargar: cerraría las llaves).
  const record = new URL(page.url()).pathname
  await go(page, '/pacientes')
  await go(page, record)
  await page.getByRole('tab', { name: 'Consentimientos' }).click()
  await expect(page.getByText(/por link · .* · vigente/)).toBeVisible()
  await page.getByRole('button', { name: 'Ver', exact: true }).click()
  await expect(page.getByText('El texto es el mismo que se firmó.')).toBeVisible()
  await expect(page.getByText(`Firmó: Iris ${name}`)).toBeVisible()
  await expect(page.getByText(/Firmado por link desde/)).toBeVisible()
  await noSeriousViolations(page)
})

test('en el celular las pantallas clínicas son de solo lectura', async ({ page }, info) => {
  test.skip(info.project.name !== 'celular')
  await signedIn(page)
  await go(page, '/pacientes')
  await expect(page.getByRole('heading', { name: 'Pacientes' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Nuevo paciente' })).toHaveCount(0)
  await noSeriousViolations(page)
})

test('diagnósticos: botones en una columna y lo agregado fijo a la derecha al bajar', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular va en una sola columna')
  const name = `Diagnóstico ${info.project.name} ${Date.now() % 100_000}`
  await signedIn(page)
  await newPatient(page)
  await page.getByLabel('Nombres').fill('Ana')
  await page.getByLabel('Apellidos').fill(name)
  await page.getByRole('button', { name: 'Dar de alta' }).click()
  await page.getByRole('button', { name: 'Abrir expediente' }).click()
  await page.getByRole('tab', { name: 'Diagnósticos' }).click()
  await page.getByRole('button', { name: 'Editar' }).click()
  await page.getByRole('searchbox', { name: /catálogo CIE/ }).fill('trastorno')
  const agregar = page.getByRole('button', { name: 'Agregar', exact: true })
  await expect(agregar.nth(3)).toBeVisible()
  // Con descripciones largas o cortas, todos los «Agregar» terminan en el mismo borde.
  const bordes = await agregar.evaluateAll((bs) => bs.map((b) => Math.round(b.getBoundingClientRect().right)))
  expect(new Set(bordes).size).toBe(1)
  for (const i of [0, 1, 2]) await agregar.nth(i).click()
  const agregados = page.getByRole('region', { name: 'Diagnósticos agregados' })
  await expect(agregados.getByRole('button', { name: 'Quitar' })).toHaveCount(3)
  await noSeriousViolations(page)
  await shot(page, 'diagnosticos-editor', info.project.name)
  // Al bajar hasta «Guardar», la lista sigue a la vista.
  await page.getByRole('button', { name: 'Guardar versión nueva' }).scrollIntoViewIfNeeded()
  await expect(agregados).toBeInViewport({ ratio: 1 })
})

test('expediente: panel ancho y centrado; cada diagnóstico en una línea', async ({ page }, info) => {
  test.skip(info.project.name !== 'escritorio', 'en pantallas angostas el nombre largo se parte con naturalidad')
  const name = `Centrado ${info.project.name} ${Date.now() % 100_000}`
  await signedIn(page)
  await newPatient(page)
  await page.getByLabel('Nombres').fill('Ana')
  await page.getByLabel('Apellidos').fill(name)
  await page.getByRole('button', { name: 'Dar de alta' }).click()
  await page.getByRole('button', { name: 'Abrir expediente' }).click()
  await page.getByRole('tab', { name: 'Diagnósticos' }).click()
  await page.getByRole('button', { name: 'Editar' }).click()
  await page.getByRole('searchbox', { name: /catálogo CIE/ }).fill('trastorno')
  const agregar = page.getByRole('button', { name: 'Agregar', exact: true })
  await expect(agregar.nth(3)).toBeVisible()
  for (const i of [0, 1, 2]) await agregar.nth(i).click()
  await page.getByRole('button', { name: 'Guardar versión nueva' }).click()
  const items = page.locator('.panel .lista-simple li > span')
  await expect(items).toHaveCount(3)
  // Clave y nombre en un renglón.
  const lineas = await items.evaluateAll((ss) => ss.map((s) => s.getBoundingClientRect().height / parseFloat(getComputedStyle(s).lineHeight)))
  for (const l of lineas) expect(l).toBeLessThan(1.5)
  // El panel queda centrado en el área de trabajo.
  const [izq, der] = await page.locator('.panel').evaluate((p) => {
    const r = p.getBoundingClientRect()
    const c = p.parentElement!.getBoundingClientRect()
    return [r.left - c.left, c.right - r.right]
  })
  expect(Math.abs(izq - der)).toBeLessThanOrEqual(2)
  await noSeriousViolations(page)
  await shot(page, 'diagnosticos-vista', info.project.name)
})

test('resumen: muchos diagnósticos hacen scroll propio y no empujan la última fila', async ({ page }, info) => {
  test.skip(info.project.name !== 'escritorio', 'en pantallas angostas la rejilla es una columna y se recorre con scroll')
  const name = `Resumen ${info.project.name} ${Date.now() % 100_000}`
  await signedIn(page)
  await newPatient(page)
  await page.getByLabel('Nombres').fill('Ana')
  await page.getByLabel('Apellidos').fill(name)
  await page.getByRole('button', { name: 'Dar de alta' }).click()
  await page.getByRole('button', { name: 'Abrir expediente' }).click()
  await page.getByRole('tab', { name: 'Diagnósticos' }).click()
  await page.getByRole('button', { name: 'Editar' }).click()
  await page.getByRole('searchbox', { name: /catálogo CIE/ }).fill('trastorno')
  const agregar = page.getByRole('button', { name: 'Agregar', exact: true })
  await expect(agregar).toHaveCount(8) // el buscador muestra 8 resultados
  for (let i = 0; i < 8; i++) await agregar.nth(i).click()
  await page.getByRole('button', { name: 'Guardar versión nueva' }).click()
  await expect(page.locator('.panel .lista-simple li > span')).toHaveCount(8)
  // Monitor de escritorio común: a 1280×800 la cabecera ya deja el resumen fuera, con o sin diagnósticos.
  await page.setViewportSize({ width: 1920, height: 1080 })
  await page.getByRole('tab', { name: 'Resumen' }).click()
  const lista = page.getByRole('list', { name: 'Diagnósticos' })
  await expect(lista.getByRole('listitem')).toHaveCount(8)
  expect(await lista.evaluate((l) => l.scrollHeight > l.clientHeight)).toBe(true)
  await expect(page.getByRole('button', { name: 'Contactos de emergencia' })).toBeInViewport()
  await noSeriousViolations(page)
  await shot(page, 'resumen-diagnosticos', info.project.name)
})

test('resumen: dos filas de cinco; consentimientos y contactos en la primera', async ({ page }, info) => {
  test.skip(info.project.name !== 'escritorio', 'con menos ancho la rejilla sigue con auto-fill')
  await signedIn(page)
  await newPatient(page)
  await page.getByLabel('Nombres').fill('Eva')
  await page.getByLabel('Apellidos').fill(`Filas ${Date.now() % 100_000}`)
  await page.getByRole('button', { name: 'Dar de alta' }).click()
  await page.getByRole('button', { name: 'Abrir expediente' }).click()
  const resumen = page.getByRole('tabpanel', { name: 'Resumen' })
  const bloques = resumen.locator('.resumen-bloque')
  await expect(bloques.getByRole('heading')).toHaveText([
    'Notas', 'Pruebas', 'Para la siguiente sesión', 'Consentimientos', 'Contactos de emergencia',
    'Tareas', 'Adjuntos', 'Historia clínica', 'Diagnósticos', 'Medicación',
  ])
  const tops = await bloques.evaluateAll((els) => els.map((e) => (e as HTMLElement).offsetTop))
  expect(new Set(tops).size).toBe(2)
  expect(tops.slice(0, 5).every((t) => t === tops[0])).toBe(true)
  await noSeriousViolations(page)
  await shot(page, 'resumen-dos-filas', info.project.name)
})
