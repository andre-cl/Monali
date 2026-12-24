import { Time, parseDate, parseDateTime, parseTime, type CalendarDate, type CalendarDateTime } from '@internationalized/date'
import { useEffect, useRef, useState, type InputHTMLAttributes, type ReactNode } from 'react'
import {
  Button,
  Calendar,
  CalendarCell,
  CalendarGrid,
  DateInput as AriaDateInput,
  DatePicker,
  DateSegment,
  Dialog,
  FieldError,
  Group,
  Heading,
  I18nProvider,
  Input,
  Label,
  ListBox,
  ListBoxItem,
  Popover,
  Select,
  SelectValue,
  Text,
  TextField,
  TimeField,
  useLocale,
  type TextFieldProps,
} from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { ApiError } from '../api/client'
import { dateInputLocale, formatDate, formatDateTime } from './format'
import { getPrefs } from './prefs'
import './ui.css'

interface FieldProps extends Omit<TextFieldProps, 'children'> {
  label: string
  description?: string
  error?: string
}

/** Campo de texto accesible (React Aria): etiqueta, ayuda y error ligados al input. */
export function Field({ label, description, error, ...props }: FieldProps) {
  return (
    <TextField className="campo" isInvalid={Boolean(error)} {...props}>
      <Label>{label}</Label>
      <Input />
      {description && <Text slot="description">{description}</Text>}
      <FieldError className="error-campo">{error}</FieldError>
    </TextField>
  )
}

/** Mensaje de estado o de error que los lectores de pantalla anuncian al aparecer. */
export function Notice({ kind = 'info', children }: { kind?: 'info' | 'error'; children: ReactNode }) {
  if (!children) return null
  return (
    <p className={kind === 'error' ? 'aviso-error' : 'aviso'} role={kind === 'error' ? 'alert' : 'status'}>
      {children}
    </p>
  )
}

/** No se pudo leer: un 404 dice que no existe; cualquier otro error (red, 500) ofrece reintentar. */
export function LoadError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const { t } = useTranslation()
  if (error instanceof ApiError && error.status === 404) return <Notice kind="error">{t('paginas.noEncontrada.texto')}</Notice>
  return (
    <div className="aviso-reintentar">
      <Notice kind="error">{t('app.error')}</Notice>
      <button type="button" className="boton-secundario" onClick={onRetry}>
        {t('app.reintentar')}
      </button>
    </div>
  )
}

/** Lista o sección sin nada que mostrar. */
export function Empty({ children }: { children: ReactNode }) {
  return <p className="vacio">{children}</p>
}

/** Mientras llega la página: renglones grises con la forma del contenido. */
/** Campo de archivo: el input nativo (con su etiqueta, para teclado y lector) va transparente sobre un botón
 * traducido; el nativo diría «Choose File» en el idioma del navegador. */
export function FileInput({ onChange, ...props }: Omit<InputHTMLAttributes<HTMLInputElement>, 'type'>) {
  const { t } = useTranslation()
  const [names, setNames] = useState('')
  return (
    <span className="archivo">
      <span className="boton-secundario">
        {t('archivo.elegir')}
        <input
          {...props}
          type="file"
          onChange={(e) => {
            setNames(Array.from(e.target.files ?? [], (f) => f.name).join(', '))
            onChange?.(e)
          }}
        />
      </span>
      <span className="detalle">{names || t('archivo.ninguno')}</span>
    </span>
  )
}

export function Skeleton({ rows = 5 }: { rows?: number }) {
  const { t } = useTranslation()
  return (
    <div className="esqueleto" role="status" aria-label={t('app.cargando')}>
      {Array.from({ length: rows }, (_, i) => (
        <span key={i} />
      ))}
    </div>
  )
}

interface DateInputProps {
  label: string
  /** AAAA-MM-DD, o AAAA-MM-DDTHH:MM con granularity="minute"; '' = vacío. Igual que el input nativo. */
  value: string
  onChange: (value: string) => void
  granularity?: 'day' | 'minute'
  id?: string
  error?: string
  isRequired?: boolean
}

/**
 * Fecha en el orden elegido en Preferencias (o el del idioma de la app), no en el del navegador
 * como el input nativo. Vacío y sin foco dice «día/mes/año»; al entrar, «dd/mm/aaaa».
 * Si las fechas se muestran con el mes en texto, la fecha legible va debajo del campo.
 */
export function DateInput({ label, value, onChange, granularity = 'day', id, error, isRequired }: DateInputProps) {
  const { t } = useTranslation()
  const [focused, setFocused] = useState(false)
  const parsed = parseValue(value, granularity)
  const words: Record<string, string> = { day: t('fecha.dia'), month: t('fecha.mes'), year: t('fecha.anio') }
  const { semana, vista, hora } = getPrefs()
  return (
    <DatePicker<CalendarDate | CalendarDateTime>
      className="campo campo-fecha"
      value={parsed}
      onChange={(v) => onChange(v ? v.toString().slice(0, granularity === 'minute' ? 16 : 10) : '')}
      granularity={granularity}
      hideTimeZone
      shouldForceLeadingZeros // dd/mm/aaaa: «03», no «3»
      isRequired={isRequired}
      isInvalid={Boolean(error)}
      onFocusChange={setFocused}
      hourCycle={hora === 'auto' ? undefined : hora === '12' ? 12 : 24}
    >
      <Label className="fecha-etiqueta">{label}</Label>
      <Group id={id} className="fecha-grupo">
        {/* Solo los segmentos toman el locale del orden elegido: el calendario sigue en el idioma de la app. */}
        <I18nProvider locale={dateInputLocale()}>
          <AriaDateInput className="fecha-segmentos">
            {(segment) => (
              <DateSegment segment={segment}>
                {segment.isPlaceholder && !focused && !parsed ? (words[segment.type] ?? segment.text) : segment.text}
              </DateSegment>
            )}
          </AriaDateInput>
        </I18nProvider>
        <Button className="fecha-boton" aria-label={t('fecha.calendario')}>
          <span aria-hidden="true">▾</span>
        </Button>
      </Group>
      {parsed && vista !== 'numeros' && (
        <p className="detalle">{granularity === 'minute' ? formatDateTime(value) : formatDate(value)}</p>
      )}
      <FieldError className="error-campo">{error}</FieldError>
      <Popover className="fecha-calendario" placement="bottom end">
        <Dialog aria-label={label}>
          <Calendar firstDayOfWeek={semana === 'domingo' ? 'sun' : 'mon'}>
            <header>
              <Button slot="previous" aria-label={t('fecha.anterior')}>
                ‹
              </Button>
              <Heading />
              <Button slot="next" aria-label={t('fecha.siguiente')}>
                ›
              </Button>
            </header>
            <CalendarGrid>{(date) => <CalendarCell date={date} />}</CalendarGrid>
          </Calendar>
        </Dialog>
      </Popover>
    </DatePicker>
  )
}

interface TimeInputProps {
  label: string
  /** HH:MM en 24 h; '' = vacío. Igual que el input nativo. */
  value: string
  onChange: (value: string) => void
  id?: string
  error?: string
  isRequired?: boolean
  isReadOnly?: boolean
  /** La etiqueta solo para lectores de pantalla (renglones de una tabla). */
  hideLabel?: boolean
}

/** Hora en segmentos hh:mm, misma caja que DateInput: se teclea o se sube/baja con flechas, sin lista. */
export function TimeInput({ label, value, onChange, id, error, isRequired, isReadOnly, hideLabel }: TimeInputProps) {
  const hora = getPrefs().hora
  return (
    <TimeField<Time>
      className="campo campo-fecha"
      value={parseClock(value)}
      onChange={(v) => onChange(v ? v.toString().slice(0, 5) : '')}
      hourCycle={hora === 'auto' ? undefined : Number(hora) as 12 | 24}
      shouldForceLeadingZeros
      isRequired={isRequired}
      isReadOnly={isReadOnly}
      isInvalid={Boolean(error)}
    >
      <Label className={hideLabel ? 'sr-only' : 'fecha-etiqueta'}>{label}</Label>
      {/* El id va en un div (AriaDateInput no lo acepta): NewAppointment lo busca para enfocar el faltante. */}
      <div id={id} className="fecha-grupo hora-grupo">
        <AriaDateInput className="fecha-segmentos">
          {(segment) =>
            isReadOnly || !(segment.type in RUEDA) ? (
              <DateSegment segment={segment} />
            ) : (
              <SegmentoRueda segment={segment} value={value} onChange={onChange} />
            )
          }
        </AriaDateInput>
      </div>
      <FieldError className="error-campo">{error}</FieldError>
    </TimeField>
  )
}

/** Cuánto avanza cada segmento con flecha o rueda; los minutos de 15 en 15, como la alarma de Android. */
const RUEDA = { hour: 1, minute: 15, dayPeriod: 12 } as const
type Rueda = keyof typeof RUEDA
const dos = (n: number) => String(n).padStart(2, '0')

function girar(t: Time, type: Rueda, dir: 1 | -1): Time {
  // cycle no acarrea: 10:00 − 15 min = 10:45, como una rueda de minutos independiente.
  return type === 'minute' ? t.cycle('minute', RUEDA.minute * dir, { round: true }) : t.cycle('hour', RUEDA[type] * dir)
}

interface SegmentoRuedaProps {
  segment: Parameters<typeof DateSegment>[0]['segment']
  value: string
  onChange: (value: string) => void
}

/** Un segmento de TimeInput con el valor anterior arriba y el siguiente abajo; se gira con flechas o con la rueda del mouse. */
function SegmentoRueda({ segment, value, onChange }: SegmentoRuedaProps) {
  const { t } = useTranslation()
  const { locale } = useLocale()
  const ref = useRef<HTMLSpanElement>(null)
  const type = segment.type as Rueda
  const actual = parseClock(value)
  const doce = type === 'hour' && segment.maxValue !== undefined && segment.maxValue < 13
  const mover = (dir: 1 | -1) => {
    const ahora = new Date()
    const base = actual ?? new Time(ahora.getHours(), Math.floor(ahora.getMinutes() / 15) * 15)
    onChange(girar(base, type, dir).toString().slice(0, 5))
  }
  const texto = (v: Time) =>
    type === 'minute'
      ? dos(v.minute)
      : type === 'hour'
        ? dos(doce ? v.hour % 12 || 12 : v.hour)
        : new Intl.DateTimeFormat(locale, { hour: 'numeric', hour12: true }).formatToParts(new Date(2000, 0, 1, v.hour)).find((p) => p.type === 'dayPeriod')?.value
  const etiqueta = (dir: 1 | -1) =>
    type === 'dayPeriod' ? t('fecha.cambiarPeriodo') : t(`fecha.${type === 'hour' ? 'hora' : 'minutos'}${dir === 1 ? 'Siguiente' : 'Anterior'}`)

  // Sin deps a propósito: el listener toma el onChange más reciente (los llamadores pasan lambdas sobre su estado).
  useEffect(() => {
    const el = ref.current
    if (!el) return
    // onWheel de React es pasivo: no podría frenar el scroll de la página.
    const rueda = (e: WheelEvent) => {
      // Solo con el campo activo: si no, la rueda desplaza la página y no cambia la hora sin querer.
      if (!el.closest('.hora-grupo')?.contains(document.activeElement)) return
      e.preventDefault()
      mover(e.deltaY < 0 ? -1 : 1) // hacia arriba trae el valor de arriba, como una lista
    }
    el.addEventListener('wheel', rueda, { passive: false })
    return () => el.removeEventListener('wheel', rueda)
  })

  return (
    // Flechas sin foco ni rol: el TimeField salta al siguiente enfocable al teclear, y el teclado ya tiene ↑/↓.
    <span ref={ref} className="rueda">
      <span className="rueda-arriba" aria-hidden="true">
        <span className="rueda-flecha" data-rueda={etiqueta(-1)} onClick={() => mover(-1)}>
          ▲
        </span>
        {actual && <span className="rueda-vecino">{texto(girar(actual, type, -1))}</span>}
      </span>
      <DateSegment segment={segment} />
      <span className="rueda-abajo" aria-hidden="true">
        {actual && <span className="rueda-vecino">{texto(girar(actual, type, 1))}</span>}
        <span className="rueda-flecha" data-rueda={etiqueta(1)} onClick={() => mover(1)}>
          ▼
        </span>
      </span>
    </span>
  )
}

function parseClock(value: string): Time | null {
  try {
    return value ? parseTime(value) : null
  } catch {
    return null
  }
}

function parseValue(value: string, granularity: 'day' | 'minute'): CalendarDate | CalendarDateTime | null {
  try {
    return value ? (granularity === 'minute' ? parseDateTime(value) : parseDate(value)) : null
  } catch {
    return null // un valor a medio escribir o mal formado se ve vacío, no rompe el formulario
  }
}

interface MenuSelectProps {
  label: string
  value: string
  options: readonly { id: string; label: string }[]
  onChange: (value: string) => void
  isRequired?: boolean
  placeholder?: string
}

/** Select con el menú en el plano morado de la app (el nativo lo pinta el sistema operativo). */
export function MenuSelect({ label, value, options, onChange, isRequired, placeholder }: MenuSelectProps) {
  return (
    <Select className="campo menu-select" selectedKey={value || null} onSelectionChange={(key) => onChange(String(key))} isRequired={isRequired} placeholder={placeholder}>
      <Label>{label}</Label>
      <Button className="menu-select-boton">
        <SelectValue />
        <span aria-hidden="true">▾</span>
      </Button>
      <Popover className="combo-lista" placement="bottom start">
        <ListBox items={options}>{(o) => <ListBoxItem id={o.id}>{o.label}</ListBoxItem>}</ListBox>
      </Popover>
    </Select>
  )
}
