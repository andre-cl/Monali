import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { api } from '../api/client'
import { MiDiaBloque } from '../today/MyDay'
import { WidgetSiguienteSesion } from '../today/SiguienteSesion'
import { formatNumber } from '../ui/format'
import { LoadError, Skeleton } from '../ui/forms'
import { WidgetClinico } from './Clinicos'
import { WidgetGrafica } from './Graficas'
import type { Caja } from './acomodo'
import { MenuWidget } from './MenuWidget'
import { conMenu, diferencia, esMiDia, filtra, GRAFICAS, rango, usePeriodoTexto, WIDGETS, type Formato, type Rango, type Resumen } from './panel'

const OPCIONES: Record<Formato, (moneda: string) => Intl.NumberFormatOptions> = {
  dinero: (moneda) => ({ style: 'currency', currency: moneda }),
  conteo: () => ({}),
  porcentaje: () => ({ style: 'percent', maximumFractionDigits: 1 }),
}

function useResumen(desde: string, hasta: string) {
  return useQuery({
    queryKey: ['resumen', desde, hasta],
    queryFn: () => api<Resumen>(`/api/finanzas/resumen?desde=${desde}&hasta=${hasta}`),
    placeholderData: keepPreviousData,
    // Como Mi día: al volver a Inicio, lo recién registrado ya cuenta (los subpaneles comparten la petición).
    refetchOnMount: 'always',
  })
}

/** Un número del periodo contra el periodo anterior (fase 11e). */
function Numero({ id, r }: { id: string; r: Rango }) {
  const { t } = useTranslation()
  const texto = usePeriodoTexto()
  const actual = useResumen(r.desde, r.hasta)
  const previo = useResumen(r.previo, r.desde)
  if (actual.isError) return <LoadError error={actual.error} onRetry={() => void actual.refetch()} />
  if (actual.isPending) return <Skeleton rows={1} />

  const valor = (v: number | null, signo = false) =>
    v === null ? '—' : formatNumber(v, { ...OPCIONES[WIDGETS[id].formato](actual.data.moneda), ...(signo && { signDisplay: 'exceptZero' as const }) })
  const comparacion = () => {
    const periodo = texto(r.periodo, r.previo, r.desde, true)
    const d = diferencia(WIDGETS[id].leer(actual.data), previo.data ? WIDGETS[id].leer(previo.data) : null)
    if (d === null) return t('panel.sinBase', { periodo })
    if (d === 0) return t('panel.igual', { periodo })
    return t('panel.frente', { diferencia: valor(d, true), periodo })
  }
  const detalle = previo.isPending ? '…' : comparacion()
  return (
    <>
      <p className="widget-valor">{valor(WIDGETS[id].leer(actual.data))}</p>
      <p className="widget-comparacion" title={detalle}>
        {detalle}
      </p>
    </>
  )
}

function Grafica({ id, r }: { id: string; r: Rango }) {
  const actual = useResumen(r.desde, r.hasta)
  if (actual.isError) return <LoadError error={actual.error} onRetry={() => void actual.refetch()} />
  return <WidgetGrafica id={id} desde={r.desde} hasta={r.hasta} resumen={actual.data} />
}

/** Un subpanel de Inicio por su caja (/api/panel). Con `onPeriodo`, los que filtran llevan su menú ⋮.
 *  Con `periodo` (Estadísticas), ese rango manda sobre el de la caja. */
export function Subpanel({ caja, onPeriodo, periodo }: { caja: Caja; onPeriodo?: (c: Caja) => void; periodo?: Rango }) {
  const { t } = useTranslation()
  const texto = usePeriodoTexto()
  const { id } = caja
  if (esMiDia(id)) return <MiDiaBloque id={id} />
  const r = filtra(id) ? (periodo ?? rango(caja)) : null
  // Una cifra se ajusta a su caja y no desplaza (Inicio.css); las gráficas y tablas sí.
  const cifra = (r && !GRAFICAS.includes(id)) || id === 'alertas_activas'
  return (
    // Enfocable si desplaza: con su caja chica, el teclado también debe poder recorrerla.
    <section className={cifra ? 'widget widget-cifra' : 'widget'} aria-labelledby={`widget-${id}`} tabIndex={cifra ? undefined : 0}>
      <div className="widget-cabeza">
        <h2 id={`widget-${id}`}>{t(`panel.widgets.${id}`)}</h2>
        {conMenu(id) && onPeriodo && <MenuWidget caja={caja} onCambio={onPeriodo} />}
      </div>
      {r && <p className="widget-periodo">{texto(r.periodo, r.desde, r.hasta)}</p>}
      {id === 'siguiente_sesion' ? <WidgetSiguienteSesion caja={caja} /> : !r ? <WidgetClinico id={id} /> : GRAFICAS.includes(id) ? <Grafica id={id} r={r} /> : <Numero id={id} r={r} />}
    </section>
  )
}
