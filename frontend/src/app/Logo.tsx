/**
 * La mariposa de Monali: cuatro alas como planos de color, al modo de los muros (morado arriba,
 * ocre abajo). El cuerpo toma `currentColor`: claro sobre el muro, tinta sobre el patio.
 * `decorative` cuando el nombre ya está escrito al lado.
 */
interface LogoProps {
  size?: number
  decorative?: boolean
  label?: string
}

export function Logo({ size = 32, decorative = false, label = 'Monali' }: LogoProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      role={decorative ? undefined : 'img'}
      aria-hidden={decorative || undefined}
      aria-label={decorative ? undefined : label}
      focusable="false"
    >
      <g>
        <path d="M15 15.5C12 6 6 2.5 2.8 4.6 0.6 6.1 2 12 6 14.2c2.6 1.4 5.8 1.6 9 1.3Z" fill="var(--logo-ala, #8a63cf)" />
        <path d="M15 17.2c-3.4.2-7.4 1.6-8.4 5.1-.9 3.2 1.6 6.2 4.4 5 2.6-1.1 3.7-5.6 4-10.1Z" fill="var(--ocre, #c8962e)" />
      </g>
      <g transform="matrix(-1 0 0 1 32 0)">
        <path d="M15 15.5C12 6 6 2.5 2.8 4.6 0.6 6.1 2 12 6 14.2c2.6 1.4 5.8 1.6 9 1.3Z" fill="var(--logo-ala, #8a63cf)" />
        <path d="M15 17.2c-3.4.2-7.4 1.6-8.4 5.1-.9 3.2 1.6 6.2 4.4 5 2.6-1.1 3.7-5.6 4-10.1Z" fill="var(--ocre, #c8962e)" />
      </g>
      <rect x="14.9" y="9" width="2.2" height="16" rx="1.1" fill="currentColor" />
      <path d="M15.6 9.4C14.8 6.4 13.2 4.6 11.4 3.8M16.4 9.4c.8-3 2.4-4.8 4.2-5.6" fill="none" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" />
    </svg>
  )
}
