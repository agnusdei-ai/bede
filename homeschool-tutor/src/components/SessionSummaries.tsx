/**
 * The grown-ups' per-session summaries on Progress (docs/DECISIONS.md entry
 * 56, phase 1). Renders nothing while the mastery trace is off.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { fetchSessionTraces, type SessionTrace } from '../services/api'
import SessionTraceCard from './SessionTraceCard'

export default function SessionSummaries({ token, studentName }: { token: string; studentName: string }) {
  const { t } = useTranslation()
  const [sessions, setSessions] = useState<SessionTrace[] | null>(null)
  useEffect(() => {
    let live = true
    setSessions(null)
    fetchSessionTraces(token, studentName)
      .then((r) => { if (live) setSessions(r.enabled ? r.sessions : null) })
      .catch(() => { if (live) setSessions(null) })
    return () => { live = false }
  }, [token, studentName])
  if (sessions === null) return null
  return (
    <section className="rounded-2xl border border-navy-100 bg-white p-5" aria-labelledby="session-summaries-title">
      <h2 id="session-summaries-title" className="text-lg font-display font-bold text-navy-800">{t('masteryTrace.title')}</h2>
      <p className="mt-1 text-sm text-gray-600">{t('masteryTrace.subtitle')}</p>
      {sessions.length === 0
        ? <p className="mt-3 text-sm text-gray-600">{t('masteryTrace.noSessions')}</p>
        : (
          <ul className="mt-3 space-y-3">
            {sessions.map((s) => (
              <li key={s.session}>
                {s.on && <p className="mb-1 text-xs text-gray-500">{s.on}</p>}
                <SessionTraceCard trace={s} />
              </li>
            ))}
          </ul>
        )}
    </section>
  )
}
