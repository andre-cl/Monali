import QRCode from 'qrcode'
import { useEffect, useState } from 'react'
import { Button, Form } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

import { ApiError, api } from '../api/client'
import type { Me } from '../app/session'
import { Field } from '../ui/forms'
import { avisarError, mensajeError } from '../ui/avisos'

/** Inscribir una app de autenticación: QR (generado aquí, sin servicios externos) y confirmar. */
export function TotpSetup({ onDone }: { onDone: (me: Me) => void }) {
  const { t } = useTranslation()
  const [qr, setQr] = useState<{ image: string; secret: string } | null>(null)
  const [code, setCode] = useState('')

  useEffect(() => {
    let cancelled = false
    void api<{ uri: string }>('/api/auth/2fa/totp', { method: 'POST' }).then(async ({ uri }) => {
      const image = await QRCode.toDataURL(uri, { margin: 1, width: 384, color: { dark: '#24202a', light: '#ffffff' } })
      if (!cancelled) setQr({ image, secret: new URL(uri).searchParams.get('secret') ?? '' })
    })
    return () => {
      cancelled = true
    }
  }, [])

  const confirm = async () => {
    try {
      onDone(await api<Me>('/api/auth/2fa/totp/confirmar', { method: 'POST', body: { codigo: code } }))
    } catch (e) {
      avisarError(e instanceof ApiError && e.status === 0 ? mensajeError(e, t) : e instanceof ApiError ? t('factor.malo') : t('app.error'))
    }
  }

  return (
    <Form className="form" onSubmit={(e) => (e.preventDefault(), void confirm())}>
      {qr && (
        <>
          <img className="qr" src={qr.image} alt={t('factor.qr')} />
          <p>
            {t('factor.clave')} <code className="llave-kit">{qr.secret.match(/.{1,4}/g)?.join(' ')}</code>
          </p>
        </>
      )}
      <Field label={t('factor.codigo')} inputMode="numeric" autoComplete="one-time-code" value={code} onChange={setCode} isRequired />
      <Button type="submit" className="boton">
        {t('factor.confirmar')}
      </Button>
    </Form>
  )
}
