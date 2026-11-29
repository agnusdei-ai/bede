import { useEffect, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PenLine } from 'lucide-react'

import { fetchEssayStatus } from '../services/essayStudioApi'
import type { Subject } from '../types'
import EssayStudioCardActions from './EssayStudioCardActions'

/** The subjects Essay Studio is offered in (`ESSAY_SUBJECTS` in
 * services/essay_studio.py). Only saves a status call in other subjects: the
 * server still decides, so a subject missing here hides the entry and
 * nothing more. */
export const ESSAY_ENTRY_SUBJECTS: readonly Subject[] = ['language_arts', 'living_books']

/**
 * The student's own way into Essay Studio during a lesson (owner direction
 * 2026-11-29), beside Bede's invitation card, which stays. Shown only when
 * the server says the studio is available right now for this student and
 * subject (grades 3-12, grades 3-5 once a parent marks them ready, the
 * subject in today's plan, enough time left), so every rule lives in one
 * place. Collapsed by default: one quiet button, never a prompt to write.
 * Opening it shows the same start / continue choices as Bede's card, with
 * no question set (the student writes on their own topic).
 *
 * `onOpenSetup` (the public demo only, owner direction 2026-11-29): a grade
 * 3-5 student a parent has not yet marked ready to write also sees the
 * button, and opening it says so and offers the parent setup. Nothing opens
 * until the parent ticks it, the same readiness rule as everywhere else.
 * Without it (the household app) such a student sees nothing, as before.
 */
export default function EssayStudioEntry({
  token, studentName, subject, timeRemainingSeconds, disabled = false, refreshKey = 0, onOpen, onOpenSetup,
}: {
  token: string
  studentName: string
  subject: Subject
  timeRemainingSeconds?: number | null
  disabled?: boolean
  refreshKey?: number
  onOpen: (draftId: string) => void
  onOpenSetup?: () => void
}) {
  const { t } = useTranslation()
  const panelId = useId()
  const [available, setAvailable] = useState(false)
  const [notReady, setNotReady] = useState(false)
  const [open, setOpen] = useState(false)
  const offered = ESSAY_ENTRY_SUBJECTS.includes(subject)

  useEffect(() => {
    let live = true
    setOpen(false)
    if (!offered) { setAvailable(false); setNotReady(false); return }
    fetchEssayStatus(token, studentName, subject)
      .then((s) => { if (live) { setAvailable(Boolean(s.available)); setNotReady(Boolean(s.narration_first)) } })
      .catch(() => { if (live) { setAvailable(false); setNotReady(false) } })
    return () => { live = false }
  }, [token, studentName, subject, offered, refreshKey])

  const waiting = !available && notReady && onOpenSetup !== undefined
  if (!offered || (!available && !waiting)) return null

  return (
    <div className="border-b border-sage-200 bg-parchment-50 px-4 py-2" data-testid="essay-entry">
      <button
        type="button" aria-expanded={open} aria-controls={panelId} disabled={disabled}
        onClick={() => setOpen((o) => !o)}
        className="inline-flex min-h-[44px] items-center gap-2 rounded-lg border border-navy-300 bg-white px-3 py-2 text-sm font-medium text-navy-700 hover:bg-navy-50 disabled:opacity-50"
      >
        <PenLine size={16} aria-hidden="true" /> {t('essayStudio.title')}
      </button>
      {open && (
        <div id={panelId} className="mt-2" data-testid="essay-entry-panel">
          <p className="text-sm text-gray-700">{t('essayStudio.promise')}</p>
          {waiting ? (
            <div data-testid="essay-entry-not-ready">
              <p className="mt-1 text-sm text-gray-700">{t('essayStudio.entryNotReady')}</p>
              <button
                type="button" onClick={() => { setOpen(false); onOpenSetup?.() }}
                className="mt-2 min-h-[44px] rounded-lg border border-navy-300 bg-white px-3 py-2 text-sm font-medium text-navy-700 hover:bg-navy-50"
              >
                {t('essayStudio.entryOpenSetup')}
              </button>
            </div>
          ) : (
          <EssayStudioCardActions
            token={token} studentName={studentName} subject={subject} prompt=""
            timeRemainingSeconds={timeRemainingSeconds} disabled={disabled} refreshKey={refreshKey}
            onOpen={(id) => { setOpen(false); onOpen(id) }}
          />
          )}
        </div>
      )}
    </div>
  )
}
