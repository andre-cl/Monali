import '@fontsource-variable/atkinson-hyperlegible-next'
import '@fontsource-variable/fraunces'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import App from './App.tsx'

const root = document.getElementById('root')
if (!root) throw new Error('#root no existe en index.html')

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
)

// PWA (fase 12f): solo en el build; en desarrollo Vite sirve módulos que no deben quedarse en caché.
// La versión en la URL cambia el service worker en cada versión y con él su caché.
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  void navigator.serviceWorker.register(`/sw.js?v=${__APP_VERSION__}`)
}
