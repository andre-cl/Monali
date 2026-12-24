import { useState } from 'react'
import { Button, Checkbox } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

/** La llave de recuperación se muestra UNA vez. Hay que descargarla o imprimirla antes de
 * confirmar: copiarla deja la llave solo en el portapapeles, en la misma computadora. */
export function RecoveryKit({ email, recoveryText, onDone }: { email: string; recoveryText: string; onDone: () => void }) {
  const { t } = useTranslation()
  const [saved, setSaved] = useState(false)
  const [copied, setCopied] = useState(false)
  const [kept, setKept] = useState(false)
  const groups = recoveryText.match(/.{1,4}/g)?.join(' ') ?? recoveryText

  const download = () => {
    const blob = new Blob([t('kit.archivo', { email, llave: groups })], { type: 'text/plain;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = Object.assign(document.createElement('a'), { href: url, download: 'monali-llave-de-recuperacion.txt' })
    a.click()
    URL.revokeObjectURL(url)
    setKept(true)
  }

  return (
    <>
      <h1>{t('kit.titulo')}</h1>
      <p>{t('kit.texto')}</p>
      <p className="llave-kit" aria-label={t('kit.titulo')}>
        {groups}
      </p>
      <div className="acciones no-imprimir">
        <Button
          className="boton-secundario"
          onPress={() => void navigator.clipboard?.writeText(groups).then(() => setCopied(true))}
        >
          {copied ? t('kit.copiada') : t('kit.copiar')}
        </Button>
        <Button className="boton-secundario" onPress={download}>
          {t('kit.descargar')}
        </Button>
        <Button className="boton-secundario" onPress={() => (window.print(), setKept(true))}>
          {t('kit.imprimir')}
        </Button>
      </div>
      <p className="no-imprimir" id="kit-falta">{kept ? '' : t('kit.falta')}</p>
      <Checkbox
        className="casilla no-imprimir"
        isSelected={saved}
        onChange={setSaved}
        isDisabled={!kept}
        aria-describedby="kit-falta"
      >
        <span className="caja" aria-hidden="true">
          <svg viewBox="0 0 18 18">
            <polyline points="3 9.5 7.5 14 15 4.5" />
          </svg>
        </span>
        {t('kit.confirmo')}
      </Checkbox>
      <Button className="boton no-imprimir" isDisabled={!kept || !saved} onPress={onDone}>
        {t('kit.continuar')}
      </Button>
    </>
  )
}
