import { useEffect, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Loader2 } from 'lucide-react'

import { ParentalConsentRequiredError } from '../services/api'
import { EssayStudioError, createEssayDraft, fetchEssayStatus } from '../services/essayStudioApi'
import type { EssayExercise, EssayStudioStatus } from '../services/essayStudioApi'
import type { Subject } from '../types'

/**
 * The buttons on Bede's Essay Studio card (docs/ESSAY_STUDIO.md). Opening is
 * the student's choice: nothing opens when the card streams in.
 *
 * Asks `GET /status` for this subject. Not available: nothing is shown. An
 * unfinished draft: **Continue writing** first, with **Start an essay** as a
 * second choice that has to be confirmed, because it replaces the unfinished
 * draft. Otherwise **Start an essay** with a choice of exercise, the one Bede
 * suggested picked first.
 */
export default function EssayStudioCardActions({
  token, studentName, subject, prompt, suggestedExercise, timeRemainingSeconds, disabled = false,
  refreshKey = 0, onOpen,
}: {
  token: string
  studentName: string
  subject: Subject
  prompt: string
  suggestedExercise?: string | null
  timeRemainingSeconds?: number | null
  disabled?: boolean
  /** Changes when the studio closes, so the card asks again. */
  refreshKey?: number
  onOpen: (draftId: string) => void
}) {
  const { t } = useTranslation()
  const ids = useId()
  const [status, setStatus] = useState<EssayStudioStatus | null>(null)
  const [picked, setPicked] = useState<EssayExercise | ''>('')
  const [confirmingReplace, setConfirmingReplace] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    fetchEssayStatus(token, studentName, subject)
      .then((s) => { if (live) setStatus(s) })
      .catch(() => { if (live) setStatus(null) })
    return () => { live = false }
  }, [token, studentName, subject, refreshKey])

  const exercises = status?.exercises ?? []
  // Derived during render, so the buttons never show before a choice exists
  // (an effect would leave one frame where a tap does nothing).
  // The invited exercise when the student may start it; otherwise the one
  // the ladder suggests next (never just the first listed).
  const fallback = (exercises.find((e) => e.id === suggestedExercise)
    ?? exercises.find((e) => e.id === status?.suggested) ?? exercises[0])?.id ?? ''
  const exercise: EssayExercise | '' = picked && exercises.some((e) => e.id === picked) ? picked : fallback
  const setExercise = setPicked

  if (!status?.available) return null

  const start = async (replace: boolean) => {
    if (!exercise) return
    setBusy(true)
    setError(null)
    try {
      const d = await createEssayDraft(token, studentName, {
        subject, exercise, prompt,
        ...(replace ? { replace: true } : {}),
        ...(typeof timeRemainingSeconds === 'number' ? { time_remaining_seconds: Math.max(0, Math.floor(timeRemainingSeconds)) } : {}),
      })
      setConfirmingReplace(false)
      onOpen(d.id)
    } catch (err) {
      if (err instanceof EssayStudioError && err.code === 'not_enough_time') setError(t('essayStudio.notEnoughTime'))
      else if (err instanceof EssayStudioError && err.code === 'active_draft_exists') {
        // Another tablet started one meanwhile: show the confirm step.
        setStatus((s) => s && { ...s, active: err.active ?? s.active })
        setConfirmingReplace(true)
      } else if (err instanceof ParentalConsentRequiredError) setError(t('essayStudio.consentNeeded'))
      else setError(t('essayStudio.cardError'))
    } finally {
      setBusy(false)
    }
  }

  const exercisePicker = exercises.length > 1 && (
    <fieldset className="mt-2">
      <legend className="text-xs font-medium text-gray-700">{t('essayStudio.exerciseLabel')}</legend>
      <div className="mt-1 flex flex-wrap gap-2">
        {exercises.map((e) => (
          <label key={e.id} className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 rounded-lg border border-sage-300 bg-white px-3 py-2 text-sm text-gray-800 has-[:checked]:border-navy-500 has-[:checked]:bg-navy-50">
            <input
              type="radio" name={`${ids}-exercise`} value={e.id}
              checked={exercise === e.id} onChange={() => setExercise(e.id)}
            />
            {e.label}
          </label>
        ))}
      </div>
    </fieldset>
  )

  const primary = 'mt-2 inline-flex min-h-[44px] items-center gap-2 rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600 disabled:opacity-50'
  const secondary = 'mt-2 inline-flex min-h-[44px] items-center gap-2 rounded-lg border border-navy-300 bg-white px-4 py-2 text-sm font-medium text-navy-700 hover:bg-navy-50 disabled:opacity-50'
  const active = status.active

  return (
    <div className="mt-1" data-testid="essay-card-actions">
      {active ? (
        <div className="flex flex-wrap gap-2">
          <button type="button" disabled={disabled || busy} onClick={() => onOpen(active.id)} className={primary}>
            {t('essayStudio.cardContinue')}
          </button>
          {!confirmingReplace && (
            <button type="button" disabled={disabled || busy} onClick={() => { setError(null); setConfirmingReplace(true) }} className={secondary}>
              {t('essayStudio.cardStart')}
            </button>
          )}
        </div>
      ) : (
        <>
          {exercisePicker}
          <button type="button" disabled={disabled || busy || !exercise} onClick={() => void start(false)} className={primary}>
            {busy && <Loader2 size={16} className="motion-safe:animate-spin" />}
            {busy ? t('essayStudio.cardOpening') : t('essayStudio.cardStart')}
          </button>
        </>
      )}

      {active && confirmingReplace && (
        <div
          role="alertdialog" aria-modal="false" aria-labelledby={`${ids}-replace-title`} aria-describedby={`${ids}-replace-body`}
          className="mt-2 rounded-lg border border-amber-300 bg-white p-3"
        >
          <p id={`${ids}-replace-title`} className="text-sm font-semibold text-navy-700">{t('essayStudio.replaceTitle')}</p>
          <p id={`${ids}-replace-body`} className="text-sm text-gray-700">{t('essayStudio.replaceBody', { title: active.title })}</p>
          {exercisePicker}
          <div className="flex flex-wrap gap-2">
            <button type="button" disabled={busy || !exercise} onClick={() => void start(true)} className={primary}>
              {busy && <Loader2 size={16} className="motion-safe:animate-spin" />}
              {t('essayStudio.replaceYes')}
            </button>
            <button type="button" disabled={busy} onClick={() => setConfirmingReplace(false)} className={secondary}>
              {t('essayStudio.replaceNo')}
            </button>
          </div>
        </div>
      )}

      {error && <p role="status" className="mt-2 text-sm text-gray-800">{error}</p>}
    </div>
  )
}
