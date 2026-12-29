import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { IlluminatedPage } from './IlluminatedPage'
import { AdultAuthError } from '../services/adultAuth'

export const fieldClass = 'w-full px-3 py-2.5 border border-navy-200 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-navy-400'
export const buttonClass = 'w-full py-3 bg-sage-600 text-white rounded-lg font-medium hover:bg-sage-700 disabled:opacity-40 disabled:cursor-not-allowed transition-colors'
export const plainButtonClass = 'w-full py-3 border border-sage-400 bg-white text-sage-800 rounded-lg font-medium hover:bg-sage-50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors'

export function Field({ id, label, secret, ...props }: React.InputHTMLAttributes<HTMLInputElement> & { id: string; label: string; secret?: boolean }) {
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-gray-700 mb-1.5">{label}</label>
      <input id={id} className={fieldClass} type={secret ? 'password' : 'text'} {...props} />
    </div>
  )
}

/** A refusal in the reader's language; the server's own words are English. */
export function adultErrorKey(err: unknown, refused = 'adult.refused'): string {
  if (err instanceof Error && err.name === 'NotAllowedError') return 'adult.canceled'
  if (err instanceof AdultAuthError) {
    if (err.status === 423) return 'login.pausedAdult'
    if (err.status === 429) return 'adult.locked'
    if (err.status === 401) return refused
    if (err.status === 422) return 'adult.weakPin'
  }
  return 'adult.failed'
}

/** The quiet page the setup and recovery screens share, with a language choice. */
export default function AdultFrame({ title, children }: { title: string; children: ReactNode }) {
  const { i18n } = useTranslation()
  return (
    <main className="min-h-screen bg-gradient-to-br from-parchment-100 via-parchment-50 to-sage-100 flex items-center justify-center px-4 py-12">
      <IlluminatedPage>
        <div className="flex justify-end gap-3 text-xs">
          {(['en', 'es'] as const).map(code => (
            <button key={code} type="button" onClick={() => void i18n.changeLanguage(code)}
              aria-pressed={i18n.language.startsWith(code)}
              className={i18n.language.startsWith(code) ? 'font-semibold text-navy-800' : 'text-navy-500 underline'}>
              {code === 'en' ? 'English' : 'Español'}
            </button>
          ))}
        </div>
        <h1 className="font-display text-2xl font-bold text-sage-800 text-center my-4">{title}</h1>
        <div className="space-y-4">{children}</div>
      </IlluminatedPage>
    </main>
  )
}
