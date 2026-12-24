// @vitest-environment node
/**
 * Compila las tres plantillas con el mismo .wasm del navegador y deja los PDF en
 * frontend/pdf-muestras/. backend/tests/pdf los revisa con pdfplumber (saltos de página y
 * regresión visual); por eso `make test` corre esta prueba antes que pytest.
 */
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { beforeAll, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import { formatDateTime } from '../ui/format'
import { compilar, crearCompilador } from './compilar'
import { construir, construirRecibo, type Tipo } from './datos'
import { muestra, RECIBOS } from './muestras'

process.env.TZ = 'America/Mexico_City'
const aqui = dirname(fileURLToPath(import.meta.url))
const SALIDA = join(aqui, '../../pdf-muestras')
const LITE = join(aqui, '../../../lite/nucleo/tests/muestras/recibo.json')
const wasm = createRequire(import.meta.url).resolve('@myriaddreamin/typst-ts-web-compiler/pkg/typst_ts_web_compiler_bg.wasm')
const fuentes = readdirSync(join(aqui, 'fuentes'))
  .filter((f) => f.endsWith('.ttf'))
  .sort()
  .map((f) => new Uint8Array(readFileSync(join(aqui, 'fuentes', f))))

describe('PDF de muestra', () => {
  let compilador: Awaited<ReturnType<typeof crearCompilador>>
  // Regla 7: ni el compilador ni las plantillas piden nada por red (fuentes, paquetes).
  const red = vi.spyOn(globalThis, 'fetch').mockRejectedValue(new Error('sin red'))
  beforeAll(async () => {
    await i18n.changeLanguage('es-MX')
    compilador = await crearCompilador(new Uint8Array(readFileSync(wasm)), fuentes)
    mkdirSync(SALIDA, { recursive: true })
  }, 60_000)

  it.each<Tipo>(['nota', 'expediente', 'resumen'])('%s compila', async (tipo) => {
    const pdf = await compilar(compilador, construir(muestra(tipo)))
    expect(new TextDecoder().decode(pdf.slice(0, 5))).toBe('%PDF-')
    writeFileSync(join(SALIDA, `${tipo}.pdf`), pdf)
    expect(red).not.toHaveBeenCalled()
  }, 60_000)

  // Fase 12e: una nota con logo de la organización. Va en su propio archivo para no mover las
  // referencias visuales; backend/tests/pdf revisa que la leyenda siga en el pie de todas.
  it('una nota con logo compila', async () => {
    const logo = new Uint8Array(readFileSync(join(aqui, 'logo-sintetico.png')))
    const pdf = await compilar(compilador, construir(muestra('nota')), logo)
    expect(new TextDecoder().decode(pdf.slice(0, 5))).toBe('%PDF-')
    writeFileSync(join(SALIDA, 'marca.pdf'), pdf)
    expect(red).not.toHaveBeenCalled()
  }, 60_000)

  // Monali Lite arma los mismos datos con la misma plantilla: `make lite-muestras` se los deja escritos.
  it('los recibos compilan, y son los que Monali Lite tiene de muestra', async () => {
    const [casos, fechas] = [[] as object[], [] as object[]]
    for (const { nombre, idioma, entrada } of RECIBOS) {
      await i18n.changeLanguage(idioma)
      const datos = construirRecibo(entrada)
      casos.push({ nombre, entrada, datos })
      const pdf = await compilar(compilador, datos)
      expect(new TextDecoder().decode(pdf.slice(0, 5))).toBe('%PDF-')
      writeFileSync(join(SALIDA, `${nombre}.pdf`), pdf)
    }
    // Cada mes abreviado y cada tercio del día, como los escribe el Intl de cada idioma.
    for (const idioma of ['en', 'es-MX']) {
      await i18n.changeLanguage(idioma)
      for (let i = 0; i < 12; i++) {
        const instante = new Date(Date.UTC(2026, i, 1 + 2 * i, (6 + 5 * i) % 24, 4 * i)).toISOString()
        fechas.push({ idioma: idioma.slice(0, 2), instante, texto: formatDateTime(instante) })
      }
    }
    expect(red).not.toHaveBeenCalled()
    if (process.env.MONALI_MUESTRA_LITE) writeFileSync(LITE, `${JSON.stringify({ casos, fechas }, null, 1)}\n`)
    expect({ casos, fechas }).toEqual(JSON.parse(readFileSync(LITE, 'utf8')))
  }, 60_000)
})
