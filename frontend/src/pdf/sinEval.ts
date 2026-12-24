/**
 * El compilador Typst (wasm-bindgen / js-sys) crea unas cuantas funciones desde cadenas con
 * `Function(...)`: el objeto global y stubs que devuelven una constante o lanzan un error. La CSP
 * sin 'unsafe-eval' (backend/config/csp.py) lo bloquea y el PDF no sale. Aquí esas cadenas
 * EXACTAS se responden con su equivalente, sin evaluar nada; cualquier otra va al Function de
 * siempre, y la CSP la sigue bloqueando. Se carga solo con el compilador de PDF.
 *
 * shortcut: lista fija sacada de typst.ts 0.7 (su .wasm y options.init.mjs); si una versión nueva agrega otra,
 * el PDF falla con un EvalError en consola y hay que sumarla aquí.
 */
const dummy = (what: string) => () => {
  throw new Error(`Dummy ${what}`)
}
const KNOWN: Record<string, (...args: never[]) => unknown> = {
  'return this': () => globalThis,
  'return 0': () => 0,
  'return true': () => true,
  'path\nreturn path': (path: never) => path,
  // typst.ts (loadFonts) importa así; un import() normal sigue sujeto a script-src 'self'.
  'm\nreturn import(m)': (m: never) => import(/* @vite-ignore */ m),
  "throw new Error('Dummy AccessModel, please initialize compiler with withAccessModel()')": dummy(
    'AccessModel, please initialize compiler with withAccessModel()',
  ),
  "throw new Error('Dummy Registry, please initialize compiler with withPackageRegistry()')": dummy(
    'Registry, please initialize compiler with withPackageRegistry()',
  ),
}
const known = (args: unknown[]) => (args.every((a) => typeof a === 'string') ? KNOWN[args.join('\n')] : undefined)

const native = globalThis.Function
globalThis.Function = new Proxy(native, {
  apply: (target, self, args: unknown[]) => known(args) ?? Reflect.apply(target, self, args),
  construct: (target, args: unknown[], newTarget) => known(args) ?? (Reflect.construct(target, args, newTarget) as object),
})
