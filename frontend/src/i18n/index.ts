import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'

import en from './locales/en.json'
import es from './locales/es-MX.json'

export const LANGUAGES = ['es-MX', 'en'] as const
const STORAGE_KEY = 'monali.idioma'

function saved(): string {
  try {
    const value = localStorage.getItem(STORAGE_KEY)
    return value && (LANGUAGES as readonly string[]).includes(value) ? value : 'es-MX'
  } catch {
    return 'es-MX' // navegación privada o almacenamiento bloqueado
  }
}

export function setLanguage(lng: (typeof LANGUAGES)[number]): void {
  void i18n.changeLanguage(lng)
  document.documentElement.lang = lng
  try {
    localStorage.setItem(STORAGE_KEY, lng)
  } catch {
    // sin almacenamiento: el idioma dura esta visita
  }
}

void i18n.use(initReactI18next).init({
  resources: { 'es-MX': { translation: es }, en: { translation: en } },
  lng: saved(),
  fallbackLng: 'es-MX',
  interpolation: { escapeValue: false }, // React ya escapa
})

export default i18n
