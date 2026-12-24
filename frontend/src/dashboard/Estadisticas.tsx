import { useState } from 'react'
import { Tab, TabList, TabPanel, Tabs } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { addDays } from '../agenda/dates'
import { mesActual, mesRango } from '../finance/finanzas'
import { Gastos } from '../finance/Gastos'
import { DateInput, LoadError, Skeleton } from '../ui/forms'
import '../ui/ui.css'
import './Inicio.css'
import { primerHueco, type Caja } from './acomodo'
import { conocido, posicion, rangoFechas, usePanel } from './panel'
import { Subpanel } from './Subpanel'

/** Lo que muestra Estadísticas, por pestaña y en qué orden: fijo, no se personaliza. */
const ESTADISTICAS = [
  { id: 'pacientes', widgets: ['pacientes_total', 'pacientes_activos', 'pacientes_nuevos', 'alertas_activas'] },
  { id: 'consultas', widgets: ['citas_completadas', 'no_asistio', 'ocupacion'] },
  { id: 'finanzas', widgets: ['cobrado', 'pendiente', 'gastos', 'utilidad', 'serie_mensual', 'por_terapeuta'] },
  { id: 'pruebas', widgets: ['evolucion_pruebas'] },
  { id: 'diagnosticos', widgets: ['diagnosticos_frecuentes'] },
]

/** Del 1º al último día del mes 'AAAA-MM', ambos incluidos. */
const mesCompleto = (mes: string) => ({ desde: `${mes}-01`, hasta: addDays(mesRango(mes).hasta, -1) })

type Fechas = { desde: string; hasta: string }

/** Desde y Hasta, ambos incluidos.
 *  Mientras el rango escrito no es válido, los widgets siguen con el último válido. */
function SelectorRango({ valido, onChange }: { valido: Fechas; onChange: (f: Fechas) => void }) {
  const { t } = useTranslation()
  const [campos, setCampos] = useState(valido)
  const malo = Boolean(campos.desde && campos.hasta && campos.hasta < campos.desde)
  const cambiar = (f: Fechas) => {
    setCampos(f)
    if (f.desde && f.hasta && f.hasta >= f.desde) onChange(f)
  }
  return (
    <div className="selector-rango">
      <DateInput label={t('estadisticas.desde')} value={campos.desde} onChange={(desde) => cambiar({ ...campos, desde })} />
      <DateInput
        label={t('estadisticas.hasta')}
        value={campos.hasta}
        onChange={(hasta) => cambiar({ ...campos, hasta })}
        error={malo ? t('estadisticas.rangoInvalido') : undefined}
      />
    </div>
  )
}

/** Las cifras del periodo en widgets como Inicio, en pestañas por categoría con el acomodo fijo; los gastos, en Finanzas. */
export function Estadisticas() {
  const { t } = useTranslation()
  const panel = usePanel()
  const [fechas, setFechas] = useState(() => mesCompleto(mesActual()))

  if (panel.isPending) return <Skeleton />
  if (panel.isError) return <LoadError error={panel.error} onRetry={() => void panel.refetch()} />
  // El servidor dice qué puede ver este rol (ofrecidos); cada pestaña se acomoda en orden, sin dejar huecos.
  const periodo = rangoFechas(fechas.desde, fechas.hasta)
  const categorias = ESTADISTICAS.map(({ id, widgets }) => {
    const cajas: Caja[] = []
    for (const w of widgets) {
      const o = panel.data.ofrecidos.find((x) => x.id === w)
      // Evolución y Diagnósticos son lo único de su pestaña: ocupan lo que se ve sin desplazar (8 filas).
      if (o && conocido(w)) cajas.push(primerHueco(cajas, w, o.w, ['evolucion_pruebas', 'diagnosticos_frecuentes'].includes(w) ? 8 : o.h))
    }
    return { id, cajas }
  }).filter((c) => c.cajas.length > 0 || c.id === 'finanzas') // Finanzas lleva la tabla de gastos

  return (
    <div className="inicio pantalla">
      <div className="encabezado">
        <h1 id="titulo">{t('estadisticas.titulo')}</h1>
        <SelectorRango valido={fechas} onChange={setFechas} />
      </div>
      <Tabs className="pestanas">
        <TabList aria-label={t('estadisticas.titulo')}>
          {categorias.map((c) => (
            <Tab key={c.id} id={c.id}>
              {t(`estadisticas.categorias.${c.id}`)}
            </Tab>
          ))}
        </TabList>
        {categorias.map((c) => (
          <TabPanel key={c.id} id={c.id}>
            <ul className="inicio-cuadricula">
              {c.cajas.map((caja) => (
                <li key={caja.id} className="inicio-celda" style={posicion(caja)}>
                  <Subpanel caja={caja} periodo={periodo} />
                </li>
              ))}
            </ul>
            {c.id === 'finanzas' && <Gastos desde={periodo.desde} hasta={periodo.hasta} />}
          </TabPanel>
        ))}
      </Tabs>
    </div>
  )
}
