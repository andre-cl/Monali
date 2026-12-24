import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

import pkg from './package.json' with { type: 'json' }

// En desarrollo, Vite (puerto 5173) reenvía a Django (8000) lo que no es del frontend.
const django = 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  define: { __APP_VERSION__: JSON.stringify(pkg.version) },
  server: {
    proxy: { '/api': django, '/admin': django, '/static': django, '/health': django },
  },
  build: {
    // Sin mapas de código en producción: no publicamos el fuente sin minificar.
    sourcemap: false,
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['src/test-setup.ts'],
    exclude: ['e2e/**', 'node_modules/**'],
  },
})
