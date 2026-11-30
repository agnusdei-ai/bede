import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { fetchOratorHistory, type Rehearsal } from '../services/oratorsStudioApi'

/**
 * Progress (parent only): the passages a student rehearsed aloud in Orator's
 * Studio, and when. Which passage and the date, nothing else: no count, no
 * time, no score, nothing the child said. Prayer and Scripture are never
 * recorded, so they never appear here.
 */
export default function OratorsStudioHistory({ token, studentName }: { token: string; studentName: string }) {
  const { t, i18n } = useTranslation()
  const [rows, setRows] = useState<Rehearsal[] | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let live = true
    setRows(null)
    setFailed(false)
    fetchOratorHistory(token, studentName)
      .then((r) => { if (live) setRows(r.rehearsals) })
      .catch(() => { if (live) { setFailed(true); setRows([]) } })
    return () => { live = false }
  }, [token, studentName])

  if (rows === null) return null
  return (
    <section className="rounded-2xl border border-sage-200 bg-white p-4" data-testid="orator-history">
      <h3 className="text-base font-semibold text-navy-800">{t('oratorsStudio.historyTitle')}</h3>
      <p className="mt-0.5 text-xs text-gray-500">{t('oratorsStudio.historyIntro')}</p>
      {failed ? (
        <p className="mt-2 text-sm text-gray-600">{t('oratorsStudio.historyFailed')}</p>
      ) : rows.length === 0 ? (
        <p className="mt-2 text-sm text-gray-600">{t('oratorsStudio.historyEmpty')}</p>
      ) : (
        <ul className="mt-2 space-y-1">
          {rows.slice(0, 20).map((r, i) => (
            <li key={i} className="flex flex-wrap justify-between gap-x-3 text-sm text-gray-700 [overflow-wrap:anywhere]">
              <span>{r.title}</span>
              <span className="text-xs text-gray-500">{new Date(r.at).toLocaleDateString(i18n.language)}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
