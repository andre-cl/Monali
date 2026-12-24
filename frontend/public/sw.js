// Service worker de Monali (fase 12f). Solo guarda los archivos con hash del build
// (/assets/): nunca /api, nunca index.html. Sin datos de pacientes en el disco del navegador.
const CACHE = `monali-${new URLSearchParams(self.location.search).get('v') ?? 'dev'}`

self.addEventListener('install', () => self.skipWaiting())

self.addEventListener('activate', (event) => {
  // Versión nueva = caché nueva; las viejas se borran para que los hashes no se acumulen.
  event.waitUntil(
    caches
      .keys()
      .then((nombres) => Promise.all(nombres.filter((n) => n !== CACHE).map((n) => caches.delete(n))))
      .then(() => self.clients.claim()),
  )
})

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url)
  if (event.request.method !== 'GET' || url.origin !== self.location.origin || !url.pathname.startsWith('/assets/')) return
  // Cache-first: el nombre lleva el hash del contenido, así que nunca cambia.
  event.respondWith(
    caches.open(CACHE).then(async (cache) => {
      const guardada = await cache.match(event.request)
      if (guardada) return guardada
      const respuesta = await fetch(event.request)
      if (respuesta.ok) await cache.put(event.request, respuesta.clone())
      return respuesta
    }),
  )
})
