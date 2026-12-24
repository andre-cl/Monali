/**
 * Cliente de la API de Monali. Sesión por cookie (HttpOnly) y CSRF en todo lo que escribe;
 * el backend responde los errores como `{detail, code, ...}`.
 */

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly detail: string
  readonly extra: Record<string, unknown>

  constructor(status: number, body: Record<string, unknown>) {
    const detail = typeof body.detail === 'string' ? body.detail : ''
    super(detail || `HTTP ${status}`)
    this.name = 'ApiError'
    this.status = status
    this.code = typeof body.code === 'string' ? body.code : 'desconocido'
    this.detail = detail
    this.extra = Object.fromEntries(Object.entries(body).filter(([k]) => k !== 'detail' && k !== 'code'))
  }
}

const SAFE = new Set(['GET', 'HEAD', 'OPTIONS'])

function cookie(name: string): string | null {
  const found = document.cookie.split('; ').find((c) => c.startsWith(`${name}=`))
  return found ? decodeURIComponent(found.slice(name.length + 1)) : null
}

// Con HTTPS el servidor la llama __Host-csrftoken (ASVS B-06); sin HTTPS, csrftoken.
const csrfCookie = () => cookie('__Host-csrftoken') ?? cookie('csrftoken')

export async function csrfToken(): Promise<string> {
  const current = csrfCookie()
  if (current) return current
  // Leer el cuerpo cierra la petición: con no-store (ASVS B-04) quedaría abierta.
  await (await fetch('/api/auth/csrf', { credentials: 'same-origin' })).text()
  return csrfCookie() ?? ''
}

export interface RequestOptions {
  method?: string
  body?: unknown
}

export async function api<T = unknown>(path: string, { method = 'GET', body }: RequestOptions = {}): Promise<T> {
  const headers = new Headers({ Accept: 'application/json' })
  // FormData (multipart) o Blob (audio crudo, fase 13e): el navegador pone el Content-Type.
  const form = body instanceof FormData || body instanceof Blob
  if (body !== undefined && !form) headers.set('Content-Type', 'application/json')
  if (!SAFE.has(method)) headers.set('X-CSRFToken', await csrfToken())
  // Sin red o con el servidor caído fetch lanza TypeError: se vuelve ApiError para que cada pantalla lo trate igual.
  const response = await fetch(path, {
    method,
    headers,
    credentials: 'same-origin',
    body: body === undefined || form ? (body as BodyInit | undefined) : JSON.stringify(body),
  }).catch((e: unknown) => {
    if (e instanceof TypeError) throw new ApiError(0, { code: 'sin_conexion' })
    throw e
  })
  const parsed: unknown = await response.json().catch(() => ({}))
  if (!response.ok) throw new ApiError(response.status, (parsed ?? {}) as Record<string, unknown>)
  return parsed as T
}
