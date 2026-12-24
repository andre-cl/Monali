/**
 * Revisión de contraseña fuerte en el navegador. El servidor solo recibe la llave de acceso
 * derivada, así que no puede revisarla: lo hacemos aquí antes de derivar.
 * zxcvbn y sus diccionarios pesan; se cargan aparte solo en las pantallas que piden contraseña.
 */
import type { ZxcvbnFactory } from '@zxcvbn-ts/core'

export const MIN_LENGTH = 12
const MIN_SCORE = 3

export interface Strength {
  ok: boolean
  score: number
  warning: string
  suggestions: string[]
}

let factory: Promise<{ es: ZxcvbnFactory; en: ZxcvbnFactory }> | null = null

function load() {
  factory ??= (async () => {
    const [{ ZxcvbnFactory }, common, es] = await Promise.all([
      import('@zxcvbn-ts/core'),
      import('@zxcvbn-ts/language-common'),
      import('@zxcvbn-ts/language-es-es'),
    ])
    const base = {
      dictionary: { ...common.dictionary, ...es.dictionary },
      graphs: common.adjacencyGraphs,
    }
    return {
      es: new ZxcvbnFactory({ ...base, translations: es.translations }),
      en: new ZxcvbnFactory(base),
    }
  })()
  return factory
}

export async function checkPassword(password: string, userInputs: string[], language = 'es-MX'): Promise<Strength> {
  const zxcvbn = await load()
  // El nombre de la app es lo primero que se le ocurre a cualquiera: cuenta como palabra conocida.
  const known = ['monali', 'expediente', 'consultorio', ...userInputs]
  const result = (language.startsWith('es') ? zxcvbn.es : zxcvbn.en).check(password, known)
  return {
    ok: password.length >= MIN_LENGTH && result.score >= MIN_SCORE,
    score: result.score,
    warning: result.feedback.warning ?? '',
    suggestions: result.feedback.suggestions,
  }
}
