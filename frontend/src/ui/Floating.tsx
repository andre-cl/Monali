import type { ReactNode } from 'react'
import { Button, Dialog, Modal, ModalOverlay, type DialogProps } from 'react-aria-components'
import { useTranslation } from 'react-i18next'

/** Ventana flotante: un plano sobre el patio, con su X en la esquina. Escape y clic fuera también cierran. */
export function Floating({ open, onClose, children, className, ...dialog }: { open: boolean; onClose: () => void; children: ReactNode; className?: string } & Omit<DialogProps, 'children' | 'className'>) {
  const { t } = useTranslation()
  return (
    <ModalOverlay className="flotante-fondo" isDismissable isOpen={open} onOpenChange={(o) => !o && onClose()}>
      <Modal className={className ? `flotante ${className}` : 'flotante'}>
        <Dialog {...dialog}>
          {/* slot="close": react-aria cierra el diálogo por su cuenta (y avisa a onOpenChange). */}
          <Button slot="close" className="flotante-cerrar" aria-label={t('app.cerrar')}>
            <span aria-hidden="true">×</span>
          </Button>
          {children}
        </Dialog>
      </Modal>
    </ModalOverlay>
  )
}
