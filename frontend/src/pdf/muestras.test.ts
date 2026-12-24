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
import { compilar, crearCompilador } from './compilar'
import { construir, construirRecibo, type Tipo } from './datos'
import { muestra } from './muestras'

process.env.TZ = 'America/Mexico_City'
const aqui = dirname(fileURLToPath(import.meta.url))
const SALIDA = join(aqui, '../../pdf-muestras')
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

  it('recibo compila', async () => {
    const pdf = await compilar(
      compilador,
      construirRecibo({
        organizacion: 'Consultorio Sintético',
        yo: { nombre: 'Mariana Sintética López', cedula: '1234567' },
        recibo: { numero: 1, monto: '300.00', moneda: 'MXN', tipo: 'anticipo', metodo: 'transferencia', fecha: '2026-11-26T18:00:00Z', anulado: false, paciente: 'Ana Prueba López', concepto: 'Sesión', cita: '2026-11-27T16:00:00Z' },
        ahora: '2026-11-26T18:00:00Z',
      }),
    )
    expect(new TextDecoder().decode(pdf.slice(0, 5))).toBe('%PDF-')
    writeFileSync(join(SALIDA, 'recibo.pdf'), pdf)
    expect(red).not.toHaveBeenCalled()
  }, 60_000)
})
