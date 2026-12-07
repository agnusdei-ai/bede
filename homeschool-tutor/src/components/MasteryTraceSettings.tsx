/**
 * "Record checked work for grown-ups?" in Parent Setup (docs/DECISIONS.md
 * entry 56). On an installation that never answered, it asks once as a card,
 * with no answer chosen for the adult: "Not now" hides the card and starts
 * nothing. After that, or once anyone has answered, it is a plain switch that
 * stays available. It controls only the additional trace; Bede's usual
 * lesson records and mastery carry on either way, and the copy says so.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  dismissMasteryTraceCard, fetchMasteryTrace, setMasteryTrace, type MasteryTraceStatus,
} from '../services/api'

export default function MasteryTraceSettings({ token }: { token: string }) {
  const { t } = useTranslation()
  const [status, setStatus] = useState<MasteryTraceStatus | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(false)

  useEffect(() => {
    let live = true
    fetchMasteryTrace(token).then((s) => { if (live) setStatus(s) }).catch(() => { if (live) setStatus(null) })
    return () => { live = false }
  }, [token])

  if (status === null || !status.available) return null

  const act = async (fn: () => Promise<MasteryTraceStatus>) => {
    setBusy(true); setError(false)
    try { setStatus(await fn()) } catch { setError(true) } finally { setBusy(false) }
  }

  const explanation = (
    <ul className="mt-2 list-disc pl-5 text-xs text-gray-600 space-y-1" data-testid="mastery-trace-explanation">
      <li>{t('masteryTraceSetting.whatIsSaved')}</li>
      <li>{t('masteryTraceSetting.whereToSee')}</li>
      <li>{t('masteryTraceSetting.howToTurnOff')}</li>
      <li>{t('masteryTraceSetting.whatRemains')}</li>
    </ul>
  )

  if (status.show_card) {
    return (
      <section
        className="bg-white rounded-2xl border border-sage-300 shadow-sm mb-6 px-5 py-4"
        aria-labelledby="mastery-trace-card-title" data-testid="mastery-trace-card"
      >
        <h2 id="mastery-trace-card-title" className="text-sm font-semibold text-gray-800">{t('masteryTraceSetting.question')}</h2>
        <p className="text-xs text-gray-500 mt-1">{t('masteryTraceSetting.cardIntro')}</p>
        {explanation}
        <div className="flex flex-wrap items-center gap-2 mt-3">
          <button type="button" disabled={busy} className="min-h-[44px] rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600 disabled:opacity-40"
            onClick={() => act(() => setMasteryTrace(token, true))}>{t('masteryTraceSetting.yes')}</button>
          <button type="button" disabled={busy} className="min-h-[44px] rounded-lg border border-navy-200 px-4 py-2 text-sm text-navy-700 hover:bg-navy-50 disabled:opacity-40"
            onClick={() => act(() => setMasteryTrace(token, false))}>{t('masteryTraceSetting.no')}</button>
          <button type="button" disabled={busy} className="text-xs text-gray-500 underline min-h-[44px]"
            onClick={() => act(() => dismissMasteryTraceCard(token))}>{t('masteryTraceSetting.notNow')}</button>
        </div>
        <p className="text-xs mt-2 h-4" role="status">
          {error && <span className="text-red-600">{t('masteryTraceSetting.error')}</span>}
        </p>
      </section>
    )
  }

  return (
    <section className="bg-white rounded-2xl border border-gray-200 shadow-sm mb-6 px-5 py-4" aria-labelledby="mastery-trace-title">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="mastery-trace-title" className="text-sm font-semibold text-gray-800">{t('masteryTraceSetting.question')}</h2>
        <label className="flex items-center gap-2 text-sm min-h-[44px]">
          <input
            type="checkbox" role="switch" checked={status.enabled} disabled={busy}
            aria-describedby="mastery-trace-state"
            onChange={(e) => act(() => setMasteryTrace(token, e.target.checked))}
          />
          <span id="mastery-trace-state">{status.enabled ? t('masteryTraceSetting.on') : t('masteryTraceSetting.off')}</span>
        </label>
      </div>
      {explanation}
      <p className="text-xs mt-2 h-4" role="status">
        {error && <span className="text-red-600">{t('masteryTraceSetting.error')}</span>}
      </p>
    </section>
  )
}
