/**
 * Contraste WCAG 2.x del color de marca (fase 12e). Espejo de
 * backend/apps/orgs/branding.py; spec/contrast-vectors.json comprueba que coinciden.
 */

/** --muro-texto-2: el texto más tenue que va sobre el muro. Si se lee sobre el color, todo se lee. */
export const TEXTO_SOBRE_MARCA = '#e4dcf3'
export const AA = 4.5

function luminancia(hex: string): number {
  const [r, g, b] = [1, 3, 5]
    .map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

export function contraste(a: string, b: string): number {
  const [claro, oscuro] = [luminancia(a), luminancia(b)].sort((x, y) => y - x)
  return (claro + 0.05) / (oscuro + 0.05)
}

export const cumpleAA = (hex: string) => contraste(hex, TEXTO_SOBRE_MARCA) >= AA
