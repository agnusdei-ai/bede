import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { X, MessageSquare, ChevronLeft, ChevronRight, RotateCcw } from 'lucide-react'

/**
 * A static, clearly labeled PREVIEW of how Bede and Locuto would work together
 * for a parent. Nothing here calls a server, a model, or Locuto: the demo has
 * no paired Locuto installation, and Locuto's connector registers no
 * capability yet (homeschool-api/services/locuto_ipc/capabilities.py).
 * Everything shown is scripted copy in the locale files.
 *
 * Each journey is a LOOP, not a line: the last step hands the parent back to
 * the first, because a family keeps a rhythm of notice, draft, review, send.
 * The invariant every journey teaches is the one the spec enforces: Bede only
 * ever proposes a draft; the parent reads it, edits it, and sends it from
 * Locuto themselves.
 */

export const LOCUTO_JOURNEY_IDS = ['coopUpdate', 'familyReply', 'celebrate'] as const
export type LocutoJourneyId = (typeof LOCUTO_JOURNEY_IDS)[number]

interface Step { title: string; body: string; sample?: string }

export default function LocutoPreview({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation()
  const [journey, setJourney] = useState<LocutoJourneyId>('coopUpdate')
  const [index, setIndex] = useState(0)
  const closeRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    closeRef.current?.focus()
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const steps = t(`locutoPreview.journeys.${journey}.steps`, { returnObjects: true }) as Step[]
  const step = steps[index]
  const last = index === steps.length - 1

  const pick = (id: LocutoJourneyId) => { setJourney(id); setIndex(0) }

  return (
    <div className="fixed inset-0 z-[70] flex items-center justify-center bg-navy-900/50 p-3" role="dialog" aria-modal="true" aria-label={t('locutoPreview.title')}>
      <div className="flex max-h-[calc(100dvh-1.5rem)] w-full max-w-2xl flex-col rounded-2xl border border-sage-200 bg-parchment-50 shadow-xl">
        <div className="flex shrink-0 items-center justify-between border-b border-sage-200 px-4 py-3">
          <h2 className="flex items-center gap-2 font-display text-base font-bold text-navy-800">
            <MessageSquare size={18} aria-hidden="true" /> {t('locutoPreview.title')}
            <span className="rounded-full bg-gold-100 px-2 py-0.5 text-xs font-semibold text-navy-800">{t('locutoPreview.badge')}</span>
          </h2>
          <button ref={closeRef} type="button" onClick={onClose} aria-label={t('locutoPreview.close')}
            className="flex min-h-[44px] min-w-[44px] items-center justify-center rounded-lg text-gray-600 hover:bg-sage-100">
            <X size={18} aria-hidden="true" />
          </button>
        </div>

        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 py-3">
          <p className="text-sm text-navy-800">{t('locutoPreview.intro')}</p>
          <p className="rounded-lg border border-sage-200 bg-white px-3 py-2 text-xs text-gray-700">{t('locutoPreview.notLive')}</p>

          <div role="tablist" aria-label={t('locutoPreview.journeysLabel')} className="flex flex-wrap gap-2">
            {LOCUTO_JOURNEY_IDS.map((id) => (
              <button key={id} type="button" role="tab" aria-selected={journey === id} onClick={() => pick(id)}
                className={`min-h-[44px] rounded-lg border px-3 text-sm ${journey === id ? 'border-navy-400 bg-sage-100 font-semibold text-navy-800' : 'border-sage-200 bg-white text-gray-700 hover:bg-sage-50'}`}>
                {t(`locutoPreview.journeys.${id}.title`)}
              </button>
            ))}
          </div>

          <p className="text-sm text-gray-700">{t(`locutoPreview.journeys.${journey}.goal`)}</p>

          <div role="tabpanel" className="rounded-xl border border-sage-200 bg-white p-3">
            <p className="text-xs font-semibold uppercase tracking-wide text-gray-500" aria-live="polite">
              {t('locutoPreview.stepOf', { n: index + 1, total: steps.length })}{last ? ` · ${t('locutoPreview.loopsBack')}` : ''}
            </p>
            <h3 className="mt-1 font-display text-base font-bold text-navy-800">{step.title}</h3>
            <p className="mt-1 text-sm text-navy-800">{step.body}</p>
            {step.sample && (
              <blockquote className="mt-2 border-l-4 border-sage-300 bg-parchment-50 px-3 py-2 text-sm italic text-navy-800">{step.sample}</blockquote>
            )}
          </div>
        </div>

        <div className="flex shrink-0 items-center justify-between gap-2 border-t border-sage-200 px-4 py-3">
          <button type="button" disabled={index === 0} onClick={() => setIndex((i) => i - 1)}
            className="flex min-h-[44px] items-center gap-1 rounded-lg px-3 text-sm text-navy-800 hover:bg-sage-100 disabled:opacity-40">
            <ChevronLeft size={16} aria-hidden="true" /> {t('locutoPreview.back')}
          </button>
          {last ? (
            <button type="button" onClick={() => setIndex(0)}
              className="flex min-h-[44px] items-center gap-1 rounded-lg bg-navy-800 px-3 text-sm font-semibold text-white hover:bg-navy-700">
              <RotateCcw size={16} aria-hidden="true" /> {t('locutoPreview.again')}
            </button>
          ) : (
            <button type="button" onClick={() => setIndex((i) => i + 1)}
              className="flex min-h-[44px] items-center gap-1 rounded-lg bg-navy-800 px-3 text-sm font-semibold text-white hover:bg-navy-700">
              {t('locutoPreview.next')} <ChevronRight size={16} aria-hidden="true" />
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
