import { useEffect, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { NotebookPen, X } from 'lucide-react'

import { fetchEssayStatus } from '../services/essayStudioApi'
import type { Subject } from '../types'
import EssayStudioCardActions from './EssayStudioCardActions'
import {
  BAR_PANEL_CLASS, ESSAY_FULL_LABEL_CLASS, ESSAY_SHORT_LABEL_CLASS, NARROW_BUTTON_PADDING_CLASS,
} from '../utils/lessonHeaderLayout'

/** The subjects an essay is written under (`ESSAY_SUBJECTS` in
 * services/essay_studio.py), in the order the button prefers them. */
export const ESSAY_ENTRY_SUBJECTS: readonly Subject[] = ['language_arts', 'living_books']

/** The subject an essay started from this lesson is filed under: the lesson's
 * own subject when it is one, else the first of them in the learner's plan.
 * Null when the plan has neither. */
export function essaySubjectFor(current: Subject, plan: readonly Subject[]): Subject | null {
  if (ESSAY_ENTRY_SUBJECTS.includes(current)) return current
  return ESSAY_ENTRY_SUBJECTS.find((s) => plan.includes(s)) ?? null
}

type Closed = 'grade' | 'not_ready' | 'subject' | 'unavailable'

/**
 * Essay Studio's button in the lesson's top bar, on every subject (owner
 * direction 2026-11-29: the earlier entry appeared only once the lesson
 * reached Language Arts or Living Books, and every session opens on Morning
 * Time, so a child never found it). Bede's invitation card stays as well.
 *
 * Tapping it opens a small panel. Where the studio is open to this child it
 * shows the same start / continue choices as Bede's card, and the essay is
 * filed under Language Arts (or Living Books) whatever lesson is on screen.
 * Where it is not, it says why in one plain sentence: it opens in grade 3; a
 * grade 3-5 writer waits for a parent's "ready to write" tick; or the plan
 * has neither writing subject. The server still decides every rule.
 *
 * `onOpenSetup` adds a button to Parent Setup beside the readiness sentence
 * where the caller can open it (the public demo).
 */
export default function EssayStudioEntry({
  token, studentName, subject, plan, timeRemainingSeconds, disabled = false, refreshKey = 0, onOpen, onOpenSetup,
}: {
  token: string
  studentName: string
  subject: Subject
  plan: readonly Subject[]
  timeRemainingSeconds?: number | null
  disabled?: boolean
  refreshKey?: number
  onOpen: (draftId: string) => void
  onOpenSetup?: () => void
}) {
  const { t } = useTranslation()
  const panelId = useId()
  const [open, setOpen] = useState(false)
  const [closed, setClosed] = useState<Closed | null>(null)
  const [ready, setReady] = useState(false)
  const writing = essaySubjectFor(subject, plan)

  useEffect(() => {
    if (!open) return
    let live = true
    setReady(false)
    setClosed(null)
    fetchEssayStatus(token, studentName, writing ?? subject)
      .then((s) => {
        if (!live) return
        if (s.available && writing) setClosed(null)
        else if (s.narration_first) setClosed('not_ready')
        else if (s.reason === 'grade') setClosed('grade')
        else if (!writing || s.reason === 'subject') setClosed('subject')
        else setClosed('unavailable')
        setReady(true)
      })
      .catch(() => { if (live) { setClosed('unavailable'); setReady(true) } })
    return () => { live = false }
  }, [open, token, studentName, writing, subject, refreshKey])

  return (
    <div className="relative shrink-0" data-testid="essay-entry">
      <button
        type="button" aria-expanded={open} aria-controls={panelId} disabled={disabled}
        onClick={() => setOpen((o) => !o)} aria-label={t('essayStudio.title')} title={t('essayStudio.entryTooltip')}
        className={`inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-1.5 whitespace-nowrap rounded-lg border border-navy-300 bg-white px-2.5 py-2 text-sm font-medium text-navy-700 hover:bg-navy-50 disabled:opacity-50 ${NARROW_BUTTON_PADDING_CLASS}`}
      >
        {/* Kept short, by the lesson bar's width in rem, so the text size
            counts (utils/lessonHeaderLayout.ts): the full name where the bar
            is one row, a shorter word below that, and the icon alone where
            even the word would push a button off a phone at 200% text. The
            aria-label and title name it either way, and TouchTitles shows
            the title on a tap. */}
        <NotebookPen size={16} aria-hidden="true" />
        <span className={ESSAY_SHORT_LABEL_CLASS} aria-hidden="true">{t('essayStudio.shortTitle')}</span>
        <span className={ESSAY_FULL_LABEL_CLASS} aria-hidden="true">{t('essayStudio.title')}</span>
      </button>
      {open && (
        <div
          id={panelId} data-testid="essay-entry-panel" role="region" aria-label={t('essayStudio.title')}
          className={`${BAR_PANEL_CLASS} mt-2 rounded-xl border border-sage-200 bg-parchment-50 p-4 shadow-lg`}
        >
          <div className="flex items-start justify-between gap-2">
            <p className="text-sm text-gray-700">{t('essayStudio.promise')}</p>
            <button
              type="button" onClick={() => setOpen(false)} aria-label={t('essayStudio.entryClose')}
              className="-m-2 min-h-[44px] min-w-[44px] shrink-0 rounded-lg p-2 text-gray-500 hover:text-gray-700"
            >
              <X size={16} aria-hidden="true" />
            </button>
          </div>
          {!ready ? null : closed === null && writing ? (
            <EssayStudioCardActions
              token={token} studentName={studentName} subject={writing} prompt=""
              timeRemainingSeconds={timeRemainingSeconds} disabled={disabled} refreshKey={refreshKey}
              onOpen={(id) => { setOpen(false); onOpen(id) }}
            />
          ) : (
            <div data-testid={closed === 'not_ready' ? 'essay-entry-not-ready' : 'essay-entry-closed'}>
              <p className="mt-2 text-sm text-gray-700">
                {t(closed === 'grade' ? 'essayStudio.entryOpensInGrade3'
                  : closed === 'not_ready' ? 'essayStudio.entryNotReady'
                  : closed === 'subject' ? 'essayStudio.entryNeedsSubject'
                  : 'essayStudio.entryUnavailable')}
              </p>
              {closed === 'not_ready' && onOpenSetup && (
                <button
                  type="button" onClick={() => { setOpen(false); onOpenSetup() }}
                  className="mt-2 min-h-[44px] rounded-lg border border-navy-300 bg-white px-3 py-2 text-sm font-medium text-navy-700 hover:bg-navy-50"
                >
                  {t('essayStudio.entryOpenSetup')}
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
