import { MutationCache, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import { I18nProvider } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { RouterProvider, createBrowserRouter, createMemoryRouter } from 'react-router'

import './app/theme.css'
import { routes } from './app/routes'
import './i18n'
import { avisarError, mensajeError } from './ui/avisos'
import { Avisos } from './ui/RegionAvisos'


/** `initialPath` solo en pruebas (memoria en vez de la barra de direcciones). */
export default function App({ initialPath }: { initialPath?: string }) {
  const [router] = useState(() =>
    initialPath ? createMemoryRouter(routes, { initialEntries: [initialPath] }) : createBrowserRouter(routes),
  )
  const { i18n } = useTranslation()
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: { queries: { staleTime: 30_000 } },
        // Una mutación sin onError propio no falla en silencio.
        mutationCache: new MutationCache({ onError: (e, _v, _c, m) => void (m.options.onError || avisarError(mensajeError(e, i18n.t))) }),
      }),
  )
  return (
    // Fechas y calendarios de react-aria en el idioma de la app (dd/mm/aaaa en México), no en el del navegador.
    <I18nProvider locale={i18n.language === 'en' ? 'en-US' : 'es-MX'}>
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
        <Avisos />
      </QueryClientProvider>
    </I18nProvider>
  )
}
