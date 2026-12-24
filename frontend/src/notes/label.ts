import { useTranslation } from 'react-i18next'

export type Text = string | Record<string, string> | undefined

/** Las plantillas traen textos por idioma: el de la interfaz, si no español, si no el primero. */
export const pickLabel = (v: Text, language: string) =>
  typeof v === 'string' ? v : (v?.[language.startsWith('es') ? 'es' : 'en'] ?? v?.es ?? Object.values(v ?? {})[0] ?? '')

export function useLabel() {
  const { i18n } = useTranslation()
  return (v: Text) => pickLabel(v, i18n.language)
}
