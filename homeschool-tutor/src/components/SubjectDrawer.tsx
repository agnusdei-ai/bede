import { useState } from 'react'
import { X, CheckCircle } from 'lucide-react'
import { SUBJECT_MAP } from '../types'
import type { Subject, SessionConfig } from '../types'
import { subjectLabel } from '../utils/subjectLabel'
import { useTranslation } from 'react-i18next'
import { todayItems } from '../utils/todayPlan'
import { readTicks, setTick } from '../utils/todayTicks'

interface SubjectDrawerProps {
  open: boolean
  subjects: Subject[]
  currentSubject: Subject
  completed: Subject[]
  config: SessionConfig
  onNext: () => void
  onClose: () => void
  disabled?: boolean
}

export default function SubjectDrawer({
  open, subjects, currentSubject, completed, config, onNext, onClose, disabled
}: SubjectDrawerProps) {
  const { t } = useTranslation()
  // Only to redraw after a tick; the ticks themselves are read from storage.
  const [, setTicked] = useState<string[]>([])
  if (!open) return null

  const currentIndex = subjects.indexOf(currentSubject)
  // After a jump ahead, subjects BEFORE this one can still be open; the store's
  // nextSubjectIndex goes back to them, so the button has to be here for that.
  const hasNext = currentIndex < subjects.length - 1
    || subjects.some((subj) => subj !== currentSubject && !completed.includes(subj))
  const allDone = subjects.every((subj) => completed.includes(subj))
  const plan = todayItems(config)
  const anotherOpen = subjects.some((subj) => subj !== currentSubject && !completed.includes(subj))
  const planDate = config.today?.date ?? ''
  const ticks = plan ? readTicks(planDate, config.student_name) : []
  // Today's plan can change under a lesson; the current subject still shows.
  const removedCurrent = !!plan && !subjects.includes(currentSubject)

  const row = (subj: Subject, minutes?: number, focus?: string) => {
              const info = SUBJECT_MAP[subj]
              const isCurrent = subj === currentSubject
              const isDone = completed.includes(subj)

              return (
                <div
                  key={subj}
                  style={{ borderLeftColor: info.color, borderLeftWidth: '4px' }}
                  className={`flex items-center gap-3 min-w-0 ${plan ? 'flex-wrap' : ''} pl-2 pr-3 py-2.5 rounded-xl transition-colors ${
                    isCurrent ? 'bg-navy-50' : 'hover:bg-gray-50'
                  }`}
                >
                  {isDone ? (
                    <CheckCircle size={16} className="text-navy-500 shrink-0 animate-fade-in" />
                  ) : isCurrent ? (
                    <div className="w-4 h-4 rounded-full bg-navy-500 shrink-0 ring-2 ring-navy-100 ring-offset-1 animate-ring-pulse" />
                  ) : (
                    <div className="w-4 h-4 rounded-full border-2 border-gray-300 shrink-0" />
                  )}
                  <info.Icon
                    size={14}
                    className={`shrink-0 ${isCurrent ? 'text-navy-600' : isDone ? 'text-gray-400' : 'text-gray-400'}`}
                  />
                  {/* min-w-0 lets truncate actually shrink below its content
                      width — a flex child's default min-width:auto is what
                      silently defeats truncate without it. Every label fits
                      on one line at the drawer's usual widths; this is the
                      fallback for the longest ones (Greek & New Testament
                      Foundations) on a narrow phone. */}
                  {/* In today's plan the name and focus take their own line
                      when the row is too narrow for them (large text). */}
                  <span className={`min-w-0 ${plan ? 'grow basis-[10rem]' : 'flex-1'}`}>
                    <span
                      title={subjectLabel(t, subj)}
                      className={`block ${plan ? 'break-words' : 'truncate'} text-sm ${
                        isCurrent ? 'font-semibold text-navy-700'
                        : isDone ? 'text-gray-400 line-through'
                        : 'text-gray-600'
                      }`}
                    >
                      {subjectLabel(t, subj)}
                    </span>
                    {focus && <span className="block break-words text-xs text-gray-600">{focus}</span>}
                  </span>
                  <span className="text-xs text-gray-400 tabular-nums shrink-0">{minutes ?? info.durationMin}m</span>
                </div>
              )
  }

  return (
    <>
      {/* Backdrop */}
      <div
        className="fixed inset-0 bg-black/40 z-40 animate-fade-in"
        onClick={onClose}
      />

      {/* Sheet */}
      <div className="fixed bottom-0 left-0 right-0 z-50 bg-white rounded-t-2xl shadow-2xl animate-slide-up max-h-[75vh] overflow-y-auto">
        {/* Handle */}
        <div className="flex justify-center pt-3 pb-2">
          <div className="w-10 h-1 rounded-full bg-gray-200" />
        </div>

        <div className="px-5 pb-6">
          {/* Title row */}
          <div className="flex items-center justify-between mb-4">
            <span className="text-xs font-semibold text-gray-400 uppercase tracking-wider">
              {t('today.drawerTitle')}
            </span>
            <button onClick={onClose} aria-label={t('moreMenu.close')} className="p-1 min-w-[44px] min-h-[44px] -m-2 flex items-center justify-center text-gray-400 hover:text-gray-600 rounded-lg">
              <X size={16} />
            </button>
          </div>

          {plan && config.today?.child_note && (
            <div className="mb-4 px-3 py-2 bg-parchment-100 rounded-lg border border-sage-200">
              <p className="text-xs font-semibold text-gray-700">{t('today.noteTitle')}</p>
              <p className="text-sm text-gray-700 whitespace-pre-wrap break-words">{config.today.child_note}</p>
            </div>
          )}

          {/* Subject list */}
          <div className="space-y-1 mb-4">
            {!plan && subjects.map((subj) => row(subj))}
            {plan && removedCurrent && row(currentSubject)}
            {plan?.map((item) => {
              if (item.kind === 'subject') return row(item.subject, item.minutes, item.focus)
              const done = ticks.includes(item.id)
              return (
                <div key={`activity-${item.id}`} className="flex flex-wrap items-center gap-2 min-w-0 pr-3 py-1">
                  <label className="flex items-center justify-center w-11 h-11 min-w-[44px] min-h-[44px] shrink-0 cursor-pointer">
                    <input
                      type="checkbox"
                      className="w-5 h-5 accent-sage-600"
                      checked={done}
                      aria-label={t('today.tick', { title: item.title, interpolation: { escapeValue: false } })}
                      onChange={(e) => setTicked(setTick(planDate, config.student_name, item.id, e.target.checked))}
                    />
                  </label>
                  <span className="grow basis-[10rem] min-w-0">
                    <span className={`block break-words text-sm ${done ? 'text-gray-400 line-through' : 'text-gray-700'}`}>{item.title}</span>
                    <span className="block text-xs text-gray-500">{t('today.offScreen')}</span>
                  </span>
                  <span className="text-xs text-gray-400 tabular-nums shrink-0">{item.minutes}m</span>
                </div>
              )
            })}
          </div>

          {/* Unit / Faith context */}
          {(config.current_unit || config.faith_emphasis) && (
            <div className="space-y-2 mb-4 pt-3 border-t border-gray-100">
              {config.current_unit && (
                <div className="text-xs text-gray-500 leading-relaxed">
                  <span className="font-medium text-gray-700">{t('today.unit')} </span>
                  {config.current_unit}
                </div>
              )}
              {config.faith_emphasis && (
                <div className="px-3 py-2 bg-gold-50 rounded-lg border border-gold-200">
                  <div className="text-xs text-gold-700 leading-relaxed">{config.faith_emphasis}</div>
                </div>
              )}
            </div>
          )}

          {/* Next subject button */}
          {(plan ? !allDone : hasNext && !allDone) && (
            <button
              onClick={() => { onNext(); onClose() }}
              disabled={disabled}
              className="w-full py-3 bg-navy-500 text-white rounded-xl font-semibold text-sm hover:bg-navy-600 disabled:opacity-40 transition-all hover:scale-[1.02] active:scale-[0.98] disabled:hover:scale-100"
            >
              {t(plan && !anotherOpen ? 'today.moveOnFinish' : 'today.nextSubjectButton')}
            </button>
          )}
          {allDone && (
            <div className="text-center text-sm text-navy-600 font-medium py-2">
              {t('today.allDone')}
            </div>
          )}

          {/* Safe area bottom spacing */}
          <div className="pb-safe" />
        </div>
      </div>
    </>
  )
}
