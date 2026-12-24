import { useState } from 'react'
import { Button } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { ApiError, api } from '../api/client'
import { useUnlocked } from '../app/session'
import { asignar, subirPdf } from '../export/pdfMasivos'
import { fullName, type Patient } from '../patients/types'
import { FileInput } from '../ui/forms'
import i18n from '../i18n'
import { avisar, avisarError, mensajeError } from '../ui/avisos'

const URL_CSV = '/api/importaciones/pacientes-csv'

interface Previa {
  columnas: string[]
  campos: string[]
  mapeo: Record<string, string>
  filas: Record<string, string | null>[]
  errores: { fila: number; mensaje: string }[]
  duplicados: number[]
  total: number
}

/** UTF-8 si se puede; si no, lo que guarda Excel en español (windows-1252). */
function textoDe(bytes: ArrayBuffer): string {
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes)
  } catch {
    return new TextDecoder('windows-1252').decode(bytes)
  }
}

const errorDe = (e: unknown, otro: string) => (e instanceof ApiError && (e.detail || e.status === 0) ? mensajeError(e, i18n.t) : otro)

/** Pacientes desde un CSV (fase 12d): el servidor valida; aquí solo se mapea y se confirma. */
export function ImportarCsv() {
  const { t } = useTranslation()
  const [texto, setTexto] = useState('')
  const [previa, setPrevia] = useState<Previa | null>(null)
  const [busy, setBusy] = useState(false)
  const etiqueta = (campo: string) => t(`pacientes.campos.${campo.replace('pais.', '')}`)

  const pedir = async (cuerpo: { texto: string; mapeo: Record<string, string> | null; confirmar: boolean }) => {
    setBusy(true)
    try {
      if (!cuerpo.confirmar) return setPrevia(await api<Previa>(URL_CSV, { method: 'POST', body: cuerpo }))
      const r = await api<{ creados: number; omitidos: number }>(URL_CSV, { method: 'POST', body: cuerpo })
      avisar(t('importar.csv.listo', { creados: r.creados, omitidos: r.omitidos }))
      setPrevia(null)
    } catch (e) {
      avisarError(errorDe(e, t('importar.csv.error')))
    } finally {
      setBusy(false)
    }
  }

  const elegir = async (archivo: File | undefined) => {
    setPrevia(null)
    if (!archivo) return
    const leido = textoDe(await archivo.arrayBuffer())
    setTexto(leido)
    await pedir({ texto: leido, mapeo: null, confirmar: false })
  }

  return (
    <section aria-labelledby="titulo-csv">
      <h2 id="titulo-csv">{t('importar.csv.titulo')}</h2>
      <p>{t('importar.csv.intro')}</p>
      <div className="campo">
        <label htmlFor="archivo-csv">{t('importar.csv.archivo')}</label>
        <FileInput id="archivo-csv" accept=".csv,text/csv" onChange={(e) => void elegir(e.target.files?.[0])} />
      </div>
      {previa && (
        <>
          <table className="tabla">
            <caption>{t('importar.csv.mapeo')}</caption>
            <thead>
              <tr>
                <th scope="col">{t('importar.csv.columna')}</th>
                <th scope="col">{t('importar.csv.campo')}</th>
              </tr>
            </thead>
            <tbody>
              {previa.columnas.map((col, i) => (
                <tr key={col}>
                  <th scope="row">
                    <label htmlFor={`csv-col-${i}`}>{col}</label>
                  </th>
                  <td>
                    <select
                      id={`csv-col-${i}`}
                      value={previa.mapeo[col] ?? ''}
                      disabled={busy}
                      onChange={(e) => void pedir({ texto, mapeo: { ...previa.mapeo, [col]: e.target.value }, confirmar: false })}
                    >
                      <option value="">{t('importar.csv.ignorar')}</option>
                      {previa.campos.map((c) => (
                        <option key={c} value={c}>
                          {etiqueta(c)}
                        </option>
                      ))}
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p>{t('importar.csv.resumen', { total: previa.total, duplicados: previa.duplicados.length })}</p>
          {previa.errores.length > 0 && (
            <div className="aviso-error" role="alert">
              <ul aria-label={t('importar.csv.filasConError')}>
                {previa.errores.map((e) => (
                  <li key={e.fila}>{t('importar.csv.fila', { fila: e.fila, mensaje: e.mensaje })}</li>
                ))}
              </ul>
            </div>
          )}
          <table className="tabla">
            <caption>{t('importar.csv.vista')}</caption>
            <thead>
              <tr>
                {['nombres', 'apellidos', 'fecha_nacimiento'].map((c) => (
                  <th key={c} scope="col">
                    {etiqueta(c)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {previa.filas.map((f, i) => (
                <tr key={i}>
                  <td>{f.nombres}</td>
                  <td>{f.apellidos}</td>
                  <td>{f.fecha_nacimiento}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <Button
            className="boton"
            isDisabled={busy || previa.errores.length > 0}
            onPress={() => void pedir({ texto, mapeo: previa.mapeo, confirmar: true })}
          >
            {t('importar.csv.accion')}
          </Button>
        </>
      )}
    </section>
  )
}

interface Fila {
  archivo: File
  paciente: number | null
}

/** PDF masivos (fase 12d): cada uno al expediente de su paciente, cifrado aquí antes de subir. */
export function ImportarPdf() {
  const { t } = useTranslation()
  const unlocked = useUnlocked()
  const [pacientes, setPacientes] = useState<Patient[]>([])
  const [filas, setFilas] = useState<Fila[]>([])
  const [avance, setAvance] = useState('')
  const [fallos, setFallos] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const asignados = filas.filter((f) => f.paciente !== null)

  const elegir = async (archivos: FileList | null) => {
    setFallos([])
    const lista = pacientes.length ? pacientes : await api<Patient[]>('/api/pacientes')
    setPacientes(lista)
    setFilas([...(archivos ?? [])].map((archivo) => ({ archivo, paciente: asignar(archivo.name, lista) })))
  }

  const subir = async () => {
    setBusy(true)
    const fallidos: string[] = []
    for (const [i, f] of asignados.entries()) {
      setAvance(t('importar.pdf.progreso', { n: i + 1, total: asignados.length }))
      try {
        await subirPdf(f.paciente!, f.archivo)
      } catch (e) {
        fallidos.push(`${f.archivo.name}: ${errorDe(e, t('importar.pdf.fallo'))}`)
      }
    }
    setFallos(fallidos)
    avisar(t('importar.pdf.listo', { n: asignados.length - fallidos.length }))
    setFilas([])
    setAvance('')
    setBusy(false)
  }

  return (
    <section aria-labelledby="titulo-pdf">
      <h2 id="titulo-pdf">{t('importar.pdf.titulo')}</h2>
      <p>{t('importar.pdf.intro')}</p>
      <div className="campo">
        <label htmlFor="archivos-pdf">{t('importar.pdf.archivos')}</label>
        <FileInput id="archivos-pdf" multiple accept="application/pdf" onChange={(e) => void elegir(e.target.files)} />
      </div>
      {filas.length > 0 && (
        <>
          <table className="tabla">
            <caption>{t('importar.pdf.asignacion')}</caption>
            <thead>
              <tr>
                <th scope="col">{t('importar.pdf.archivo')}</th>
                <th scope="col">{t('importar.pdf.paciente')}</th>
              </tr>
            </thead>
            <tbody>
              {filas.map((f, i) => (
                <tr key={i}>
                  <th scope="row">
                    <label htmlFor={`pdf-${i}`}>{f.archivo.name}</label>
                  </th>
                  <td>
                    <select
                      id={`pdf-${i}`}
                      value={f.paciente ?? ''}
                      onChange={(e) =>
                        setFilas(filas.map((g, j) => (j === i ? { ...g, paciente: e.target.value ? Number(e.target.value) : null } : g)))
                      }
                    >
                      <option value="">{t('importar.pdf.sinAsignar')}</option>
                      {pacientes.map((p) => (
                        <option key={p.id} value={p.id}>
                          {fullName(p)}
                        </option>
                      ))}
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <Button className="boton" isDisabled={busy || !unlocked || !asignados.length} onPress={() => void subir()}>
            {t('importar.pdf.accion', { n: asignados.length })}
          </Button>
        </>
      )}
      <div role="status" aria-live="polite">
        {avance && <p>{avance}</p>}
      </div>
      {fallos.length > 0 && (
        <div className="aviso-error" role="alert">
          <ul aria-label={t('importar.pdf.fallidos')}>
            {fallos.map((f) => (
              <li key={f}>{f}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
