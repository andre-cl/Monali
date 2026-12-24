/**
 * PDF en el navegador. El compilador (~28 MB de WebAssembly) y las fuentes se
 * cargan desde la propia app la primera vez que se pide un PDF, nunca antes ni desde internet.
 */
import type { TypstCompiler } from '@myriaddreamin/typst.ts/compiler'
import wasmUrl from '@myriaddreamin/typst-ts-web-compiler/pkg/typst_ts_web_compiler_bg.wasm?url'

import type { Datos } from './datos'

const FUENTES = import.meta.glob<string>('./fuentes/*.ttf', { query: '?url', import: 'default', eager: true })

let listo: Promise<{ compilador: TypstCompiler; compilar: typeof import('./compilar').compilar }> | null = null

function cargar() {
  listo ??= (async () => {
    const [mod, fuentes] = await Promise.all([
      import('./compilar'),
      Promise.all(Object.values(FUENTES).map(async (url) => new Uint8Array(await (await fetch(url)).arrayBuffer()))),
    ])
    return { compilador: await mod.crearCompilador(wasmUrl, fuentes), compilar: mod.compilar }
  })().catch((error: unknown) => {
    listo = null // que el siguiente intento vuelva a cargar
    throw error
  })
  return listo
}

/** Con `conLogo`, el logo de la organización va en el encabezado (fase 12e). */
export async function generarPdf(datos: Datos, conLogo = false): Promise<Blob> {
  const [{ compilador, compilar }, logo] = await Promise.all([cargar(), conLogo ? logoOrg() : undefined])
  const bytes = await compilar(compilador, datos, logo)
  return new Blob([bytes as Uint8Array<ArrayBuffer>], { type: 'application/pdf' })
}

async function logoOrg(): Promise<Uint8Array | undefined> {
  const respuesta = await fetch('/api/org/logo', { credentials: 'same-origin' })
  return respuesta.ok ? new Uint8Array(await respuesta.arrayBuffer()) : undefined
}

export function descargar(blob: Blob, nombre: string): void {
  const url = URL.createObjectURL(blob)
  Object.assign(document.createElement('a'), { href: url, download: nombre }).click()
  URL.revokeObjectURL(url)
}
