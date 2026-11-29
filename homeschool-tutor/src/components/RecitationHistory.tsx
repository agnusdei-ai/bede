import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { fetchRecitationHistory, type RecitationAttempt } from '../services/recitationApi'

/**
 * Progress (parent only): each Shakespeare passage said back from memory, as
 * "38 of 44 words". A count of one attempt and its date, never a percentage,
 * a grade or a trend line, and nothing the child said is kept.
 */
export default function RecitationHistory({ token, studentName }: { token: string; studentName: string }) {
  const { t, i18n } = useTranslation()
  const [attempts, setAttempts] = useState<RecitationAttempt[] | null>(null)

  useEffect(() => {
    let live = true
    setAttempts(null)
    fetchRecitationHistory(token, studentName)
      .then((r) => { if (live) setAttempts(r.attempts) })
      .catch(() => { if (live) setAttempts([]) })
    return () => { live = false }
  }, [token, studentName])

  if (attempts === null) return null
  return (
    <section className="rounded-2xl border border-sage-200 bg-white p-4" data-testid="recitation-history">
      <h3 className="text-base font-semibold text-navy-800">{t('recitation.historyTitle')}</h3>
      <p className="mt-0.5 text-xs text-gray-500">{t('recitation.historyNote')}</p>
      {attempts.length === 0 ? (
        <p className="mt-2 text-sm text-gray-600">{t('recitation.historyEmpty')}</p>
      ) : (
        <ul className="mt-2 space-y-1">
          {attempts.slice(0, 10).map((a, i) => (
            <li key={i} className="flex flex-wrap justify-between gap-x-3 text-sm text-gray-700 [overflow-wrap:anywhere]">
              <span>{t('recitation.historyRow', { title: a.title, recalled: a.words_recalled ?? 0, total: a.words_total ?? 0 })}</span>
              <span className="text-xs text-gray-500">{new Date(a.at).toLocaleDateString(i18n.language)}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
