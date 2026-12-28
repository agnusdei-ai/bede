import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { fetchSafetyContacts, saveSafetyContacts, type SafetyContacts } from '../services/api'

const EMPTY: SafetyContacts = { first_email: '', first_called: '', second_email: '', second_called: '' }

/**
 * "Who should Bede tell?" Both parents' addresses and what the child calls
 * each, so a worrying message never goes to the parent the child names. Kept
 * on this install only (core/safety_contacts.py).
 */
export default function SafetyContactSettings({ token }: { token: string }) {
  const { t } = useTranslation()
  const [value, setValue] = useState(EMPTY)
  const [saved, setSaved] = useState<(SafetyContacts & { email_works: boolean }) | null>(null)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState<{ ok: boolean; text: string } | null>(null)

  const show = ({ email_works, ...contacts }: SafetyContacts & { email_works: boolean }) => {
    setSaved({ ...contacts, email_works })
    setValue(contacts)
  }
  useEffect(() => {
    let cancelled = false
    fetchSafetyContacts(token).then((c) => { if (!cancelled) show(c) }).catch(() => {})
    return () => { cancelled = true }
  }, [token])

  const save = async () => {
    setBusy(true); setStatus(null)
    try {
      show(await saveSafetyContacts(token, value))
      setStatus({ ok: true, text: t('safetyContacts.saved') })
    } catch (e) {
      setStatus({ ok: false, text: (e instanceof Error && e.message) || t('safetyContacts.error') })
    } finally { setBusy(false) }
  }

  const field = (key: keyof SafetyContacts, label: string, type: string, example?: string) => (
    <label className="block text-xs text-gray-700">
      {t(`safetyContacts.${label}`)}
      <input
        type={type}
        autoComplete="off"
        maxLength={200}
        value={value[key]}
        onChange={(e) => setValue({ ...value, [key]: e.target.value })}
        placeholder={example && t('safetyContacts.calledPlaceholder', { example: t(`safetyContacts.${example}`) })}
        className="input mt-1 w-full"
      />
    </label>
  )

  return (
    <section aria-labelledby="safety-contacts-title" className="bg-white rounded-2xl border border-gray-200 shadow-sm mb-6 px-5 py-4">
      <h2 id="safety-contacts-title" className="text-sm font-semibold text-gray-800">{t('safetyContacts.title')}</h2>
      <p className="text-xs text-gray-500 mt-1">{t('safetyContacts.hint')}</p>
      <div className="grid sm:grid-cols-2 gap-3 mt-3">
        {field('first_email', 'firstEmail', 'email')}
        {field('first_called', 'firstCalled', 'text', 'firstExample')}
        {field('second_email', 'secondEmail', 'email')}
        {field('second_called', 'secondCalled', 'text', 'secondExample')}
      </div>
      {saved && !saved.second_email && <p className="text-xs text-amber-700 mt-3">{t('safetyContacts.noSecond')}</p>}
      {saved && !saved.email_works && <p className="text-xs text-amber-700 mt-3">{t('safetyContacts.noEmail')}</p>}
      <button type="button" onClick={save} disabled={busy || !saved} className="btn-secondary text-sm min-h-[44px] mt-3">{t('safetyContacts.save')}</button>
      <p className={`text-xs mt-2 min-h-4 ${status && !status.ok ? 'text-red-600' : ''}`} role="status">{status?.text}</p>
    </section>
  )
}
