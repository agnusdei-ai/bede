/**
 * The work ledger — what a student has actually DONE.
 *
 * Sits next to the mastery snapshots on the Progress page and deliberately
 * looks different from them, because it means something different. A
 * mastery snapshot renders probability bars: an inference about the child.
 * This renders counts and dates: a record of events. Giving the two the
 * same visual language would blur exactly the distinction the backend went
 * to some trouble to preserve (see services/diagnostic/activity.py).
 *
 * Three rules this component follows, each mirroring one the API already
 * enforces:
 *
 *  1. No bars, percentages, or progress rings. Those read as "how far
 *     along is my child", which is the mastery card's job. Here the honest
 *     visual is a count.
 *  2. Unscored work is shown as unscored, never as zero. A dimension Bede
 *     didn't observe is a blank, and a blank must not look like a low mark.
 *     The converse holds too and is easier to get wrong: work scored at
 *     the FLOOR of every scale must not look like work that was never
 *     scored, which is why a skill row states its scored count even when
 *     it has earned no chips.
 *  3. Nothing is averaged, and no count is presented as a shortfall. Only
 *     the top of each scale gets a chip, and a chip that would read zero
 *     is not rendered at all — the floors (adequate, expected, deliberate)
 *     are real outcomes, not deficiencies, and a row of zeros beside them
 *     would be a verdict this card has no standing to deliver.
 *
 * Two further facts sit beside the counts, both in plain words. A practice
 * question where the child was SHOWN the answer is "answer shown, not
 * assessed": never part of the finished count and never a mark, so "was
 * shown the answer" stays different from "never tried". And where the app
 * said how a piece of work came in (typed, said aloud, drawn), the row says
 * so; work without that simply carries no label.
 */
import { useTranslation } from 'react-i18next'
import { CheckCircle2, Sparkles } from 'lucide-react'

import type { WorkLedger as WorkLedgerData, WorkLedgerSkill } from '../types'
import { INPUT_MODES } from '../utils/inputMode'

/** A small count chip. Muted when zero, so a zero reads as "none of this"
 *  rather than as a result worth looking at. */
function Count({ n, label }: { n: number; label: string }) {
  return (
    <span
      className={`inline-flex items-baseline gap-1 rounded-lg px-2 py-0.5 text-xs ${
        n > 0 ? 'bg-sage-50 text-sage-800' : 'bg-gray-50 text-gray-400'
      }`}
    >
      <span className="font-semibold tabular-nums">{n}</span>
      <span>{label}</span>
    </span>
  )
}

function SkillRow({ skill }: { skill: WorkLedgerSkill }) {
  const { t } = useTranslation()
  const unscored = skill.completed - skill.scored
  // Only the top of each scale gets a chip — the floors (adequate,
  // expected, deliberate) are real, honest outcomes and putting them on
  // screen as chips would read as marks against the work. But that means
  // a skill scored entirely at the floor produces no chips at all, so the
  // meta line below has to say the work WAS scored. Otherwise honestly
  // scored ordinary work renders identically to work Bede never judged,
  // which inverts this card's own rule that a blank must stay
  // distinguishable from a low mark.
  const standouts =
    skill.quality.exemplary +
    skill.distinction.noteworthy +
    skill.distinction.original +
    skill.speed.brisk

  const answersShown = skill.answers_shown ?? 0
  // Only the modes that occurred, in a fixed order. Nothing here is a mark.
  const modes = INPUT_MODES.filter((mode) => (skill.input_modes?.[mode] ?? 0) > 0)

  return (
    <li className="border-t border-gray-100 py-3 first:border-t-0">
      <div className="flex items-baseline justify-between gap-3">
        <p className="text-xs font-semibold text-navy-700">{skill.label}</p>
        {skill.completed > 0 && (
          <span className="flex-shrink-0 text-xs text-gray-400 tabular-nums">
            {t('workLedger.completedCount', { count: skill.completed })}
          </span>
        )}
      </div>

      {/* A skill met only through shown answers has no finished work, so it
          gets no assistance chips: three zeros would read as a verdict. */}
      {skill.completed > 0 && (
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          <Count n={skill.unaided} label={t('workLedger.unaided')} />
          <Count n={skill.with_a_hint} label={t('workLedger.withAHint')} />
          <Count n={skill.with_help} label={t('workLedger.withHelp')} />
        </div>
      )}

      {modes.length > 0 && (
        <p className="mt-1.5 text-xs text-gray-500">
          {t('workLedger.answeredBy')}{' '}
          {modes
            .map((mode) => `${t(`workLedger.inputMode.${mode}`)} ${skill.input_modes?.[mode] ?? 0}`)
            .join(' · ')}
        </p>
      )}

      {answersShown > 0 && (
        <p className="mt-1.5 text-xs text-gray-500">
          {t('workLedger.answersShown', { count: answersShown })}
        </p>
      )}

      {standouts > 0 && (
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {skill.quality.exemplary > 0 && (
            <Count n={skill.quality.exemplary} label={t('workLedger.exemplary')} />
          )}
          {skill.distinction.noteworthy > 0 && (
            <Count n={skill.distinction.noteworthy} label={t('workLedger.noteworthy')} />
          )}
          {skill.distinction.original > 0 && (
            <Count n={skill.distinction.original} label={t('workLedger.original')} />
          )}
          {skill.speed.brisk > 0 && (
            <Count n={skill.speed.brisk} label={t('workLedger.brisk')} />
          )}
        </div>
      )}

      <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-gray-400">
        {skill.last_worked && (
          <span>
            {t('workLedger.lastWorked', {
              date: new Date(skill.last_worked).toLocaleDateString(),
            })}
          </span>
        )}
        {/* Both halves are stated. Scored work is never rendered as a zero
            mark, and unscored work is never left to look like a low one —
            a blank has to stay visibly different from a floor score, in
            both directions. */}
        {skill.scored > 0 && <span>{t('workLedger.scoredCount', { count: skill.scored })}</span>}
        {unscored > 0 && <span>{t('workLedger.notYetScored', { count: unscored })}</span>}
      </div>
    </li>
  )
}

/**
 * The initiative panel. Counts only — no badge, no threshold, no verdict.
 * Whether a child is a "learning entrepreneur" is not a call this software
 * makes; it counts the evidence and the parent reads it.
 *
 * THIS PANEL ONLY EVER REPORTS A PRESENCE, NEVER AN ABSENCE, and that is
 * why it is gated on the counts rather than on `scored_activities`. Gating
 * on "was anything scored" let a student whose work was scored honestly at
 * the floor of every scale (adequate / expected / deliberate — each a real
 * outcome, none of them a deficiency) render as "Signs of initiative:
 * 0 exemplary, 0 beyond the task, 0 brisk". Three zeros under that heading
 * IS a verdict on the child, and a caveat underneath does not undo it. So
 * the panel appears only when there is something to report, and within it
 * only the non-zero counts render — the same rule the skill rows follow.
 */
function InitiativePanel({ ledger }: { ledger: WorkLedgerData }) {
  const { t } = useTranslation()
  const s = ledger.initiative
  if (s.exemplary + s.beyond_the_task + s.brisk === 0) return null

  return (
    <div className="mt-4 rounded-xl border border-navy-100 bg-navy-50/60 p-4">
      <div className="mb-2 flex items-center gap-1.5">
        <Sparkles size={14} className="flex-shrink-0 text-navy-500" />
        <h3 className="text-xs font-semibold text-navy-800">{t('workLedger.initiativeTitle')}</h3>
      </div>
      <div className="flex flex-wrap gap-1.5">
        {s.exemplary > 0 && <Count n={s.exemplary} label={t('workLedger.exemplary')} />}
        {s.beyond_the_task > 0 && (
          <Count n={s.beyond_the_task} label={t('workLedger.beyondTheTask')} />
        )}
        {s.brisk > 0 && <Count n={s.brisk} label={t('workLedger.brisk')} />}
      </div>
      {s.standout_skills.length > 0 && (
        <p className="mt-2 text-xs text-gray-600">
          {t('workLedger.standoutIn', {
            skills: s.standout_skills.map((k) => k.label).join(', '),
          })}
        </p>
      )}
      <p className="mt-2 text-xs text-gray-500">{t('workLedger.initiativeCaveat')}</p>
    </div>
  )
}

export default function WorkLedger({
  ledger,
  loading,
  studentName,
}: {
  ledger: WorkLedgerData | null
  loading: boolean
  studentName: string
}) {
  const { t } = useTranslation()
  if (loading) return null

  if (!ledger || (ledger.total === 0 && !(ledger.answers_shown ?? 0))) {
    return (
      <div className="bg-white rounded-2xl border border-sage-100 shadow-sm p-6">
        <h2 className="text-sm font-semibold text-gray-700 mb-1.5">{t('workLedger.title')}</h2>
        <p className="text-xs text-gray-500">{t('workLedger.noData', { name: studentName })}</p>
      </div>
    )
  }

  return (
    <div className="bg-white rounded-2xl border border-sage-100 shadow-sm p-6">
      <div className="mb-1 flex items-center justify-between gap-3">
        <h2 className="flex items-center gap-1.5 text-sm font-semibold text-gray-700">
          <CheckCircle2 size={15} className="flex-shrink-0 text-sage-600" />
          {t('workLedger.title')}
        </h2>
        <span className="flex-shrink-0 text-xs text-gray-400 tabular-nums">
          {t('workLedger.totalCompleted', { count: ledger.total })}
          {(ledger.answers_shown ?? 0) > 0 &&
            ` · ${t('workLedger.totalAnswersShown', { count: ledger.answers_shown ?? 0 })}`}
        </span>
      </div>
      <p className="mb-2 text-xs text-gray-500">
        {t('workLedger.subtitle', { name: studentName, days: ledger.since_days })}
      </p>

      {/* Collapsed by default: a parent who wants to know what "took it
          further" means shouldn't have to leave the page for it, but the
          card shouldn't carry a permanent block of definitions either.
          These are the same criteria Bede works from — see
          _WORK_SCORING_NOTE in services/ai_service.py. */}
      <details className="mb-3 group">
        <summary className="cursor-pointer text-xs text-navy-600 hover:text-navy-700 marker:text-navy-300">
          {t('workLedger.legendToggle')}
        </summary>
        <dl className="mt-2 space-y-1.5 rounded-xl bg-gray-50 px-3 py-2.5 text-xs">
          {(['onTheirOwn', 'oneToShow', 'tookItFurther', 'theirOwnIdea', 'cameEasily', 'answerShown', 'answeredBy'] as const).map(
            (key) => (
              <div key={key} className="flex flex-wrap gap-x-1.5">
                <dt className="font-semibold text-gray-700">{t(`workLedger.legend.${key}.term`)}</dt>
                <dd className="m-0 flex-1 text-gray-500">{t(`workLedger.legend.${key}.means`)}</dd>
              </div>
            )
          )}
          <p className="pt-1 text-gray-500">{t('workLedger.legend.blank')}</p>
        </dl>
      </details>

      <ul className="mb-1">
        {ledger.skills.map((skill) => (
          <SkillRow key={`${skill.subject_area}:${skill.skill_id}`} skill={skill} />
        ))}
      </ul>

      <InitiativePanel ledger={ledger} />
    </div>
  )
}
