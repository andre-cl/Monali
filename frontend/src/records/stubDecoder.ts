import { vi } from 'vitest'

/** Solo para pruebas: el navegador decodifica (o no) lo que le den; node y jsdom no traen OfflineAudioContext. */
export const stubDecoder = (ok: boolean) =>
  vi.stubGlobal(
    'OfflineAudioContext',
    class {
      decodeAudioData = () => (ok ? Promise.resolve({}) : Promise.reject(new DOMException('', 'EncodingError')))
    },
  )
