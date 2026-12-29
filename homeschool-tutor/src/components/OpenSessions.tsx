import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { fetchOpenSessions, type OpenSession } from '../services/openSessions'

/** Who is signed in, to read only: a sign-in ends on its own device. */
export default function OpenSessions({ token }: { token: string }) {
  const { t, i18n } = useTranslation()
  const [sessions, setSessions] = useState<OpenSession[]>([])
  useEffect(() => {
    let active = true
    fetchOpenSessions(token).then((rows) => { if (active) setSessions(rows) }).catch(() => {})
    return () => { active = false }
  }, [token])

  if (sessions.length === 0) return null
  const when = (iso: string) => new Date(iso).toLocaleString(i18n.language, { dateStyle: 'short', timeStyle: 'short' })

  return (
    <section aria-labelledby="open-sessions" className="bg-white rounded-2xl border border-gray-200 shadow-sm mb-6 px-5 py-4 text-sm text-gray-700">
      <h2 id="open-sessions" className="font-semibold text-gray-800">{t('openSessions.title')}</h2>
      <ul className="my-2 space-y-1">
        {sessions.map((s, i) => (
          <li key={i}>
            {t('openSessions.line', {
              name: s.name || t(`openSessions.role.${s.role}`),
              device: t(`openSessions.device.${s.device}`),
              since: when(s.since), until: when(s.until),
              interpolation: { escapeValue: false },
            })}
            {s.this_device && ` ${t('openSessions.thisOne')}`}
          </li>
        ))}
      </ul>
      <p className="text-xs text-gray-500">{t('openSessions.help')}</p>
    </section>
  )
}
