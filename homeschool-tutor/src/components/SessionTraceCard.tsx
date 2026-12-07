/**
 * One sign-in, for grown-ups (docs/DECISIONS.md entry 56, phase 1): what was
 * checked and who decided each part, as in the scoring matrix. Counts and
 * next steps only: no minutes, no percentages, no score for the child, and a
 * missed or shown answer is never listed (the card says so). First try,
 * after a hint and with help are kept apart. Essay work is activity, not a
 * measure of writing. Shown on Progress and at the end of a session; never
 * on a child's screen.
 */
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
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

function attempts(t: TFunction, s: TraceSkill): string {
  const parts = [t('masteryTrace.firstTry', { count: s.first_try }), t('masteryTrace.afterHint', { count: s.after_hint })]
  if (s.with_help) parts.push(t('masteryTrace.withHelp', { count: s.with_help }))
  if (s.not_recorded) parts.push(t('masteryTrace.notRecorded', { count: s.not_recorded }))
  return parts.join(', ')
}

function SkillList({ skills, describe }: { skills: TraceSkill[]; describe: (s: TraceSkill) => string }) {
  return (
    <ul className="mt-1 space-y-1 text-sm text-gray-800">
      {skills.map((s) => (
        <li key={`${s.subject_area}.${s.skill_id}`}>
          <span className="font-medium">{s.label}</span>: {describe(s)}
          <NextStep step={s.next_step} />
        </li>
      ))}
    </ul>
  )
}

export default function SessionTraceCard({ trace }: { trace: SessionTrace }) {
  const { t } = useTranslation()
  const { practice, lesson_checkins: lessons, recitation, essay } = trace
  const marked = trace.marked_quizzes ?? { decided_by: 'adult', skills: [] }
  const linked = essay.drafts_linked ?? []
  const byTime = essay.drafts_matched_by_time ?? []
  const notAssessed = trace.not_assessed ?? []
  const empty = !practice.skills.length && !marked.skills.length && !lessons.skills.length
    && !recitation.observations.length && !linked.length && !byTime.length && !essay.readings_awaiting_you
  return (
    <div className="rounded-xl border border-navy-100 bg-parchment-50 p-4" data-testid="session-trace">
      <h3 className="text-sm font-bold text-navy-800">{t('masteryTrace.sessionTitle')}</h3>
      {empty && <p className="mt-2 text-sm text-gray-600">{t('masteryTrace.nothingChecked')}</p>}
      {practice.skills.length > 0 && (
        <Section title={t('masteryTrace.practice')} decided={t('masteryTrace.decidedCode')}>
          <SkillList skills={practice.skills} describe={(s) => attempts(t, s)} />
          <p className="mt-1 text-xs text-gray-600" data-testid="answers-shown-note">{t('masteryTrace.answersShownNote')}</p>
        </Section>
      )}
      {marked.skills.length > 0 && (
        <Section title={t('masteryTrace.markedQuizzes')} decided={t('masteryTrace.decidedAdult')}>
          <SkillList skills={marked.skills} describe={(s) => t('masteryTrace.markedRight', { count: s.first_try + s.after_hint + s.with_help + s.not_recorded })} />
        </Section>
      )}
      {lessons.skills.length > 0 && (
        <Section title={t('masteryTrace.lessonCheckins')} decided={t('masteryTrace.decidedBede')}>
          <SkillList skills={lessons.skills} describe={(s) => attempts(t, s)} />
        </Section>
      )}
      {recitation.observations.length > 0 && (
        <Section title={t('masteryTrace.recitation')} decided={t('masteryTrace.decidedYou')}>
          <p className="mt-1 text-xs text-gray-600">{t('masteryTrace.proposalsOnly')}</p>
          <p className="mt-1 text-xs text-gray-600">{t('masteryTrace.passageComparisonNote')}</p>
          <ul className="mt-2 space-y-2">
            {recitation.observations.map((o, i) => <ObservationItem key={o.id ?? i} o={o} />)}
          </ul>
        </Section>
      )}
      {(linked.length > 0 || byTime.length > 0 || essay.readings_awaiting_you > 0) && (
        <Section title={t('masteryTrace.essay')} decided={t('masteryTrace.decidedYou')}>
          <p className="mt-1 text-xs text-gray-600">{t('masteryTrace.essayActivityOnly')}</p>
          <ul className="mt-1 space-y-1 text-sm text-gray-800">
            {linked.length > 0 && <li data-testid="essay-linked">{t('masteryTrace.essayLinked', { count: linked.length })}</li>}
            {byTime.length > 0 && <li data-testid="essay-by-time">{t('masteryTrace.essayMatchedByTime', { count: byTime.length })}</li>}
            {essay.links_incomplete && <li className="text-xs text-gray-600">{t('masteryTrace.essayLinksIncomplete')}</li>}
            {essay.readings_awaiting_you > 0 && <li>{t('masteryTrace.readingsAwaiting', { count: essay.readings_awaiting_you })}</li>}
          </ul>
        </Section>
      )}
      {notAssessed.length > 0 && (
        <p className="mt-3 text-sm text-gray-700" data-testid="not-assessed">
          {t('masteryTrace.notAssessed', { subjects: notAssessed.map((s) => t(`subjects.${s}`)).join(', ') })}
        </p>
      )}
    </div>
  )
}
