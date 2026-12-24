import { devices, expect, test } from '@playwright/test'

import { CON_SEMANA, fillDate, fillTime, focusAlwaysVisible, go, newPatient, noSeriousViolations, shot, signedIn, withPanel } from './session'

test('plantillas: compartir, importar, copiar una incluida, armarla como formulario, crear y usar por defecto', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  await signedIn(page)
  await go(page, '/?ajustes=plantillas')
  await expect(page.getByRole('heading', { name: 'Plantillas' })).toBeVisible()
  await noSeriousViolations(page)
  // Compartir baja el YAML; importarlo de vuelta choca con la clave que ya existe.
  const soap = page.getByRole('row', { name: /SOAP/ })
  const download = page.waitForEvent('download')
  await soap.getByRole('button', { name: /Compartir/ }).click()
  const yaml = await download
  expect(yaml.suggestedFilename()).toBe('soap.yaml')
  await expect(page.getByText('Se descargó soap.yaml')).toBeVisible()
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: 'Importar' }).click()
  await (await chooser).setFiles((await yaml.path())!)
  await expect(page.locator('.toast-error', { hasText: "Ya hay una plantilla con la clave 'soap'." })).toBeVisible()
  // En una incluida, «Editar» abre directo su copia.
  await soap.getByRole('link', { name: /Editar/ }).click()

  const name = page.getByRole('textbox', { name: 'Nombre', exact: true })
  await expect(name).toHaveValue('Copia de SOAP')
  await name.fill(`Seguimiento ${info.project.name}`)
  await page.getByRole('button', { name: 'Agregar campo' }).click()
  // El nuevo va al final del constructor (la vista previa también lo llama «Campo N» mientras no tenga etiqueta).
  await page.locator('form.constructor').getByRole('textbox', { name: /^Campo \d+$/ }).last().fill('Ánimo')
  await page.getByLabel('Tipo de campo').last().selectOption({ label: 'Selección' })
  await page.getByRole('textbox', { name: 'Opción 1', exact: true }).fill('Bien')
  await page.getByRole('button', { name: 'Agregar opción' }).click()
  await page.getByRole('textbox', { name: 'Opción 2', exact: true }).fill('Mal')
  await page.getByLabel('Marcar alerta si eligen').selectOption({ label: 'Mal' })
  // La vista previa se arma con lo que se va escribiendo.
  await expect(page.getByRole('combobox', { name: 'Ánimo' })).toContainText('Mal')
  await noSeriousViolations(page)
  await shot(page, 'plantilla', info.project.name)
  await page.getByRole('button', { name: 'Crear plantilla' }).click()
  await expect(page.getByText('Guardada como versión 1.')).toBeVisible()
  await page.getByText('Ver el YAML (para compartirla)').click()
  await expect(page.locator('pre')).toContainText('etiqueta: Ánimo')

  await go(page, '/?ajustes=plantillas')
  const row = page.getByRole('row', { name: new RegExp(`Seguimiento ${info.project.name}`) })
  await row.getByRole('button', { name: /Usar por defecto/ }).click()
  await expect(row.getByText('Tu predeterminada')).toBeVisible()
  // Que no se quede así para los demás recorridos.
  await page.getByRole('row', { name: /SOAP/ }).getByRole('button', { name: /Usar por defecto/ }).click()
})

/** Mañana en la zona de la clínica (la de monali_init), como 'AAAA-MM-DD'. */
const tomorrow = () =>
  new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Mexico_City', year: 'numeric', month: '2-digit', day: '2-digit' }).format(
    new Date(Date.now() + 86_400_000),
  )

test('canales de aviso: un canal por pestaña, sin salirse del panel', async ({ page }, info) => {
  await signedIn(page)
  await go(page, '/?ajustes=avisos')
  const pestanas = page.getByRole('tablist', { name: 'Canales de aviso' })
  await expect(pestanas.getByRole('tab', { name: 'Registro de avisos' })).toBeVisible()
  await pestanas.getByRole('tab', { name: 'Telegram' }).click()
  // Apagado, el canal no muestra sus campos; aparecen al marcar Activo.
  await expect(page.getByLabel('Token', { exact: true })).toHaveCount(0)
  await page.getByText('Activo', { exact: true }).click()
  await expect(page.getByLabel('Token', { exact: true })).toBeVisible()
  // En fila, como separadores; no en columna como las secciones de Ajustes que las envuelven.
  const [correo, telegram] = [await pestanas.getByRole('tab').nth(0).boundingBox(), await pestanas.getByRole('tab').nth(1).boundingBox()]
  expect(correo?.y).toBe(telegram?.y)
  // En el celular la fila se desliza dentro del panel, no empuja la página a los lados.
  const panel = page.locator('.ajustes-panel')
  expect(await panel.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
  await noSeriousViolations(page)
  await shot(page, 'avisos', info.project.name)
  // En pantallas grandes (1080p y 4k) todas las pestañas caben en un solo renglón, sin deslizar.
  if (info.project.name !== 'escritorio') return
  for (const [width, height] of [[1920, 1080], [3840, 2160]]) {
    await page.setViewportSize({ width, height })
    // En 4k todo crece 1.5× (letra raíz de 16 a 24 px), íconos incluidos; si no, se ve diminuto.
    const escala = width / 1920 === 2 ? 1.5 : 1
    expect(await page.evaluate(() => getComputedStyle(document.documentElement).fontSize)).toBe(`${16 * escala}px`)
    const icono = await page.locator('svg[viewBox="0 0 24 24"]:visible').first().boundingBox()
    expect(icono?.width).toBeCloseTo(20 * escala, 0)
    const ys = await pestanas.getByRole('tab').evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().y)))
    expect(new Set(ys).size).toBe(1)
    expect(await pestanas.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
    await shot(page, `avisos-${height}p`, info.project.name)
  }
})

test('agenda: tipo de cita, horario, enlace iCal, serie desde la ficha, mover y cancelar', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  const project = info.project.name
  const hour = project === 'escritorio' ? '10' : '13' // cada proyecto en su hueco
  const shown = String(Number(hour) % 12 || 12) // en pantalla, «auto» en es-MX es 12 h (10 → 10, 13 → 1)
  await signedIn(page)

  await go(page, '/agenda?ajustes=tipos')
  const ajustes = page.getByRole('dialog', { name: 'Configuración' })
  await expect(ajustes.getByRole('heading', { name: 'Tipos de cita' })).toBeVisible()
  await page.getByRole('button', { name: 'Nuevo tipo de cita' }).click()
  await page.getByLabel('Nombre', { exact: true }).fill(`Sesión en línea ${project}`)
  await page.getByLabel('Modalidad').selectOption('ambas')
  await page.getByLabel('Precio').fill('700')
  // El color se elige en una ventana propia (la nativa no sigue el tema).
  await page.getByRole('button', { name: /^Color/ }).click()
  const colorWindow = page.getByRole('dialog', { name: /^Color/ })
  await colorWindow.getByRole('option', { name: /Verde/ }).click()
  await noSeriousViolations(page)
  await shot(page, 'agenda-color', project)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('button', { name: /^Color/ })).toContainText('#2D6A3E')
  await page.getByRole('button', { name: 'Agregar tipo de cita' }).click()
  await expect(page.getByRole('cell', { name: `Sesión en línea ${project}`, exact: true })).toBeVisible()

  // Horario de lunes a domingo, 9 a 18 (si ya lo tenía de otra corrida, se reemplaza igual).
  await ajustes.getByRole('tab', { name: 'Horario semanal' }).click()
  await expect(ajustes.getByRole('heading', { name: 'Horario semanal', level: 1 })).toBeVisible()
  const removeRule = page.getByRole('button', { name: /^Quitar (Lunes|Martes|Miércoles|Jueves|Viernes|Sábado|Domingo) de/ })
  while ((await removeRule.count()) > 0) await removeRule.first().click()
  for (let i = 0; i < 7; i++) await page.getByRole('button', { name: 'Agregar horario' }).click()
  await page.getByRole('button', { name: 'Guardar horario' }).click()
  await expect(page.getByText('Horario guardado.')).toBeVisible()

  await page.getByRole('button', { name: 'Crear enlace' }).click()
  await expect(page.getByLabel('Enlace del calendario')).toHaveValue(/\/api\/agenda\/ical\/.+\.ics$/)
  await noSeriousViolations(page)
  await shot(page, 'agenda-ajustes', project)
  await page.getByRole('button', { name: 'Desactivar enlace' }).click()
  await expect(page.getByText('El enlace anterior ya no funciona.')).toBeVisible()

  await newPatient(page)
  await page.getByLabel('Nombres').fill('Iris')
  await page.getByLabel('Apellidos').fill(`Agenda ${project}`)
  await page.getByLabel('Tiene enlace fijo para sesiones en línea').check()
  await page.getByLabel(/^Enlace fijo/).fill('https://meet.ejemplo.mx/iris')
  await page.getByRole('button', { name: 'Dar de alta' }).click()
  await page.getByRole('button', { name: 'Agendar cita' }).click()
  // Nueva cita flota sobre la ficha, con el paciente ya elegido.
  await expect(page.getByRole('dialog').getByRole('heading', { name: 'Nueva cita' })).toBeVisible()
  await expect(page.getByLabel('Paciente', { exact: true })).toHaveValue(`Iris Agenda ${project}`)
  await page.getByLabel('Tipo de cita').selectOption({ label: `Sesión en línea ${project} (Presencial o en línea) – 50 min` })
  await fillDate(page, 'Fecha', tomorrow())
  await fillTime(page, 'Hora', `${hour}:00`)
  await page.getByLabel('Sala').selectOption({ label: 'En línea' }) // el tipo se da de las dos formas
  await page.getByLabel('Repetir').selectOption('semanal')
  await page.getByLabel('Número de citas (2 a 52)').fill('3')
  await noSeriousViolations(page)
  await page.getByRole('button', { name: 'Agendar 3 citas' }).click()
  // La confirmación flota abajo al centro, en verde.
  await expect(page.locator('.toast-exito', { hasText: 'Citas creadas.' })).toBeVisible()

  // La cita se abre flotando: el calendario y las salas siguen al fondo.
  const panel = page.getByRole('dialog')
  await expect(panel.getByRole('heading', { name: `Iris Agenda ${project}` })).toBeVisible()
  // El nombre es el enlace a la ficha.
  await expect(panel.getByRole('link', { name: `Iris Agenda ${project}` })).toHaveAttribute('href', /^\/pacientes\/\d+$/)
  await expect(page.locator('aside.contexto').locator('#salas-titulo')).toBeVisible()
  await expect(panel.getByRole('link', { name: 'Abrir la liga de la sesión en línea' })).toHaveAttribute('href', 'https://meet.ejemplo.mx/iris')
  // El fondo queda aria-hidden mientras la ventana está abierta: se busca por clase, no por rol.
  await expect(page.locator('.cita', { hasText: new RegExp(`${shown}:00\\s?[ap]\\.\\s?m\\.–${shown}:50\\s?[ap]\\.\\s?m\\.\\s*Iris Agenda ${project}`) })).toBeVisible()
  await noSeriousViolations(page)
  await shot(page, 'agenda-dia', project)

  await panel.getByRole('button', { name: 'Reagendar' }).click()
  await shot(page, 'agenda-mover', project)
  await fillTime(panel, 'Hora', `${hour}:30`)
  await panel.getByRole('button', { name: 'Guardar cambio' }).click()
  await expect(page.locator('.toast-exito', { hasText: 'Cita movida.' })).toBeVisible()
  await expect(page.locator('.cita', { hasText: new RegExp(`^\\D*${shown}:30\\s?[ap]\\.\\s?m\\.–`) })).toBeVisible()

  await panel.getByRole('button', { name: 'Cancelar las que faltan de la serie' }).click()
  await panel.getByRole('button', { name: 'Sí, cancelar' }).click()
  await expect(page.getByText('Se cancelaron las citas que faltaban de la serie.')).toBeVisible()
  // La X de la esquina cierra la ventana.
  await panel.getByRole('button', { name: 'Cerrar' }).click()
  await expect(panel).toBeHidden()
  await expect(page).not.toHaveURL(/cita=/)

  await page.getByRole('button', { name: 'Semana', exact: true }).click()
  await expect(page.getByText(/^\d+( de \w+)?\s*–\s*\d+ de \w+$/)).toBeVisible()
  await noSeriousViolations(page)
  await shot(page, 'agenda-semana', project)
})

test('reserva en línea: el paciente pide sin cuenta, la agenda aprueba y el paciente confirma con su folio; el widget solo en su dominio (fases 10a a 10c)', async ({ page, browser }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  const project = info.project.name
  const stamp = Date.now() % 100_000
  const kind = `Primera vez ${project} ${stamp}`
  const name = `Reserva ${project} ${stamp}`
  await signedIn(page)

  await go(page, '/agenda?ajustes=tipos')
  const ajustes = page.getByRole('dialog', { name: 'Configuración' })
  await page.getByRole('button', { name: 'Nuevo tipo de cita' }).click()
  await page.getByLabel('Nombre', { exact: true }).fill(kind)
  await page.getByLabel('Modalidad').selectOption('en_linea')
  await page.getByLabel('Reserva en línea').check() // se ofrece desde el alta
  await page.getByRole('button', { name: 'Agregar tipo de cita' }).click()
  await expect(page.getByRole('row', { name: new RegExp(`^${kind}`) }).getByRole('cell', { name: 'Sí' }).first()).toBeVisible()
  await ajustes.getByRole('tab', { name: 'Reservas', exact: true }).click()
  await page.getByLabel('Dirección', { exact: true }).fill(`e2e-${project}`)
  await page.getByRole('button', { name: 'Guardar dirección' }).click()
  await expect(page.getByText('La página de reservas está encendida.')).toBeVisible()
  const url = (await page.getByRole('link', { name: new RegExp(`/r/e2e-${project}$`) }).getAttribute('href'))!
  await noSeriousViolations(page)

  // Horario de lunes a domingo, 9 a 18: siempre hay huecos en los próximos días.
  await ajustes.getByRole('tab', { name: 'Horario semanal' }).click()
  const removeRule = page.getByRole('button', { name: /^Quitar (Lunes|Martes|Miércoles|Jueves|Viernes|Sábado|Domingo) de/ })
  while ((await removeRule.count()) > 0) await removeRule.first().click()
  for (let i = 0; i < 7; i++) await page.getByRole('button', { name: 'Agregar horario' }).click()
  await page.getByRole('button', { name: 'Guardar horario' }).click()
  await expect(page.getByText('Horario guardado.')).toBeVisible()

  // El widget (fase 10c): solo se muestra en el dominio autorizado. Los sitios son páginas falsas
  // que Playwright sirve en otro origen. Chromium las trata como públicas y pide permiso para
  // cargar de 127.0.0.1 (Local Network Access); en producción Monali no está en loopback.
  await ajustes.getByRole('tab', { name: 'Reservas', exact: true }).click()
  await page.getByLabel('Dominios donde se puede incrustar la reserva').fill('http://localhost:9911')
  await page.getByRole('button', { name: 'Guardar reglas' }).click()
  await expect(page.getByText('Reglas guardadas.')).toBeVisible()
  const site = await (await browser.newContext({ locale: 'es-MX', permissions: ['local-network-access'] })).newPage()
  const host = (info.project.use.baseURL ?? '') as string
  await site.context().route(/^http:\/\/localhost:991[12]\//, (route) =>
    route.fulfill({
      contentType: 'text/html',
      body: `<!doctype html><html lang="es"><title>Mi consultorio</title><main><h1>Mi consultorio</h1>
        <script src="${host}/monali-booking.js"></script><monali-booking direccion="e2e-${project}"></monali-booking></main>`,
    }),
  )
  await site.goto('http://localhost:9911/')
  const widget = site.frameLocator('monali-booking iframe')
  await expect(widget.locator('.mes-dia').first()).toBeVisible()
  await expect(site.locator('monali-booking iframe')).toHaveAttribute('title', 'Reservar cita')
  await noSeriousViolations(site)
  await site.goto('http://localhost:9912/')
  // Chromium cambia el iframe bloqueado por frame-ancestors a su página de error.
  await expect.poll(() => site.frames().some((f) => f.url().startsWith('chrome-error://'))).toBe(true)
  await expect(widget.locator('.mes-dia')).toHaveCount(0)
  await site.context().close()

  // El paciente: otro contexto, sin cookies de sesión.
  const remote = await (await browser.newContext({ locale: 'es-MX' })).newPage()
  await remote.goto(url)
  const tipo = remote.getByLabel('Tipo de cita')
  if (await tipo.count()) await tipo.selectOption(`${kind} (En línea) – 50 min`)
  // Primero el día, luego la hora. En el mes siguiente: una cita de hoy estorbaría a las pruebas de Mi día.
  await remote.getByRole('button', { name: 'Mes siguiente' }).click()
  await remote.locator('.mes-dia:enabled').first().click()
  await remote.locator('.reserva-horas button').first().click()
  await remote.getByLabel('Nombres').fill('Iris')
  await remote.getByLabel('Apellidos').fill(name)
  await remote.getByLabel('Correo', { exact: true }).fill('iris@example.com')
  await remote.getByLabel('Teléfono').fill('55 1234 5678')
  await noSeriousViolations(remote)
  await shot(remote, 'reserva-publica', project)
  await remote.getByRole('button', { name: 'Continuar' }).click()
  await expect(remote.getByRole('heading', { name: 'Revisa tu cita' })).toBeVisible()
  await remote.getByRole('button', { name: 'Confirmar y pedir cita' }).click()
  await expect(remote.getByText(/Recibimos tu solicitud para el/)).toBeVisible()
  // Folio y código: se muestran una sola vez.
  const folio = (await remote.locator('.reserva-folio dd').nth(0).textContent())!
  const code = (await remote.locator('.reserva-folio dd').nth(1).textContent())!
  expect(code).toMatch(/^\d{6}$/)

  // Desde el celular: la campana de Inicio avisa y la solicitud se aprueba en su ventana, sin salir de Inicio
  // (el resto de la agenda es de solo consulta en el celular).
  const phone = await (await browser.newContext({ ...devices['Pixel 7'], locale: 'es-MX', baseURL: host })).newPage()
  await signedIn(phone)
  await phone.getByRole('button', { name: /avisos? de la agenda$/ }).click()
  await phone.getByRole('menuitem', { name: new RegExp(`Iris ${name}`) }).click()
  const panel = phone.getByRole('dialog', { name: `Solicitud de Iris ${name}` })
  await expect(panel.getByLabel('Paciente')).toHaveValue('nuevo')
  await expect(panel.getByRole('link', { name: 'iris@example.com' })).toBeVisible()
  await noSeriousViolations(phone)
  await panel.getByRole('button', { name: 'Aprobar y confirmar' }).click()
  await expect(panel).toHaveCount(0)
  await expect(phone).toHaveURL(/\/$/)
  await phone.getByRole('button', { name: /avisos? de la agenda$/ }).click()
  await expect(phone.getByRole('menuitem', { name: new RegExp(`Iris ${name}`) })).toHaveCount(0)
  await phone.context().close()
  // La paciente quedó dada de alta con los datos que escribió.
  await go(page, '/pacientes')
  await page.getByLabel('Buscar').fill(name)
  await expect(page.getByRole('link', { name: `Iris ${name}` })).toBeVisible()

  // Con su folio y código, la paciente ve la cita confirmada y confirma que asistirá.
  await remote.getByRole('link', { name: 'Ver mi cita' }).click()
  await remote.getByLabel('Folio').fill(folio)
  await remote.getByLabel('Código', { exact: true }).fill(code)
  await remote.getByRole('button', { name: 'Ver mi cita' }).click()
  await expect(remote.getByText('Confirmada por el consultorio')).toBeVisible()
  await noSeriousViolations(remote)
  await remote.getByRole('button', { name: 'Confirmar que asistiré' }).click()
  await expect(remote.getByText('Confirmaste que asistirás.')).toBeVisible()
  // Al final cancela: la campana de Inicio lo avisa y lleva a la cita; al abrirlo deja de avisar.
  await remote.getByRole('button', { name: 'Cancelar cita' }).click()
  await remote.getByRole('button', { name: 'Sí, cancelar mi cita' }).click()
  await expect(remote.getByText('Tu cita quedó cancelada.')).toBeVisible()
  await remote.context().close()
  await go(page, '/')
  await page.getByRole('button', { name: /avisos? de la agenda$/ }).click()
  const cancelled = page.getByRole('menuitem', { name: new RegExp(`Iris ${name} canceló su cita`) })
  await noSeriousViolations(page)
  await cancelled.click()
  await expect(page).toHaveURL(/\/agenda\?fecha=.+&cita=/)
  await go(page, '/')
  await page.getByRole('button', { name: /avisos? de la agenda$/ }).click()
  await expect(page.getByRole('menuitem', { name: new RegExp(`Iris ${name}`) })).toHaveCount(0)
  await page.keyboard.press('Escape')
})

test('organización: zona, consultorio y sala, invitación; y la bitácora lo registra', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  const project = info.project.name
  await signedIn(page)
  await go(page, '/?ajustes=organizacion')
  await expect(page.getByRole('heading', { name: 'Organización', level: 1 })).toBeVisible()
  await expect(page.getByLabel('Zona horaria')).toHaveValue('America/Mexico_City')
  const rail = page.getByRole('navigation', { name: 'Navegación principal' })
  // Con un solo profesionista no hay con quién compartir: Casos compartidos no está en el riel.
  if ((await page.getByLabel('Modo').inputValue()) === 'mono') await expect(rail.getByRole('link', { name: 'Casos compartidos' })).toHaveCount(0)
  await page.getByLabel('Modo').selectOption('multi')
  // La base e2e se comparte entre proyectos: solo el primero pasa de mono a multi.
  const owner = page.getByRole('radio', { name: 'La clínica' })
  if (await owner.isVisible()) {
    await owner.check()
    await page.getByRole('button', { name: 'Guardar cambios' }).click()
    await page.getByRole('button', { name: 'Sí, continuar' }).click()
    await page.getByRole('button', { name: 'Sí, cambiar el modo' }).click()
  } else await page.getByRole('button', { name: 'Guardar cambios' }).click()
  await expect(page.getByText('Cambios guardados.')).toBeVisible()
  await expect(rail.getByRole('link', { name: 'Casos compartidos' })).toBeVisible()

  await page.getByRole('button', { name: 'Agregar consultorio' }).click()
  await page.getByLabel('Consultorio nuevo').fill(`Centro ${project}`)
  await page.getByRole('button', { name: 'Agregar consultorio' }).click()
  const place = page.getByRole('region', { name: `Centro ${project}` })
  await place.getByRole('button', { name: `Editar Centro ${project}` }).click()
  await place.getByRole('button', { name: 'Nueva sala' }).click()
  await place.getByLabel('Sala nueva').fill('Sala azul')
  await place.getByRole('button', { name: 'Agregar sala' }).click()
  await expect(place.getByText('Sala azul')).toBeVisible()

  await expect(page.getByRole('row', { name: /\(tú\)/ })).toBeVisible()
  await page.getByLabel('Correo', { exact: true }).fill(`colega.${project}@ejemplo.mx`)
  await page.getByLabel('Rol', { exact: true }).selectOption('recepcionista')
  await page.getByRole('button', { name: 'Crear invitación' }).click()
  await expect(page.getByLabel('Enlace de invitación')).toHaveValue(/\/invitacion\/.+/)
  await noSeriousViolations(page)
  await shot(page, 'organizacion', project)

  await page.getByRole('tab', { name: 'Bitácora' }).click()
  await expect(page.getByRole('heading', { name: 'Bitácora' })).toBeVisible()
  await expect(page.getByRole('cell', { name: 'Invitó a alguien' }).first()).toBeVisible()
  await expect(page.getByRole('cell', { name: 'Cambió los datos de la organización' }).first()).toBeVisible()
  // El filtro lo aplica el servidor: con «Miembros» se va el cambio de zona.
  await page.getByRole('button', { name: /Tipo de acción/ }).click()
  await page.getByRole('option', { name: 'Miembros' }).click()
  await expect(page.getByRole('cell', { name: 'Cambió los datos de la organización' })).toHaveCount(0)
  await expect(page.getByRole('cell', { name: 'Invitó a alguien' }).first()).toBeVisible()
  await noSeriousViolations(page)
  await shot(page, 'bitacora', project)
})

test('puerta de salida: paciente → nota firmada → anexo → su cita en Mi día', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  const project = info.project.name
  const name = `Puerta ${project} ${Date.now() % 100_000}`
  await signedIn(page)
  await newPatient(page)
  await page.getByLabel('Nombres').fill('Leo')
  await page.getByLabel('Apellidos').fill(name)
  await page.getByRole('button', { name: 'Dar de alta' }).click()
  await page.getByRole('button', { name: 'Abrir expediente' }).click()
  await page.getByRole('link', { name: 'Nueva nota' }).click()
  await page.getByLabel('Plantilla').selectOption({ label: 'SOAP' })
  await page.getByRole('textbox', { name: 'Subjetivo *' }).fill('Llega puntual.')
  await page.getByRole('textbox', { name: 'Análisis *' }).fill('Sin cambios.')
  await page.getByRole('textbox', { name: 'Plan *' }).fill('Seguimiento en una semana.')
  await page.getByRole('radiogroup', { name: 'Riesgo suicida' }).getByText('No').click()
  await expect(page.getByText(/Borrador guardado/)).toBeVisible({ timeout: 10_000 })
  // Fase 9a: el borrador recibe adjuntos; firmada, ya no (van en un anexo).
  const pdf = (name: string) => ({ name, mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4\n%%EOF\n') })
  await page.getByLabel('Subir archivo (PDF, JPEG o PNG)').setInputFiles(pdf('estudio.pdf'))
  await expect(page.getByText('estudio.pdf')).toBeVisible()
  await noSeriousViolations(page)
  await page.getByRole('button', { name: 'Firmar nota' }).click()
  await page.getByRole('button', { name: 'Sí, firmar' }).click()
  await expect(page.getByText('Firma verificada')).toBeVisible()
  await expect(page.getByText('estudio.pdf')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Archivar' })).toHaveCount(0)
  await page.getByLabel('Texto del anexo').fill('Anexo de la puerta de salida.')
  await page.getByRole('button', { name: 'Agregar anexo con fecha de hoy' }).click()
  await expect(page.getByText('Anexo de la puerta de salida.')).toBeVisible()
  await page.getByLabel('Subir archivo (PDF, JPEG o PNG)').setInputFiles(pdf('resultado.pdf'))
  await expect(page.getByText('resultado.pdf')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Archivar' })).toHaveCount(1) // el del anexo

  // Una cita de hoy con el primer tipo activo (el de la prueba de agenda).
  await go(page, '/pacientes')
  await page.getByLabel('Buscar').fill(name)
  await page.getByRole('link', { name: `Leo ${name}` }).click()
  await page.getByRole('button', { name: 'Agendar cita' }).click()
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Mexico_City' }).format(new Date())
  await fillDate(page, 'Fecha', today)
  await fillTime(page, 'Hora', project === 'escritorio' ? '16:00' : '17:00')
  // El fondo queda inert, pero Playwright aún lo ve: el botón de la ficha se llama igual.
  await page.getByRole('dialog').getByRole('button', { name: 'Agendar cita' }).click()
  await expect(page.getByRole('dialog').getByRole('heading', { name: `Leo ${name}` })).toBeVisible()

  await go(page, '/')
  await expect(page.getByText(`Leo ${name}`).first()).toBeVisible()
  // Solo las filas de citas: las notas y tareas usan el mismo bloque.
  const cita = page.locator('.plano-hoy .dia-cita, .plano-pasadas .dia-cita', { hasText: `Leo ${name}` })
  // Con la cita por delante, el título cuenta cuántas quedan.
  if ((await cita.getAttribute('data-momento')) !== 'pasada') {
    await expect(page.getByRole('heading', { name: /^Citas de hoy\s*Quedan? \d+$/ })).toBeVisible()
  }
  // Próxima o pasada (según la hora de la corrida), la cita lleva a su nota de hoy.
  await expect(cita.getByRole('link', { name: 'Ver nota' })).toBeVisible()
  // Toda la fila abre la cita flotando, sin salir de Mi día (esquina: fuera de los enlaces internos).
  await cita.click({ position: { x: 4, y: 4 } })
  await expect(page.getByRole('dialog').getByRole('heading', { name: `Leo ${name}` })).toBeVisible()
  await expect(page).toHaveURL(/\/$/)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toBeHidden()
  // La semana: solo de hoy al domingo, cada día compacto hasta abrirlo.
  await withPanel(page, CON_SEMANA) // ya no viene de fábrica
  const week = page.getByRole('region', { name: 'Esta semana' })
  const sinceMonday = (new Date(`${today}T12:00:00Z`).getUTCDay() + 6) % 7
  await expect(week.locator('.semana-dia')).toHaveCount(7 - sinceMonday)
  const appointment = week.getByRole('button', { name: new RegExp(`Leo ${name}`) })
  await expect(appointment).toBeHidden()
  await week.locator('.semana-dia summary').first().click()
  await expect(appointment).toBeVisible()
  // La sesión se abre en una ventana flotante, sin salir de Mi día.
  await appointment.click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('heading', { name: `Leo ${name}` })).toBeVisible()
  await noSeriousViolations(page)
  await shot(page, 'mi-dia-cita', project)
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(page).toHaveURL(/\/$/)
  // Misma hora que la agenda: en la zona de la organización y con la preferencia 12/24 h («auto» en es-MX = 12 h).
  await expect(cita.locator('.dia-cita-inicio')).toHaveText(
    project === 'escritorio' ? /^4:00\sp\.\s?m\.$/ : /^5:00\sp\.\s?m\.$/,
  )
  // De noche, sin citas por delante: «Citas de hoy» lo dice y la cita pasa a «Ya pasaron».
  await page.clock.setFixedTime(new Date(`${today}T23:59:00-06:00`))
  await go(page, '/pacientes')
  await go(page, '/')
  await expect(page.getByText(/^No te quedan citas hoy\. Ya pas/)).toBeVisible()
  await expect(page.locator('.dia-contador')).toHaveCount(0)
  await expect(cita).toHaveAttribute('data-momento', 'pasada')
  await page.clock.setFixedTime(new Date())
  await go(page, '/pacientes')
  await go(page, '/')

  // El atajo «+ Nuevo» → Nota: elegir paciente y caer en su nota nueva.
  await page.getByRole('button', { name: 'Nuevo', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Nota' }).click()
  await page.getByRole('dialog').getByLabel('Buscar paciente').fill(name)
  await page.getByRole('dialog').getByRole('button', { name: `Leo ${name}` }).click()
  await expect(page).toHaveURL(/\/expedientes\/[^/]+\/notas\/nueva$/)
  // Dejar el hueco libre para la siguiente corrida.
  await go(page, `/agenda?fecha=${today}`)
  // El calendario del mes vive en la agenda: elegir otro día la mueve a esa fecha.
  await expect(page.getByRole('heading', { name: 'Calendario' })).toBeVisible()
  const other = today.endsWith('-01') ? '02' : '01'
  await page.locator('.mes-dia').filter({ hasText: new RegExp(`^${Number(other)}$`) }).first().click()
  await expect(page).toHaveURL(new RegExp(`fecha=${today.slice(0, 8)}${other}`))
  // El ⋯ de la cita en Mi día la cancela sin salir de ahí.
  await go(page, '/')
  await page.getByRole('button', { name: `Acciones de la cita de Leo ${name}` }).click()
  await noSeriousViolations(page)
  await page.getByRole('menuitem', { name: 'Cancelar cita' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Sí, cancelar' }).click()
  await expect(page.getByText('Cita cancelada.')).toBeVisible()
})

test('PDF: la nota firmada y el resumen se descargan y quedan en la bitácora', async ({ page }, info) => {
  test.skip(info.project.name !== 'escritorio', 'el mismo compilador en todas las vistas; basta una')
  test.setTimeout(120_000) // la primera vez baja el compilador (~28 MB) de la propia app
  const name = `Pdf ${Date.now() % 100_000}`
  await signedIn(page)
  await newPatient(page)
  await page.getByLabel('Nombres').fill('Iris')
  await page.getByLabel('Apellidos').fill(name)
  await page.getByRole('button', { name: 'Dar de alta' }).click()
  await page.getByRole('button', { name: 'Abrir expediente' }).click()
  await page.getByRole('link', { name: 'Nueva nota' }).click()
  await page.getByLabel('Plantilla').selectOption({ label: 'SOAP' })
  await page.getByRole('textbox', { name: 'Subjetivo *' }).fill('#read("/etc/passwd") se queda como texto.')
  await page.getByRole('textbox', { name: 'Análisis *' }).fill('Sin cambios.')
  await page.getByRole('textbox', { name: 'Plan *' }).fill('Seguimiento.')
  await page.getByRole('radiogroup', { name: 'Riesgo suicida' }).getByText('No').click()
  await expect(page.getByText(/Borrador guardado/)).toBeVisible({ timeout: 10_000 })
  await page.getByRole('button', { name: 'Firmar nota' }).click()
  await page.getByRole('button', { name: 'Sí, firmar' }).click()
  await expect(page.getByText('Firma verificada')).toBeVisible()

  // Ninguna petición fuera de la app mientras se arma el PDF (regla 7).
  const fuera: string[] = []
  page.on('request', (r) => {
    if (new URL(r.url()).origin !== new URL(page.url()).origin && !r.url().startsWith('blob:')) fuera.push(r.url())
  })
  const nota = page.waitForEvent('download', { timeout: 90_000 })
  await page.getByRole('button', { name: 'Descargar PDF' }).click()
  const archivo = await nota
  expect(archivo.suggestedFilename()).toMatch(/^nota-\d{4}-\d{2}-\d{2}\.pdf$/)
  const bytes = await import('node:fs').then((fs) => archivo.path().then((p) => fs.readFileSync(p)))
  expect(bytes.subarray(0, 5).toString()).toBe('%PDF-')

  await page.getByRole('button', { name: 'Volver' }).click()
  const resumen = page.waitForEvent('download')
  await page.getByRole('button', { name: 'PDF del resumen' }).click()
  expect((await resumen).suggestedFilename()).toMatch(/^resumen-/)
  expect(fuera).toEqual([])

  await withPanel(page, null)
  await go(page, '/bitacora')
  await expect(page.getByText('Descargó un PDF').first()).toBeVisible()
})

test('lo que era Mi día cabe sobre el pliegue del escritorio, en varias resoluciones', async ({ page }, info) => {
  test.skip(info.project.name !== 'escritorio', 'el tablero de un vistazo es de escritorio')
  await signedIn(page)
  await withPanel(page, CON_SEMANA)
  for (const [width, height] of [
    [1280, 720],
    [1366, 768],
    [1440, 900],
    [1920, 1080],
  ]) {
    await page.setViewportSize({ width, height })
    await go(page, '/')
    await expect(page.getByRole('heading', { name: 'Inicio', level: 1 })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Esta semana' })).toBeVisible()
    await page.waitForLoadState('networkidle')
    // El acomodo de fábrica pone arriba los cuatro bloques de Mi día; las finanzas van debajo del pliegue.
    for (const box of await page.locator('.inicio-celda > .plano').evaluateAll((els) => els.map((e) => e.getBoundingClientRect().bottom))) {
      expect(box, `${width}×${height}: un plano queda bajo el pliegue`).toBeLessThanOrEqual(height)
    }
    await expect(page.getByRole('heading', { name: 'Alertas en la última nota' })).toHaveCount(0)
    // «Quedan N» va al extremo derecho del título, no pegado al texto.
    if (await page.locator('.dia-contador').count()) {
      const gap = await page.locator('#proximas').evaluate((h2) => {
        const edge = h2.getBoundingClientRect().right - parseFloat(getComputedStyle(h2).paddingRight)
        return Math.abs(edge - h2.querySelector('.dia-contador')!.getBoundingClientRect().right)
      })
      expect(gap).toBeLessThanOrEqual(1)
    }
    await shot(page, `mi-dia-${width}x${height}`, info.project.name)
  }
  // Al desplazar un plano, su título se queda arriba (se rellena la semana para que desborde).
  const pinned = await page.locator('.plano-semana').evaluate((plano) => {
    const list = plano.querySelector('.semana-lista')!
    for (let i = 0; i < 30; i++) list.append(list.lastElementChild!.cloneNode(true))
    plano.scrollTop = plano.scrollHeight
    const title = plano.querySelector('h2')!.getBoundingClientRect().top
    return { scrolled: plano.scrollTop > 0, offset: Math.abs(title - plano.getBoundingClientRect().top) }
  })
  expect(pinned.scrolled).toBe(true)
  expect(pinned.offset).toBeLessThanOrEqual(1)
  // La flecha ↓ dice que hay más abajo; al llegar al fondo se va.
  const semana = page.locator('.plano-semana')
  await expect(semana).toHaveAttribute('data-mas-abajo', 'false')
  await semana.evaluate((plano) => plano.scrollTo({ top: 0 }))
  await expect(semana).toHaveAttribute('data-mas-abajo', 'true')
  await shot(page, 'mi-dia-flecha', info.project.name)
  await shot(page, 'mi-dia-titulo-fijo', info.project.name)
  await go(page, '/pacientes')
  await go(page, '/')
  // Los atajos llevan a las altas de paciente y de cita.
  await page.getByRole('button', { name: 'Nuevo', exact: true }).click()
  await noSeriousViolations(page)
  await shot(page, 'mi-dia-nuevo', info.project.name)
  await page.getByRole('menuitem', { name: 'Paciente' }).click()
  await expect(page.getByRole('dialog').getByRole('heading', { name: 'Nuevo paciente' })).toBeVisible()
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Nuevo', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Cita' }).click()
  await expect(page.getByRole('dialog').getByRole('heading', { name: 'Nueva cita' })).toBeVisible()
  await page.keyboard.press('Escape')
  await withPanel(page, null)
})

test('cada pantalla nueva: axe sin violaciones graves, foco visible con Tab y sin scroll horizontal', async ({ page }, info) => {
  test.slow() // 18 pantallas con 25 Tabs cada una
  await signedIn(page)
  for (const [path, heading] of [
    ['/', 'Inicio'],
    ['/pacientes', 'Pacientes'],
    ['/agenda', 'Agenda'],
    ['/agenda?vista=semana', 'Agenda'],
    ['/agenda?ajustes=preferencias', 'Preferencias'],
    ['/agenda?ajustes=horario', 'Horario semanal'],
    ['/agenda?ajustes=tipos', 'Tipos de cita'],
    ['/agenda?ajustes=reservas', 'Página de reservas'],
    ['/agenda?ajustes=plantillas', 'Plantillas'],
    ['/plantillas/nueva', 'Nueva plantilla'],
    ['/agenda?ajustes=organizacion', 'Organización'],
    ['/agenda?ajustes=bitacora', 'Bitácora'],
    ['/agenda?ajustes=exportar', 'Exportar datos'],
    ['/agenda?ajustes=importar', 'Importar datos'],
    ['/agenda?ajustes=cuenta', 'Mi cuenta'],
    ['/agenda?ajustes=acerca', 'Acerca de Monali'],
    ['/estadisticas', 'Estadísticas'],
    ['/inicio/editar', 'Editar inicio'],
    ['/compartidos', 'Casos compartidos'],
  ]) {
    await go(page, path)
    await expect(page.getByRole('heading', { name: heading, level: 1 })).toBeVisible()
    await page.waitForLoadState('networkidle')
    await noSeriousViolations(page)
    await focusAlwaysVisible(page)
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    expect(overflow, `${path} se sale de lado`).toBeLessThanOrEqual(0)
    await shot(page, `ruta${path.replace(/[/?=]/g, '-')}`, info.project.name)
  }
})

test('marca: el color sin contraste AA no se guarda; con uno propio y logo, axe sigue limpio y la leyenda sigue en el pie (fase 12e)', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  await signedIn(page)
  await go(page, '/agenda?ajustes=organizacion')
  const color = page.getByLabel('Color de marca')
  const save = page.getByRole('button', { name: 'Guardar color' })
  await color.fill('#4caf50')
  await expect(save).toBeDisabled()
  await color.fill('#1f5fa8')
  await save.click()
  await expect(page.getByText('Color guardado.')).toBeVisible()
  await page.getByLabel('Logo').setInputFiles('src/pdf/logo-sintetico.png')
  await expect(page.getByText('Logo guardado.')).toBeVisible()
  for (const path of ['/agenda', '/pacientes', '/']) {
    await go(page, path)
    await page.waitForLoadState('networkidle')
    await expect(page.locator('.muro .atribucion')).toHaveText('Basado en Monali')
    await noSeriousViolations(page)
    await shot(page, `marca${path.replace(/\//g, '-')}`, info.project.name)
  }
  // De vuelta al morado y sin logo: el resto de las pruebas espera la marca de Monali.
  await go(page, '/agenda?ajustes=organizacion')
  await page.getByRole('button', { name: 'Quitar logo' }).click()
  await expect(page.getByText('Logo quitado.')).toBeVisible()
  await page.getByRole('button', { name: 'Volver al morado de Monali' }).click()
  await expect(page.getByText('Color guardado.')).toBeVisible()
})

test('exportar: el paquete Monali se descarga cifrado y no se importa con otra frase ni sobre datos (fases 12a y 12c)', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'basta con un navegador: es la misma descarga')
  await signedIn(page)
  await go(page, '/?ajustes=exportar')
  const frase = 'una frase larga para el paquete e2e 2026'
  await page.getByLabel('Contraseña nueva').fill(frase)
  await page.getByLabel('Repite la contraseña').fill(frase)
  const descarga = page.waitForEvent('download', { timeout: 60_000 })
  await page.getByRole('button', { name: 'Exportar', exact: true }).click()
  const archivo = await descarga
  expect(archivo.suggestedFilename()).toMatch(/^monali-\d{4}-\d{2}-\d{2}\.monali$/)
  const bytes = await import('node:fs').then((fs) => archivo.path().then((p) => fs.readFileSync(p)))
  expect(bytes.subarray(0, 15).toString()).toBe('MONALI-PAQUETE\0')
  await expect(page.getByText('Listo: el archivo se descargó.', { exact: false })).toBeVisible()

  // Fase 12c: el mismo paquete con otra frase, y luego en una organización que ya tiene datos.
  await go(page, '/?ajustes=importar')
  await page.getByLabel('Paquete Monali').setInputFiles(await archivo.path())
  await page.getByLabel('Frase del paquete').fill('no es la frase')
  await page.getByRole('button', { name: 'Importar', exact: true }).click()
  await expect(page.getByRole('alert').filter({ hasText: 'La frase no abre este paquete. Revísala e inténtalo de nuevo.' })).toBeVisible({ timeout: 30_000 })
  await page.getByLabel('Frase del paquete').fill(frase)
  await page.getByRole('button', { name: 'Importar', exact: true }).click()
  // El error anterior puede seguir a la vista: se busca el nuevo por su texto.
  await expect(page.getByRole('alert').filter({ hasText: /Solo se importa en una organización vacía/ })).toBeVisible({ timeout: 30_000 })
})

test('importar: pacientes desde un CSV de Excel y PDF masivos a su expediente (fase 12d)', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  const apellido = `Csv${info.project.name}${Date.now() % 100_000}`
  await signedIn(page)
  await go(page, '/?ajustes=importar')
  // Como lo guarda Excel en español: punto y coma, fechas DD/MM/AAAA y windows-1252 (la «í»).
  const csv = `Nombres;Apellidos;Fecha de nacimiento\nLía;${apellido};07/03/1990\nRaúl;${apellido};15/11/1985\n`
  await page.getByLabel('Archivo CSV').setInputFiles({ name: 'pacientes.csv', mimeType: 'text/csv', buffer: Buffer.from(csv, 'latin1') })
  await expect(page.getByText('2 filas; 0 ya existen y se omitirán.')).toBeVisible()
  await expect(page.getByRole('cell', { name: 'Lía' })).toBeVisible()
  await expect(page.getByRole('combobox', { name: 'Fecha de nacimiento' })).toHaveValue('fecha_nacimiento')
  await noSeriousViolations(page)
  await page.getByRole('button', { name: 'Importar pacientes' }).click()
  await expect(page.getByText('Listo. Se crearon 2 pacientes; 0 ya existían y se omitieron.')).toBeVisible()

  const pdf = (name: string) => ({ name, mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4\n%%EOF\n') })
  await page.getByLabel('Archivos PDF').setInputFiles([pdf(`${apellido}_lia estudio.pdf`), pdf(`raul ${apellido}.pdf`)])
  await expect(page.getByRole('combobox', { name: `${apellido}_lia estudio.pdf` })).not.toHaveValue('')
  await noSeriousViolations(page)
  await page.getByRole('button', { name: 'Subir 2 PDF' }).click()
  await expect(page.getByText('Listo: se subieron 2 PDF.')).toBeVisible({ timeout: 30_000 })

  const uid = await page.evaluate(async (q) => {
    const [p] = await (await fetch(`/api/pacientes?q=${encodeURIComponent(q)}`)).json()
    const [r] = await (await fetch(`/api/expedientes?paciente=${p.id}`)).json()
    return r.uid as string
  }, `Lía ${apellido}`)
  await go(page, `/expedientes/${uid}`)
  await page.getByRole('tab', { name: 'Adjuntos' }).click()
  await expect(page.getByText(`${apellido}_lia estudio.pdf`)).toBeVisible()
})

test('panel: cada gráfica trae su tabla equivalente y su CSV, plegados (fases 11f y 15b)', async ({ page }) => {
  await signedIn(page)
  // Fase 15b: una gráfica toda en ceros dice «Sin datos»; un gasto de hoy le da algo que dibujar.
  const gasto = await page.evaluate(async (concepto) => {
    const csrf = document.cookie.match(/(?:^|; )(?:__Host-)?csrftoken=([^;]+)/)?.[1] ?? ''
    const r = await fetch('/api/finanzas/gastos', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
      body: JSON.stringify({ concepto, categoria: 'servicios', monto: '100.00', fecha: new Date().toLocaleDateString('en-CA'), terapeuta: null, sala: null, mensual: false, hasta: null }),
    })
    return ((await r.json()) as { uid: string }).uid
  }, `e2e_panel_${Date.now()}`)
  // Las gráficas que se prueban, puestas a mano: lo de fábrica no trae las clínicas.
  const panel = async (method: 'PUT' | 'DELETE') =>
    page.evaluate(async (m) => {
      const csrf = document.cookie.match(/(?:^|; )(?:__Host-)?csrftoken=([^;]+)/)?.[1] ?? ''
      const widgets = [
        { id: 'serie_mensual', x: 0, y: 0, w: 12, h: 4 },
        { id: 'alertas_activas', x: 0, y: 4, w: 3, h: 2 },
        { id: 'diagnosticos_frecuentes', x: 0, y: 6, w: 12, h: 4 },
      ]
      const r = await fetch('/api/panel', { method: m, headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf }, body: m === 'PUT' ? JSON.stringify({ widgets }) : undefined })
      if (!r.ok) throw new Error(`/api/panel ${r.status}`)
    }, method)
  await panel('PUT')
  try {
    // Se entra de nuevo: el panel y el resumen viejos se quedarían en caché.
    await page.context().clearCookies()
    await signedIn(page)
    // La tabla y el CSV salen del ⋮ de la gráfica: «Ver tabla» la cambia por su tabla.
    const menu = page.getByRole('button', { name: 'Opciones de la gráfica Cobrado y gastos por mes' })
    await menu.click()
    await expect(page.getByRole('menuitem', { name: 'Descargar CSV' })).toBeVisible()
    await page.getByRole('menuitem', { name: 'Ver tabla' }).click()
    const serie = page.getByRole('region', { name: 'Tabla de Cobrado y gastos por mes' })
    await expect(serie.getByRole('row')).toHaveCount(13) // encabezado + 12 meses
    await expect(page.getByRole('img', { name: 'Cobrado y gastos por mes' })).toHaveCount(0)
    // Fase 11g: los clínicos se descifran en el navegador; ya desbloqueado, no piden las llaves.
    await expect(page.getByRole('heading', { name: 'Alertas activas', level: 2 })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Diagnósticos más frecuentes', level: 2 })).toBeVisible()
    await expect(page.getByText('Cuenta solo los expedientes de los que tienes llave', { exact: false }).first()).toBeVisible()
  } finally {
    await panel('DELETE') // de vuelta al acomodo de fábrica
    // Sin borrarlo, el gasto llega a /finanzas de las pruebas siguientes.
    await page.evaluate(async (uid) => {
      const csrf = document.cookie.match(/(?:^|; )(?:__Host-)?csrftoken=([^;]+)/)?.[1] ?? ''
      await fetch(`/api/finanzas/gastos/${uid}`, { method: 'DELETE', headers: { 'X-CSRFToken': csrf } })
    }, gasto)
  }
})

test('estadísticas: alta de un gasto mensual, aparece en el mes y se borra (fase 11d)', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  const concepto = `e2e_${info.project.name}_${Date.now()}`
  await signedIn(page)
  // El marcador viejo de Finanzas llega a Estadísticas.
  await go(page, '/finanzas')
  await expect(page.getByRole('heading', { name: 'Estadísticas', level: 1 })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Pacientes atendidos' })).toBeVisible()
  // Cobrado y los gastos viven en la pestaña Finanzas.
  await page.getByRole('tab', { name: 'Finanzas' }).click()
  await expect(page.getByRole('heading', { name: 'Cobrado', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Nuevo gasto' }).click()
  await page.getByLabel('Concepto').fill(concepto)
  await page.getByLabel('Categoría').selectOption('servicios')
  await page.getByLabel('Monto').fill('450.50')
  await page.getByLabel('Se repite cada mes').check()
  await noSeriousViolations(page)
  await page.getByRole('button', { name: 'Guardar gasto' }).click()
  await expect(page.getByText('Gasto guardado.')).toBeVisible()
  const fila = page.getByRole('row', { name: new RegExp(concepto) })
  await expect(fila).toContainText('450.50')
  await expect(fila).toContainText('Cada mes')
  // Mensual: también sale el mes siguiente. Con teclas y no escribiendo: al teclear el año pasa por 0002,
  // 0020… y cada uno es un rango válido enorme. El mes da la vuelta sin cambiar el año.
  const diciembre = new Date().getMonth() === 11
  const segmento = (campo: string, i: number) => page.getByRole('group', { name: campo }).getByRole('spinbutton').nth(i)
  const teclas: [string, number, string][] = [
    ['Hasta', 0, 'Home'], // al 1º, para que el 31 no choque con un mes más corto
    ['Hasta', 1, 'ArrowUp'],
    ...(diciembre ? ([['Hasta', 2, 'ArrowUp']] as [string, number, string][]) : []),
    ['Hasta', 0, 'End'], // último día del mes nuevo
    ['Desde', 1, 'ArrowUp'],
    ...(diciembre ? ([['Desde', 2, 'ArrowUp']] as [string, number, string][]) : []),
  ]
  for (const [campo, i, tecla] of teclas) await segmento(campo, i).press(tecla)
  const siguiente = new Date(new Date().getFullYear(), new Date().getMonth() + 1, 1)
  await expect(page.getByRole('group', { name: 'Desde' })).toContainText(`01/${String(siguiente.getMonth() + 1).padStart(2, '0')}/${siguiente.getFullYear()}`)
  await expect(page.getByRole('row', { name: new RegExp(concepto) })).toBeVisible()
  await page.getByRole('button', { name: `Borrar ${concepto}` }).click()
  await page.getByRole('button', { name: 'Sí, borrar' }).click()
  await expect(page.getByText('Gasto borrado.')).toBeVisible()
  await expect(page.getByRole('row', { name: new RegExp(concepto) })).toHaveCount(0)
})

/** Llega con Tab (sin mouse) al control cuyo texto accesible empieza con `name` y lo activa con Enter. */
async function tabTo(page: import('@playwright/test').Page, name: string) {
  for (let i = 0; i < 80; i++) {
    await page.keyboard.press('Tab')
    const label = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null
      return (el?.getAttribute('aria-label') ?? el?.innerText ?? '').replace(/\s+/g, ' ').trim()
    })
    if (label.startsWith(name)) return page.keyboard.press('Enter')
  }
  throw new Error(`No se llega con Tab a "${name}"`)
}

test('solo con teclado: saltar al contenido, cambiar de vista en la agenda y abrir una plantilla', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular no hay teclado físico')
  await signedIn(page)
  await go(page, '/agenda')
  await expect(page.getByRole('heading', { name: 'Agenda', level: 1 })).toBeVisible()
  await page.locator('body').focus()
  await tabTo(page, 'Saltar al contenido')
  await tabTo(page, 'Semana')
  await expect(page.getByRole('button', { name: 'Semana', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await tabTo(page, 'Semana siguiente')
  await expect(page).toHaveURL(/fecha=/)

  await go(page, '/?ajustes=plantillas')
  await expect(page.getByRole('heading', { name: 'Plantillas', level: 1 })).toBeVisible()
  await page.locator('body').focus()
  await tabTo(page, 'Editar SOAP')
  await expect(page.getByRole('textbox', { name: 'Nombre', exact: true })).toHaveValue('Copia de SOAP')
})

test('nueva cita: lo que falta se dice junto a cada campo, en el idioma de la app', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  await signedIn(page)
  await go(page, '/agenda')
  await page.getByRole('button', { name: 'Nueva cita' }).click()
  await page.getByRole('button', { name: 'Agendar cita' }).click()
  await expect(page.getByLabel('Paciente', { exact: true })).toBeFocused()
  await expect(page.getByLabel('Paciente', { exact: true })).toHaveAttribute('aria-invalid', 'true')
  await expect(page.getByText('Elige a quién es la cita.')).toBeVisible()
  await expect(page.getByText('Falta la hora.')).toBeVisible()
  await expect(page.locator('.toast-error', { hasText: 'Faltan campos por llenar.' })).toBeVisible()
  await noSeriousViolations(page)
  await fillTime(page, 'Hora', '10:00')
  await expect(page.getByText('Falta la hora.')).toHaveCount(0) // se corrige al llenar
})

test('nueva cita: el paciente se busca y se elige en el mismo campo', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  await signedIn(page)
  await newPatient(page)
  const last = `Combo ${info.project.name} ${Date.now()}`
  await page.getByLabel('Nombres').fill('Úrsula')
  await page.getByLabel('Apellidos').fill(last)
  await page.getByRole('button', { name: 'Dar de alta' }).click()
  await expect(page.getByRole('heading', { name: `Úrsula ${last}`, level: 1 })).toBeVisible()

  await go(page, '/agenda')
  await page.getByRole('button', { name: 'Nueva cita' }).click()
  const dialog = page.getByRole('dialog')
  // Los resultados salen mientras se escribe; un clic basta para elegir.
  await dialog.getByLabel('Paciente', { exact: true }).fill(last.slice(0, 12))
  await expect(page.getByRole('option', { name: `Úrsula ${last}` })).toBeVisible()
  await shot(page, 'nueva-cita-buscar', info.project.name)
  await page.getByRole('option', { name: `Úrsula ${last}` }).click()
  await expect(dialog.getByLabel('Paciente', { exact: true })).toHaveValue(`Úrsula ${last}`)
  await noSeriousViolations(page)
  // Escape cierra la ventana sin agendar.
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
})

test('expediente de pareja: uno solo para dos pacientes, visible en la ficha de cada uno (fase 12g)', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  await signedIn(page)
  const last = `Pareja ${info.project.name} ${Date.now()}`
  for (const first of ['Iván', 'Julia']) {
    await newPatient(page)
    await page.getByLabel('Nombres').fill(first)
    await page.getByLabel('Apellidos').fill(last)
    await page.getByRole('button', { name: 'Dar de alta' }).click()
    await expect(page.getByRole('heading', { name: `${first} ${last}`, level: 1 })).toBeVisible()
  }
  await page.getByRole('button', { name: 'Expediente de pareja o familia' }).click()
  const dialog = page.getByRole('dialog', { name: 'Expediente de pareja o familia' })
  await dialog.getByLabel('Buscar paciente').fill(last)
  await dialog.getByRole('checkbox', { name: `Iván ${last}` }).check()
  await noSeriousViolations(page)
  await dialog.getByRole('button', { name: 'Abrir expediente compartido' }).click()
  await expect(page).toHaveURL(/\/expedientes\//)
  const uid = page.url().split('/expedientes/')[1]
  // En la ficha de Iván aparece el mismo expediente, sin abrir otro.
  await go(page, '/pacientes')
  // La lista muestra 10 por página: se busca, como haría quien lo atiende.
  await page.getByRole('searchbox', { name: /Buscar por nombre/ }).fill(last)
  await page.getByRole('link', { name: `Iván ${last}` }).click()
  await expect(page.locator(`a[href="/expedientes/${uid}"]`).first()).toBeVisible()
})

test('fechas en formato mexicano: día/mes/año sin foco, dd/mm/aaaa al escribir', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  await signedIn(page)
  await newPatient(page)
  const last = `Fecha ${info.project.name} ${Date.now()}`
  await page.getByLabel('Nombres').fill('Inés')
  await page.getByLabel('Apellidos').fill(last)
  const birth = page.getByRole('group', { name: 'Fecha de nacimiento' }).first()
  await expect(birth).toHaveText(/día\s*\/\s*mes\s*\/\s*año/)
  await birth.getByRole('spinbutton').first().click()
  await expect(birth).toHaveText(/dd\s*\/\s*mm\s*\/\s*aaaa/)
  await page.keyboard.type('21031990')
  await expect(birth).toHaveText(/21\s*\/\s*03\s*\/\s*1990/)
  await noSeriousViolations(page)
  await shot(page, 'paciente-nuevo-fecha', info.project.name)
  await page.getByRole('button', { name: 'Dar de alta' }).click()
  await expect(page.getByRole('heading', { name: `Inés ${last}`, level: 1 })).toBeVisible()
  await expect(page.getByText(/^21 mar\.? 1990$/)).toBeVisible() // la ficha la muestra en formato largo
})

test('horario: la excepción se agrega desde un botón, de un día o varios, y axe sigue limpio', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular solo se consulta')
  await signedIn(page)
  await go(page, '/agenda?ajustes=horario')
  await expect(page.getByRole('heading', { name: 'Horario semanal', level: 1 })).toBeVisible()
  await expect(page.getByRole('group', { name: 'Fecha', exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: 'Agregar excepción' }).click()

  await expect(page.getByRole('radio', { name: 'Un solo día' })).toBeChecked()
  await noSeriousViolations(page)
  await page.getByText('Varios días', { exact: true }).click() // el input del Radio de react-aria está oculto: se pulsa la etiqueta
  await expect(page.getByRole('group', { name: 'Fecha de fin', exact: true })).toBeVisible()
  await noSeriousViolations(page)
  await shot(page, 'horario-excepcion-varios-dias', info.project.name)

  await page.getByText('Un solo día', { exact: true }).click()
  // Un día propio por dispositivo e intento: la base es una sola y la lista ya puede traer otras excepciones.
  const day = (info.project.name === 'escritorio' ? 15 : 20) + info.retry
  await fillDate(page, /^Fecha$/, `2027-03-${day}`)
  await fillTime(page, 'Hora de inicio', '10:00')
  await fillTime(page, 'Hora de fin', '12:00')
  await page.getByRole('button', { name: 'Agregar', exact: true }).click()
  const list = page.getByRole('region', { name: 'Días libres y horario extra' })
  await expect(list.getByRole('listitem').filter({ hasText: new RegExp(`\\b${day} mar`) })).toContainText('No disponible')
  await expect(page.getByRole('button', { name: 'Agregar excepción' })).toBeVisible() // se pliega al guardar
  await noSeriousViolations(page)
})

test('sin conexión con el servidor: el mensaje rojo lo dice y se puede cerrar', async ({ page }) => {
  await signedIn(page)
  await go(page, '/agenda?ajustes=cuenta')
  await page.route('**/api/auth/perfil', (route) => route.abort('internetdisconnected'))
  // La cuenta de prueba no tiene cédula: registrarla pide confirmar y la red cortada impide que quede fija.
  await page.getByLabel('Cédula profesional').fill('1234567')
  await page.getByRole('button', { name: 'Guardar', exact: true }).first().click()
  await page.getByRole('button', { name: 'Son correctos' }).click()
  const aviso = page.locator('.toast-error', { hasText: 'No se pudo conectar con el servidor' })
  await expect(aviso).toBeVisible()
  await noSeriousViolations(page)
  await aviso.getByRole('button', { name: 'Cerrar' }).click()
  await expect(aviso).toHaveCount(0)
})

test('pacientes: las columnas no se mueven al cambiar de página', async ({ page }, info) => {
  test.skip(info.project.name === 'celular', 'en el celular cada paciente se apila, sin columnas')
  const apellido = `Col${info.project.name}${Date.now() % 100_000}`
  await signedIn(page)
  // Diez nombres cortos en la página 1 y uno larguísimo en la 2: con el ancho según el contenido,
  // las columnas se recorrerían.
  const nombres = [...'ABCDEFGHIJ'.split(''), 'Zacarías Maximiliano Bartolomé Fernando']
  await page.evaluate(
    async ({ nombres, apellido }) => {
      const csrf = document.cookie.match(/(?:^|; )(?:__Host-)?csrftoken=([^;]+)/)?.[1] ?? ''
      for (const n of nombres)
        await fetch('/api/pacientes', {
          method: 'POST',
          headers: { 'X-CSRFToken': csrf, 'Content-Type': 'application/json' },
          body: JSON.stringify({ nombres: n, apellidos: apellido, forzar: true }),
        })
    },
    { nombres, apellido },
  )
  await go(page, '/pacientes')
  await page.getByRole('searchbox', { name: 'Buscar por nombre, teléfono o CURP' }).fill(apellido)
  await expect(page.getByRole('link', { name: `A ${apellido}` })).toBeVisible()
  const columnas = () => page.locator('.tabla-pacientes th').evaluateAll((ths) => ths.map((th) => Math.round(th.getBoundingClientRect().left)))
  const antes = await columnas()
  await page.getByRole('button', { name: 'Página 2' }).click()
  await expect(page.getByRole('link', { name: `${nombres[10]} ${apellido}` })).toBeVisible()
  expect(await columnas()).toEqual(antes)
})
