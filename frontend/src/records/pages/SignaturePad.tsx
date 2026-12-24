import { useRef } from 'react'
import { Button } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

/** Trazo de firma con dedo, pluma o ratón (fase 9b). Es opcional: el nombre escrito basta, así que
 * quien no puede trazar no queda fuera. Avisa el PNG (data URL) al soltar, o null al borrar. */
export function SignaturePad({ onChange }: { onChange: (png: string | null) => void }) {
  const { t } = useTranslation()
  const canvas = useRef<HTMLCanvasElement>(null)
  const drawing = useRef(false)

  const at = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const c = e.currentTarget
    const box = c.getBoundingClientRect()
    return [((e.clientX - box.left) * c.width) / box.width, ((e.clientY - box.top) * c.height) / box.height] as const
  }
  const down = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const ctx = e.currentTarget.getContext('2d')
    if (!ctx) return
    e.currentTarget.setPointerCapture(e.pointerId)
    drawing.current = true
    ctx.lineWidth = 3
    ctx.lineCap = 'round'
    ctx.strokeStyle = '#111'
    ctx.beginPath()
    ctx.moveTo(...at(e))
  }
  const move = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const ctx = e.currentTarget.getContext('2d')
    if (!drawing.current || !ctx) return
    ctx.lineTo(...at(e))
    ctx.stroke()
  }
  const up = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!drawing.current) return
    drawing.current = false
    onChange(e.currentTarget.toDataURL('image/png'))
  }
  const clear = () => {
    const c = canvas.current
    c?.getContext('2d')?.clearRect(0, 0, c.width, c.height)
    onChange(null)
  }

  return (
    <div className="campo">
      <span id="trazo-etiqueta">{t('expediente.consentimientos.trazo')}</span>
      <canvas
        ref={canvas}
        className="trazo"
        width={600}
        height={200}
        role="img"
        aria-labelledby="trazo-etiqueta"
        onPointerDown={down}
        onPointerMove={move}
        onPointerUp={up}
        onPointerCancel={up}
      />
      <Button className="boton-secundario" onPress={clear}>
        {t('expediente.consentimientos.borrarTrazo')}
      </Button>
    </div>
  )
}
