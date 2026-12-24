/**
 * Compilador Typst (WebAssembly) con nuestras plantillas y fuentes. Lo usan el navegador
 * (generar.ts) y la prueba que produce los PDF de muestra (muestras.test.ts): el mismo .wasm.
 */
import './sinEval' // antes que Typst: ver sinEval.ts
import { CompileFormatEnum, createTypstCompiler, type TypstCompiler } from '@myriaddreamin/typst.ts/compiler'
import { loadFonts } from '@myriaddreamin/typst.ts/dist/esm/options.init.mjs'
import type { WebAssemblyModuleRef } from '@myriaddreamin/typst.ts/dist/esm/wasm.mjs'

import type { Datos } from './datos'
import expediente from './plantillas/expediente.typ?raw'
import monali from './plantillas/monali.typ?raw'
import nota from './plantillas/nota.typ?raw'
import recibo from './plantillas/recibo.typ?raw'
import resumen from './plantillas/resumen.typ?raw'

const PLANTILLAS = { nota, expediente, resumen, recibo }

export async function crearCompilador(wasm: WebAssemblyModuleRef, fuentes: Uint8Array[]): Promise<TypstCompiler> {
  const compilador = createTypstCompiler()
  // assets: false = sin las fuentes por omisión de typst.ts, que vendrían de un CDN (regla 7).
  await compilador.init({ getModule: () => wasm, beforeBuild: [loadFonts(fuentes, { assets: false })] })
  return compilador
}

/** `logo`: PNG o JPEG de la organización para el encabezado (fase 12e). */
export async function compilar(compilador: TypstCompiler, datos: Datos, logo?: Uint8Array): Promise<Uint8Array> {
  compilador.resetShadow()
  compilador.addSource('/monali.typ', monali)
  compilador.addSource('/main.typ', PLANTILLAS[datos.tipo])
  compilador.mapShadow('/datos.json', new TextEncoder().encode(JSON.stringify({ ...datos, logo: Boolean(logo) })))
  if (logo) compilador.mapShadow('/logo', logo)
  const salida = await compilador.compile({ mainFilePath: '/main.typ', format: CompileFormatEnum.pdf, diagnostics: 'unix' })
  if (!salida.result) throw new Error(`Typst: ${JSON.stringify(salida.diagnostics)}`)
  return salida.result
}
