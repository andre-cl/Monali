// Deja en lite/nucleo lo que Monali Lite necesita para medir contraseñas como Monali: las palabras
// en español de zxcvbn-ts y unas contraseñas inventadas con la puntuación que les da Monali.
// Se corre con `make lite-muestras`.
import { writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'

const raiz = new URL('../', import.meta.url)
const require = createRequire(new URL('frontend/package.json', raiz))
const { ZxcvbnFactory } = require('@zxcvbn-ts/core')
const comun = require('@zxcvbn-ts/language-common')
const es = require('@zxcvbn-ts/language-es-es')
const escribir = (ruta, texto) => writeFileSync(new URL(`lite/nucleo/${ruta}`, raiz), texto)

// De la más usada a la menos, alternando las listas: el lugar de cada palabra es lo que pesa.
const POR_LISTA = 20_000
const { 'commonWords-es-es': comunes, 'wikipedia-es-es': wiki, 'firstnames-es-es': nombres, 'lastnames-es-es': apellidos, ...secuencias } = es.dictionary
const palabras = new Set()
for (let i = 0; i < POR_LISTA; i++) {
  for (const lista of [comunes, wiki, apellidos, nombres]) if (lista[i]) palabras.add(lista[i])
}
escribir('datos/palabras-es.txt', [...palabras].join('\n') + '\n')
escribir('datos/secuencias-es.txt', Object.values(secuencias).flat().join('\n') + '\n')

const CONOCIDAS = ['monali', 'expediente', 'consultorio', 'Mariana Sintética']
const monali = new ZxcvbnFactory({ dictionary: { ...comun.dictionary, ...es.dictionary }, graphs: comun.adjacencyGraphs })
let semilla = 7
const azar = (n) => {
  semilla = (semilla * 1103515245 + 12345) % 2147483648
  return Math.floor(semilla / 65536) % n
}
const de = (lista) => lista[azar(lista.length)]
const mayus = (t) => t[0].toUpperCase() + t.slice(1)
const claves = comun.dictionary['passwords-common']
const FORMAS = [
  () => `${de(comunes)} ${de(comunes)} ${de(comunes)} ${de(comunes)}`,
  () => de(comunes.slice(0, 2000)) + de(comunes.slice(0, 2000)),
  () => `${mayus(de(nombres))}${mayus(de(apellidos))}${1950 + azar(60)}`,
  () => de(claves) + de(claves),
  () => `${1 + azar(28)}/${1 + azar(12)}/${1950 + azar(70)}${de(nombres)}`,
  () => de(['qwertyuiop', '1qaz2wsx', 'asdfghjkl']) + azar(10000),
  () => de(['monali', 'expediente', 'consultorio', 'Mariana']) + de(comunes) + azar(100),
  () => Array.from({ length: 12 }, () => String.fromCharCode(33 + azar(94))).join(''),
]
const fijas = [
  'contraseña', 'monali2026', 'Qwerty123456!', 'girasol tranvía cuaderno lluvia 41', 'contraseña sintética',
  'enerofebreromarzo2024', 'unodostrescuatro', 'rojoverdeazul1234', 'consultorio monali 2026',
  'mariana sintetica', 'aaaaaaaaaaaaaaaa', 'abcabcabcabcabc',
]
const muestra = [...fijas, ...Array.from({ length: 400 }, (_, i) => FORMAS[i % FORMAS.length]())]
const puntos = muestra.map((clave) => [clave, monali.check(clave, CONOCIDAS).score])
escribir('tests/muestras/claves.json', JSON.stringify(puntos) + '\n')
