/**
 * The grown-ups' per-sign-in summaries on Progress (docs/DECISIONS.md entry
 * 56, phase 1). While the trace is not collecting it shows only sign-ins that
 * were traced earlier, with a note, and renders nothing when there are none.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { fetchSessionTraces, type EssayDecision, type SessionTrace } from '../services/api'
import SessionTraceCard from './SessionTraceCard'

export default function SessionSummaries({ token, studentName }: { token: string; studentName: string }) {
  const { t } = useTranslation()
  const [sessions, setSessions] = useState<SessionTrace[] | null>(null)
  const [collecting, setCollecting] = useState(false)
  const [decisions, setDecisions] = useState<EssayDecision[]>([])
  useEffect(() => {
    let live = true
    setSessions(null)
    fetchSessionTraces(token, studentName)
      .then((r) => {
        if (!live) return
        setCollecting(r.collecting)
        setDecisions(r.essay_decisions ?? [])
        setSessions(r.collecting || r.sessions.length > 0 ? r.sessions : null)
      })
      .catch(() => { if (live) setSessions(null) })
    return () => { live = false }
  }, [token, studentName])
  if (sessions === null) return null
  return (
    <section className="rounded-2xl border border-navy-100 bg-white p-5" aria-labelledby="session-summaries-title">
      <h2 id="session-summaries-title" className="text-lg font-display font-bold text-navy-800">{t('masteryTrace.title')}</h2>
      <p className="mt-1 text-sm text-gray-600">{t('masteryTrace.subtitle')}</p>
      {!collecting && <p className="mt-1 text-sm text-amber-800" data-testid="trace-not-collecting">{t('masteryTrace.notCollecting')}</p>}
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
      {decisions.length > 0 && (
        <div className="mt-4" data-testid="essay-decisions">
          <h3 className="text-sm font-semibold text-navy-800">{t('masteryTrace.essayDecisionsTitle')}</h3>
          <p className="mt-1 text-xs text-gray-600">{t('masteryTrace.essayDecisionsNote')}</p>
          <ul className="mt-2 space-y-1 text-sm text-gray-800">
            {decisions.map((d, i) => (
              <li key={i}>
                {d.on && <span className="text-xs text-gray-500">{d.on} · </span>}
                {d.decision === 'edited' ? t('masteryTrace.essayDecisionEdited') : t('masteryTrace.essayDecisionAccepted')}
                {Object.keys(d.ratings).length > 0 && (
                  <span className="block text-xs text-gray-600">
                    {Object.entries(d.ratings).map(([k, v]) => `${k}: ${t(`masteryTrace.rating.${v}`, { defaultValue: v })}`).join(' · ')}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
