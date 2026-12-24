// Deja en lite/nucleo lo que Monali Lite necesita para medir contraseñas como Monali: las listas de
// palabras, los teclados y los cambios de letras de zxcvbn-ts, y miles de contraseñas inventadas con los
// intentos que les calcula Monali. Se corre con `make lite-muestras`.
import { writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'

const raiz = new URL('../', import.meta.url)
const require = createRequire(new URL('frontend/package.json', raiz))
const { Options, ZxcvbnFactory } = require('@zxcvbn-ts/core')
const comun = require('@zxcvbn-ts/language-common')
const es = require('@zxcvbn-ts/language-es-es')
const escribir = (ruta, texto) => writeFileSync(new URL(`lite/nucleo/${ruta}`, raiz), texto)

// Una lista por bloque, de la palabra más usada a la menos: su lugar es lo que pesa.
const listas = { ...comun.dictionary, ...es.dictionary }
// adivinar.rs distingue las listas por su lugar: la primera, las cinco que siguen y las secuencias.
const PRIMERAS = 'diceware-common passwords-common commonWords-es-es firstnames-es-es lastnames-es-es wikipedia-es-es'
if (!Object.keys(listas).join(' ').startsWith(`${PRIMERAS} cardinalNumbers-es-es `)) throw new Error('cambiaron las listas')
escribir('datos/palabras.txt', Object.values(listas).map((lista) => lista.join('\n')).join('\n\n') + '\n')
const teclados = Object.entries(comun.adjacencyGraphs).map(([nombre, teclas]) => ({ pad: nombre.includes('keypad'), teclas }))
escribir('datos/patrones.json', JSON.stringify({ teclados, cambios: Object.entries(new Options().l33tTable) }) + '\n')

const CONOCIDAS = ['monali', 'expediente', 'consultorio', 'Mariana Sintética', '7654321', 'Consultorio Jacaranda']
const monali = new ZxcvbnFactory({ dictionary: listas, graphs: comun.adjacencyGraphs })
let semilla = 7
const azar = (n) => {
  semilla = (Math.imul(semilla, 1103515245) + 12345) & 0x7fffffff
  return Math.floor((semilla / 0x80000000) * n)
}
const de = (lista) => lista[azar(lista.length)]
const mayus = (t) => t[0].toUpperCase() + t.slice(1)
const alReves = (t) => [...t].reverse().join('')
const veces = (n, f) => Array.from({ length: n }, f)
const simbolos = (n) => veces(n, () => String.fromCharCode(33 + azar(94))).join('')
const {
  'passwords-common': claves, 'diceware-common': dados, 'commonWords-es-es': comunes, 'firstnames-es-es': nombres,
  'lastnames-es-es': apellidos, 'wikipedia-es-es': wiki, ...resto
} = listas
const secuencias = Object.values(resto)
const frecuentes = comunes.slice(0, 2000)
const cambios = Object.fromEntries(Object.entries(new Options().l33tTable))
const cambiar = (t) => [...t].map((c) => (cambios[c] && azar(2) ? de(cambios[c]) : c)).join('')
const revolver = (t) => [...t].map((c) => (azar(3) ? c : c.toUpperCase())).join('')
const anio = () => 1950 + azar(80)
const seguidas = (n) => {
  const lista = de(secuencias)
  const i = azar(lista.length)
  return veces(n, (_, k) => lista[(i + k) % lista.length])
}
const FORMAS = [
  // Frases.
  () => veces(3, () => de(comunes)).join(' '),
  () => veces(4, () => de(comunes)).join(' '),
  () => veces(5, () => de(frecuentes)).join(' '),
  () => veces(3, () => de(frecuentes)).join(de([' ', '-', '_', '.', ''])),
  () => veces(3 + azar(2), () => de(dados)).join(de(['-', ' ', ''])),
  () => `${mayus(de(frecuentes))} ${de(wiki)} ${de(comunes)} ${azar(100)}.`,
  () => veces(4, () => mayus(de(frecuentes))).join(''),
  () => `${de(frecuentes)}, ${de(frecuentes)}; ${de(frecuentes)}: ${de(frecuentes)}`,
  // Una o dos palabras con algo más.
  () => de(frecuentes) + de(frecuentes),
  () => mayus(de(comunes)) + de(comunes) + azar(1000) + de(['', '!', '.', '#', '*']),
  () => mayus(de(wiki)) + azar(10000) + de(['!', '$', '?']),
  () => `${mayus(de(nombres))}${mayus(de(apellidos))}${anio()}`,
  () => `${de(nombres)}.${de(apellidos)}@${de(wiki)}`,
  () => de(claves) + de(claves),
  () => de(claves) + de(comunes) + azar(100),
  // Cambiadas, al revés, con mayúsculas.
  () => cambiar(de(comunes) + de(frecuentes)),
  () => cambiar(`${mayus(de(nombres))} ${de(apellidos)} ${azar(100)}`),
  () => cambiar(de(claves)) + cambiar(de(dados)),
  () => alReves(de(comunes)) + de(comunes),
  () => alReves(cambiar(de(comunes) + de(wiki))),
  () => revolver(de(comunes) + de(comunes)),
  () => mayus(de(comunes)).toUpperCase() + de(comunes) + azar(10),
  // Fechas y años.
  () => `${1 + azar(28)}${de(['/', '-', '.', ' ', '_', ''])}${1 + azar(12)}/${anio()}${de(nombres)}`,
  () => { const s = de(['/', '-', '.', ' ', '_']); return [1 + azar(31), 1 + azar(12), anio()].join(s) + de(comunes) },
  () => { const s = de(['/', '-', '.', '']); return de(apellidos) + [anio(), 1 + azar(12), 1 + azar(31)].join(s) },
  () => de(frecuentes) + String(10000 + azar(90000)) + String(100 + azar(900)),
  () => String(azar(32768)) + String(azar(32768)) + String(azar(32768)),
  () => `${anio()}${de(frecuentes)}${anio()}`,
  // Teclado, repeticiones y secuencias.
  () => de(['qwertyuiop', '1qaz2wsx', 'asdfghjkl', 'zxcvbnm', '!QAZ2wsx', 'azertyuiop', 'qwertz', '7894561230', 'poiuytrewq', 'ñlkjhgf', '1qAZxsw2']) + azar(10000),
  () => de(['qwerty', 'QWERasdf', 'zaq12wsx', 'aoeuidhtns', '159753', 'йцукен']) + de(comunes),
  () => { const t = de(frecuentes); return t.repeat(2 + azar(3)) + azar(10) },
  () => { const t = simbolos(1 + azar(4)); return t.repeat(3 + azar(6)) },
  () => de(['abcdefgh', 'zyxwvuts', '13579', '9876543210', 'aeimqu', 'ABCDEF', 'αβγδεζ', 'cbabcd']) + de(comunes),
  () => seguidas(3 + azar(4)).join(de(['', ' ', '-', '_', '.', '..', ' - '])),
  () => seguidas(3).map(mayus).join('') + azar(10000),
  () => cambiar(seguidas(3).join(de(['', ' ']))) + de(frecuentes),
  () => `${de(seguidas(1))}_${de(seguidas(1))}-${de(seguidas(1))}. ${de(seguidas(1))}`,
  // Lo que otra persona sabe de quien la escribe.
  () => de(['monali', 'Expediente', 'consultorio', 'Mariana', 'Mariana Sintética']) + de(comunes) + azar(100),
  () => de(CONOCIDAS) + de(['', ' ', '-', 'x', 'X']) + de(CONOCIDAS) + azar(1000),
  () => cambiar(de(CONOCIDAS).toLowerCase()) + alReves(de(CONOCIDAS)),
  // Al azar.
  () => simbolos(8 + azar(5)),
  () => simbolos(6) + de(comunes),
  () => de(comunes) + de(['ñ', '¿', 'É', 'ß', '😀', '👩‍⚕️', '漢字', 'İ', 'Σ', 'ÿ', '×']) + de(comunes) + azar(100),
  () => `${simbolos(3)} ${simbolos(3)} ${simbolos(3)} ${simbolos(3)}`,
]
const fijas = [
  'contraseña', 'monali2026', 'Qwerty123456!', 'girasol tranvía cuaderno lluvia 41', 'contraseña sintética',
  'enerofebreromarzo2024', 'unodostrescuatro', 'rojoverdeazul1234', 'consultorio monali 2026',
  'mariana sintetica', 'aaaaaaaaaaaaaaaa', 'abcabcabcabcabc', 'ñññññññññññ', '😀😀😀😀😀😀', '😀🎈🦜🌵🚲🍋',
  '!'.repeat(300), 'aA1 '.repeat(63) + 'xyz😀', '1!|7<9'.repeat(12), 'ab1!'.repeat(80), 'x'.repeat(255) + '😀',
  'lunes-martes--miércoles', 'uno..dos.tres', ...'!1|7<69'.split('').map((c) => c.repeat(256)), [...Array(250).keys()].map((i) => '14!|<35@70$'[(i * i * 7 + (i >> 3)) % 11]).join(''),
  ' ', '            ', '1',
]
const muestra = [...fijas, ...veces(FORMAS.length * 150, (_, i) => FORMAS[i % FORMAS.length]())]
const casos = [...new Set(muestra)].map((clave) => {
  const { score, guessesLog10 } = monali.check(clave, CONOCIDAS)
  return [clave, score, Number(guessesLog10.toFixed(6))]
})
// zxcvbn-ts mide qué tan cerca está un año del año en curso.
escribir('tests/muestras/claves.json', `{"anio":${new Date().getFullYear()},"casos":[\n${casos.map((c) => JSON.stringify(c)).join(',\n')}\n]}\n`)
