import React, { createContext, useContext, useEffect, useState } from 'react'
import { applyDocumentDirection } from '../utils/currency'
import { LOCALE_TO_BCP47, TRANSLATIONS, type Locale } from './translations'

interface I18nContextValue {
  locale: Locale
  bcp47: string
  dir: 'ltr' | 'rtl'
  setLocale: (locale: Locale) => void
  t: (key: string, fallback?: string) => string
}

const I18nContext = createContext<I18nContextValue | null>(null)

const STORAGE_KEY = 'finguard.locale'

function readInitialLocale(): Locale {
  if (typeof window === 'undefined') return 'en'
  const saved = window.localStorage.getItem(STORAGE_KEY)
  if (saved === 'en' || saved === 'fr' || saved === 'ar') return saved
  return 'en'
}

export function I18nProvider({ children }: { children: React.ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>(readInitialLocale)
  const bcp47 = LOCALE_TO_BCP47[locale]
  const dir = applyDocumentDirection(bcp47)

  useEffect(() => {
    applyDocumentDirection(LOCALE_TO_BCP47[locale])
    if (typeof window !== 'undefined') {
      window.localStorage.setItem(STORAGE_KEY, locale)
    }
  }, [locale])

  const setLocale = (next: Locale) => {
    setLocaleState(next)
  }

  const t = (key: string, fallback?: string) =>
    TRANSLATIONS[locale]?.[key] ?? TRANSLATIONS.en[key] ?? fallback ?? key

  return (
    <I18nContext.Provider value={{ locale, bcp47, dir, setLocale, t }}>
      {children}
    </I18nContext.Provider>
  )
}

// eslint-disable-next-line react-refresh/only-export-components
export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext)
  if (!ctx) {
    return {
      locale: 'en',
      bcp47: 'en-US',
      dir: 'ltr',
      setLocale: () => {},
      t: (key: string, fallback?: string) => TRANSLATIONS.en[key] ?? fallback ?? key,
    }
  }
  return ctx
}