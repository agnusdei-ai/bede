import { useTranslation } from 'react-i18next'

import { FAITH_TRADITIONS } from './api'

/**
 * The church-tradition dropdown (owner direction 2026-11-29): broad
 * families, plus "Prefer not to say", which leaves the field unset. A value
 * saved before the dropdown existed (e.g. "Baptist") is kept and shown as
 * its own choice, so opening a saved plan never silently changes it.
 * Mirrors homeschool-tutor/src/components/FaithTraditionSelect.tsx, identical apart from imports.
 */
export default function FaithTraditionSelect({ id, value, onChange, className, describedBy }: {
  id: string
  value: string
  onChange: (value: string) => void
  className?: string
  describedBy?: string
}) {
  const { t } = useTranslation()
  const saved = value.trim()
  const known = (FAITH_TRADITIONS as readonly string[]).includes(saved)
  return (
    <select id={id} value={saved} onChange={(e) => onChange(e.target.value)} className={className} aria-describedby={describedBy}>
      <option value="">{t('faithTraditionOptions.none')}</option>
      {FAITH_TRADITIONS.map((v) => (
        <option key={v} value={v}>{t(`faithTraditionOptions.${v}`)}</option>
      ))}
      {saved && !known && <option value={saved}>{saved}</option>}
    </select>
  )
}
