import { useEffect, type ReactNode } from 'react'
import { Tab, TabList, TabPanel, Tabs } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router'

import { AssessmentSettings } from '../assessments/Switches'
import { AppointmentTypes, BookingSettings, ScheduleSettings } from '../agenda/AgendaSettings'
import { Account } from '../auth/Account'
import { AuditLog } from '../org/AuditLog'
import { Backups } from '../org/Backups'
import { AiSettings } from '../org/AiSettings'
import { Channels } from '../org/Channels'
import { Export } from '../org/Export'
import { Import } from '../org/Import'
import { Organization } from '../org/Organization'
import { Templates } from '../templates/Templates'
import { Floating } from '../ui/Floating'
import { SectionIcon } from './icons'
import type { Role } from './nav'
import { AboutText } from './pages/About'
import { Preferences } from './Preferences'
import { sectionFor, sectionsFor, type SectionId } from './settings'

export const PARAM = 'ajustes'

/** Inicio se edita en su propia ruta, a pantalla completa: aquí solo la puerta. */
function InicioAjustes() {
  const { t } = useTranslation()
  return (
    <section aria-labelledby="titulo-ajustes-inicio">
      <h1 id="titulo-ajustes-inicio">{t('ajustes.inicio')}</h1>
      <p className="detalle">{t('ajustes.inicioTexto')}</p>
      <Link className="boton" to="/inicio/editar">
        {t('inicio.editar')}
      </Link>
    </section>
  )
}

const CONTENT: Record<SectionId, () => ReactNode> = {
  preferencias: () => <Preferences />,
  cuenta: () => <Account />,
  inicio: () => <InicioAjustes />,
  horario: () => <ScheduleSettings />,
  tipos: () => <AppointmentTypes />,
  reservas: () => <BookingSettings />,
  plantillas: () => <Templates />,
  pruebas: () => <AssessmentSettings />,
  organizacion: () => <Organization />,
  respaldos: () => <Backups />,
  exportar: () => <Export />,
  importar: () => <Import />,
  avisos: () => <Channels />,
  ia: () => <AiSettings />,
  bitacora: () => <AuditLog />,
  acerca: () => (
    <section>
      <AboutText />
    </section>
  ),
}

/** La configuración: una ventana flotante con secciones. Abierta mientras la URL lleve `?ajustes=<sección>`. */
export function SettingsWindow({ role }: { role: Role }) {
  const { t } = useTranslation()
  const [params, setParams] = useSearchParams()
  const wanted = params.get(PARAM)
  const go = (id: string | null) =>
    setParams(
      (p) => {
        if (id === null) p.delete(PARAM)
        else p.set(PARAM, id)
        return p
      },
      // Cambiar de sección no apila historia: «atrás» cierra la ventana.
      { replace: id !== null && wanted !== null },
    )

  // En celular las secciones van en una fila que se desliza: que la activa quede a la vista.
  useEffect(() => {
    document.querySelector('.ajustes-pestanas > [role="tablist"] > [role="tab"][data-selected]')?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
  }, [wanted])

  return (
    <Floating open={wanted !== null} onClose={() => go(null)} className="ajustes-ventana" aria-label={t('app.configuracion')}>
      {wanted !== null && (
        <Tabs orientation="vertical" selectedKey={sectionFor(role, wanted)} onSelectionChange={(key) => go(String(key))} className="ajustes-pestanas">
          <TabList aria-label={t('app.configuracion')}>
            {sectionsFor(role).map((s, i, all) => (
              // Cada grupo empieza con su título (solo visual: las pestañas ya dicen qué son).
              <Tab key={s.id} id={s.id} data-grupo={s.grupo !== all[i - 1]?.grupo ? (s.grupo ? t(s.grupo) : '') : undefined}>
                <SectionIcon name={s.id} />
                <span>{t(s.label)}</span>
              </Tab>
            ))}
          </TabList>
          {sectionsFor(role).map((s) => (
            <TabPanel key={s.id} id={s.id} className="ajustes-panel">
              {CONTENT[s.id]()}
            </TabPanel>
          ))}
        </Tabs>
      )}
    </Floating>
  )
}
