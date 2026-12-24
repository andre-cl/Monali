import { useTranslation } from 'react-i18next'

import { AssessmentSwitches } from '../assessments/Switches'
import { LANGUAGES, setLanguage } from '../i18n'
import { TourRestart } from '../tour/Tour'
import { setPrefs, usePrefs, type Prefs } from '../ui/prefs'
import { useMe } from './session'

const DATES: readonly Prefs['fecha'][] = ['auto', 'dmy', 'mdy', 'ymd']
const HOURS: readonly Prefs['hora'][] = ['auto', '24', '12']
const VIEWS: readonly Prefs['vista'][] = ['larga', 'corta', 'numeros']
const WEEKDAYS: readonly Exclude<Prefs['diaSemana'], 'no'>[] = ['largo', 'corto']
const WEEK_STARTS: readonly Prefs['semana'][] = ['lunes', 'domingo']

/** Preferencias de este navegador: idioma, cómo se escriben y se muestran fechas y horas, inicio de semana, tema (pendiente). */
export function Preferences() {
  const { t, i18n } = useTranslation()
  const prefs = usePrefs()
  const role = useMe().data?.rol
  return (
    <section aria-labelledby="titulo-preferencias" className="preferencias">
      <h1 id="titulo-preferencias">{t('ajustes.preferencias')}</h1>
      <p className="detalle">{t('ajustes.preferenciasTexto')}</p>
      <div className="campo">
        <span className="etiqueta-campo" id="idioma-etiqueta">
          {t('app.idioma')}
        </span>
        <div className="idiomas" role="group" aria-labelledby="idioma-etiqueta">
          {LANGUAGES.map((lng) => (
            <button key={lng} type="button" lang={lng} aria-pressed={i18n.language === lng} onClick={() => setLanguage(lng)}>
              {lng === 'en' ? 'English' : 'Español'}
            </button>
          ))}
        </div>
      </div>
      <div className="campo">
        <label htmlFor="pref-fecha">{t('ajustes.fecha')}</label>
        <select id="pref-fecha" value={prefs.fecha} onChange={(e) => setPrefs({ fecha: e.target.value as Prefs['fecha'] })}>
          {DATES.map((f) => (
            <option key={f} value={f}>
              {t(`ajustes.fechas.${f}`)}
            </option>
          ))}
        </select>
      </div>
      <div className="campo">
        <label htmlFor="pref-vista">{t('ajustes.vista')}</label>
        <select id="pref-vista" value={prefs.vista} onChange={(e) => setPrefs({ vista: e.target.value as Prefs['vista'] })}>
          {VIEWS.map((v) => (
            <option key={v} value={v}>
              {t(`ajustes.vistas.${v}`)}
            </option>
          ))}
        </select>
      </div>
      <div className="campo">
        <label className="casilla-simple">
          <input
            type="checkbox"
            checked={prefs.diaSemana !== 'no'}
            onChange={(e) => setPrefs({ diaSemana: e.target.checked ? 'largo' : 'no' })}
          />
          {t('ajustes.diaSemana')}
        </label>
        {prefs.diaSemana !== 'no' && (
          <div className="idiomas" role="group" aria-label={t('ajustes.diaSemana')}>
            {WEEKDAYS.map((d) => (
              <button key={d} type="button" aria-pressed={prefs.diaSemana === d} onClick={() => setPrefs({ diaSemana: d })}>
                {t(`ajustes.diasSemana.${d}`)}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="campo">
        <label htmlFor="pref-semana">{t('ajustes.semana')}</label>
        <select id="pref-semana" value={prefs.semana} onChange={(e) => setPrefs({ semana: e.target.value as Prefs['semana'] })}>
          {WEEK_STARTS.map((w) => (
            <option key={w} value={w}>
              {t(`ajustes.semanas.${w}`)}
            </option>
          ))}
        </select>
      </div>
      <div className="campo">
        <label htmlFor="pref-hora">{t('ajustes.hora')}</label>
        <select id="pref-hora" value={prefs.hora} onChange={(e) => setPrefs({ hora: e.target.value as Prefs['hora'] })}>
          {HOURS.map((h) => (
            <option key={h} value={h}>
              {t(`ajustes.horas.${h}`)}
            </option>
          ))}
        </select>
      </div>
      {/* shortcut: el tema oscuro aún no existe; el control se muestra deshabilitado hasta implementarlo. */}
      <div className="campo">
        <label htmlFor="pref-tema">{t('ajustes.tema')}</label>
        <select id="pref-tema" disabled aria-describedby="pref-tema-nota" value="claro">
          <option value="claro">{t('ajustes.temas.claro')}</option>
        </select>
        <p id="pref-tema-nota" className="detalle">
          {t('ajustes.proximamente')}
        </p>
      </div>
      {/* Esta sí se guarda en el servidor: el API rechaza aplicar una prueba apagada. */}
      {(role === 'admin' || role === 'terapeuta' || role === 'supervisor') && <AssessmentSwitches scope="mio" />}
      <TourRestart />
    </section>
  )
}
