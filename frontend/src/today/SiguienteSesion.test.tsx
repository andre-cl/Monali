import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { ready } from '../crypto/envelope'
import { b64e, buildUserBundle, randomKey } from '../crypto/keys'
import { keyring } from '../crypto/keyring'
import { signPublic } from '../crypto/signing'
import '../i18n'
import { encryptSection, grantFor, recordKeyId } from '../records/client'
import { WidgetSiguienteSesion } from './SiguienteSesion'

// jsdom: TextEncoder da el Uint8Array de Node y libsodium exige el de la ventana (como Clinicos.test).
vi.hoisted(() => {
  const Base = globalThis.TextEncoder
  globalThis.TextEncoder = class extends Base {
    encode(input?: string) {
      return new Uint8Array(super.encode(input))
    }
  } as typeof TextEncoder
})

// Sobres de verdad (libsodium): el widget abre la entrega y descifra «Para la siguiente sesión».
const YO = 7
const PASSWORD = 'una frase larga para las pruebas 2026'
const EXP = '3f1c2a4e-0000-4000-8000-000000000001'
const CITA = { uid: 'c1', terapeuta: YO, paciente: 3, paciente_nombre: 'Lucía Sintética', tipo: 1, sala: null, liga: '', inicio: '2026-12-17T17:00:00Z', fin: '2026-12-17T17:50:00Z', estado: 'confirmada', serie: null, confirmo_asistencia: null }

let siguiente: Record<string, unknown> = {}
let detalle: unknown

beforeAll(async () => {
  await ready
  const { bundle: b } = buildUserBundle(PASSWORD, 1, 8192)
  keyring.unlockWithPassword(PASSWORD, {
    usuario: YO, publica: b.publica, firma_publica: b.firma_publica, publica_firma: b.publica_firma,
    firma_servidor: b.firma_publica, cifrado: 'standard', privada: b.privada, recuperacion: b.recuperacion, kdf: b.kdf, organizacion: null,
  })
  const me = keyring.current()!
  const key = randomKey()
  const kid = recordKeyId(EXP, 1)
  const g = grantFor(key, kid, YO, me.publicKey, me.privateKey)
  detalle = {
    uid: EXP, responsable: YO, pacientes: [3], version_llave: 1, rotacion_pendiente: false, creado: '2026-01-01T00:00:00Z', acceso: null, adjuntos: [],
    llaves: [{ key_id: kid, sobre: g.sobre, firma: g.firma, firmado_por: YO, firmante_publica: b64e(signPublic(me.privateKey)), version: 1 }],
    secciones: {
      siguiente_sesion: { version: 1, autor: YO, fecha: '2026-12-10T00:00:00Z', sobre: encryptSection(key, kid, EXP, 'siguiente_sesion', 1, { texto: 'Retomar el registro de sueño' }).sobre },
    },
  }
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input)
    let out: unknown = {}
    if (url.includes('/api/mi-dia/siguiente?alcance=')) out = { cita: siguiente[new URL(url, 'http://x').searchParams.get('alcance')!] ?? null }
    else if (url.endsWith(`/api/expedientes/${EXP}`)) out = detalle
    else if (url.endsWith('/api/org')) out = { zona_horaria: 'America/Mexico_City' }
    return new Response(JSON.stringify(out), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
})

afterEach(cleanup)
afterAll(() => {
  keyring.lock()
  vi.restoreAllMocks()
})

const monta = (alcance?: 'hoy' | 'proxima') =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <WidgetSiguienteSesion caja={{ id: 'siguiente_sesion', x: 0, y: 0, w: 4, h: 4, alcance }} />
      </MemoryRouter>
    </QueryClientProvider>,
  )

describe('Para la siguiente sesión', () => {
  it('descifra lo anotado en el expediente del paciente de la siguiente cita', async () => {
    siguiente = { hoy: { ...CITA, expedientes: [EXP] } }
    monta()
    expect(await screen.findByText('Retomar el registro de sueño')).toBeTruthy()
    expect(screen.getByText('Lucía Sintética')).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Abrir expediente' }).getAttribute('href')).toBe(`/expedientes/${EXP}`)
  })

  it('sin más citas hoy, o sin citas próximas, lo dice', async () => {
    siguiente = {}
    monta()
    expect(await screen.findByText('No hay más citas hoy.')).toBeTruthy()
    cleanup()
    monta('proxima')
    expect(await screen.findByText('No tienes citas próximas.')).toBeTruthy()
  })

  it('un paciente sin expediente no tiene nada que leer', async () => {
    siguiente = { proxima: { ...CITA, expedientes: [] } }
    monta('proxima')
    expect(await screen.findByText('Lucía Sintética')).toBeTruthy()
    expect(screen.getByText('Este paciente aún no tiene expediente.')).toBeTruthy()
  })

  it('con las llaves bloqueadas pide desbloquear', async () => {
    siguiente = { hoy: { ...CITA, expedientes: [EXP] } }
    vi.spyOn(keyring, 'isUnlocked').mockReturnValue(false)
    monta()
    expect(await screen.findByText(/Desbloquea tus llaves/)).toBeTruthy()
    vi.mocked(keyring.isUnlocked).mockRestore()
  })
})
