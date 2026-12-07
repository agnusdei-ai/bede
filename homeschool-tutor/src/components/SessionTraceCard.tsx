/**
 * One session, for grown-ups (docs/DECISIONS.md entry 56, phase 1): what was
 * checked and who decided each part, as in the scoring matrix. Counts and
 * next steps only: no minutes, no percentages, no score for the child, and a
 * missed answer is never listed. Shown on Progress and at the end of a
 * session; never on a child's screen.
 */
import { useTranslation } from 'react-i18next'
import type { SessionTrace, TraceSkill } from '../services/api'
import ObservationItem from './ObservationItem'

function Section({ title, decided, children }: { title: string; decided: string; children: React.ReactNode }) {
  return (
    <section className="mt-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-sm font-semibold text-navy-800">{title}</h4>
        <span className="rounded-full border border-navy-200 bg-parchment-50 px-2 py-0.5 text-xs text-navy-700">{decided}</span>
      </div>
      {children}
    </section>
  )
}

function NextStep({ step }: { step: TraceSkill['next_step'] }) {
  const { t } = useTranslation()
  if (!step) return null
  const key = step.kind === 'keep_practising' ? 'nextKeep' : step.kind === 'move_on' ? 'nextMoveOn' : 'nextSecure'
  return <span className="block text-xs text-gray-600">{t(`masteryTrace.${key}`, { label: step.label })}</span>
}

export default function SessionTraceCard({ trace }: { trace: SessionTrace }) {
  const { t } = useTranslation()
  const { practice, lesson_checkins: lessons, recitation, essay } = trace
  const empty = !practice.skills.length && !lessons.skills.length && !recitation.observations.length
    && !essay.drafts.length && !essay.readings_awaiting_you
  return (
    <div className="rounded-xl border border-navy-100 bg-parchment-50 p-4" data-testid="session-trace">
      <h3 className="text-sm font-bold text-navy-800">{t('masteryTrace.sessionTitle')}</h3>
      {empty && <p className="mt-2 text-sm text-gray-600">{t('masteryTrace.nothingChecked')}</p>}
      {practice.skills.length > 0 && (
        <Section title={t('masteryTrace.practice')} decided={t('masteryTrace.decidedCode')}>
          <ul className="mt-1 space-y-1 text-sm text-gray-800">
            {practice.skills.map((s) => (
              <li key={`${s.subject_area}.${s.skill_id}`}>
                <span className="font-medium">{s.label}</span>: {t('masteryTrace.firstTryAfterHint', { first: s.first_try, hint: s.after_hint })}
                <NextStep step={s.next_step} />
              </li>
            ))}
          </ul>
        </Section>
      )}
      {lessons.skills.length > 0 && (
        <Section title={t('masteryTrace.lessonCheckins')} decided={t('masteryTrace.decidedBede')}>
          <ul className="mt-1 space-y-1 text-sm text-gray-800">
            {lessons.skills.map((s) => (
              <li key={`${s.subject_area}.${s.skill_id}`}>
                <span className="font-medium">{s.label}</span>: {t('masteryTrace.noted', { count: s.first_try + s.after_hint })}
                <NextStep step={s.next_step} />
              </li>
            ))}
          </ul>
        </Section>
      )}
      {recitation.observations.length > 0 && (
        <Section title={t('masteryTrace.recitation')} decided={t('masteryTrace.decidedYou')}>
          <p className="mt-1 text-xs text-gray-600">{t('masteryTrace.proposalsOnly')}</p>
          <ul className="mt-2 space-y-2">
            {recitation.observations.map((o, i) => <ObservationItem key={o.id ?? i} o={o} />)}
          </ul>
        </Section>
      )}
      {(essay.drafts.length > 0 || essay.readings_awaiting_you > 0) && (
        <Section title={t('masteryTrace.essay')} decided={t('masteryTrace.decidedYou')}>
          <p className="mt-1 text-sm text-gray-800">
            {essay.drafts.length > 0 && t('masteryTrace.essayDrafts', { count: essay.drafts.length })}
            {essay.drafts.length > 0 && essay.readings_awaiting_you > 0 && ' · '}
            {essay.readings_awaiting_you > 0 && t('masteryTrace.readingsAwaiting', { count: essay.readings_awaiting_you })}
          </p>
        </Section>
      )}
    </div>
  )
}
