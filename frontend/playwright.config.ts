import { tmpdir } from 'node:os'
import { join } from 'node:path'

import { defineConfig, devices } from '@playwright/test'

/** Contra Django de verdad (e2e/server.sh), sirviendo el build de `npm run build`. */
const PORT = Number(process.env.E2E_PORT ?? 8765) // E2E_PORT=… si el 8765 está ocupado
process.env.E2E_PORT = String(PORT)
process.env.E2E_EMAIL ??= 'admin@ejemplo.mx'
process.env.E2E_PASSWORD ??= 'una contraseña larga de prueba 2026'
process.env.E2E_KIT ??= join(tmpdir(), 'monali-e2e-init.txt') // test-results/ se vacía al arrancar
// Segunda instalación, sin organización, para el asistente de bienvenida.
const SETUP_PORT = PORT + 1
process.env.E2E_SETUP_PORT = String(SETUP_PORT)
process.env.E2E_SETUP_TOKEN ??= join(tmpdir(), 'monali-e2e-token.txt')

export default defineConfig({
  testDir: 'e2e',
  fullyParallel: false,
  workers: 1, // una sola base: los flujos que cambian la cuenta van en orden
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? 'github' : 'list',
  use: { baseURL: `http://127.0.0.1:${PORT}`, locale: 'es-MX', trace: 'retain-on-failure' },
  projects: [
    { name: 'escritorio', use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 800 } } },
    { name: 'tablet', use: { ...devices['Desktop Chrome'], viewport: { width: 1024, height: 768 } } },
    { name: 'celular', use: { ...devices['Pixel 7'] } },
  ],
  webServer: [
    {
      command: './e2e/server.sh',
      url: `http://127.0.0.1:${PORT}/health`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
    {
      command: `E2E_PORT=${SETUP_PORT} E2E_TOKEN=${process.env.E2E_SETUP_TOKEN} ./e2e/server.sh`,
      url: `http://127.0.0.1:${SETUP_PORT}/health`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
  ],
})
