/**
 * One recitation observation, for grown-ups (docs/DECISIONS.md entry 56): the
 * passage with its marks, the counts, the aids, the mode, and a proposed level
 * labelled as a proposal. Nothing here counts toward mastery in phase 1, and
 * no child screen shows it.
 */
import { useTranslation } from 'react-i18next'
import type { RecitationObservation } from '../services/api'
import RecitationMarks from './RecitationMarks'

export default function ObservationItem({ o }: { o: RecitationObservation }) {
  const { t } = useTranslation()
  return (
    <li className="rounded-xl border border-parchment-200 bg-white p-3" data-testid="observation">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="font-semibold text-navy-800">{o.title}</p>
        <p className="text-xs text-gray-500">
          {o.area === 'orators_studio' ? t('masteryTrace.areaOrators') : t('masteryTrace.areaShakespeare')}
        </p>
      </div>
      <p className="mt-1 text-sm text-gray-700">
        {t('masteryTrace.counts', { said: o.counts.said, missed: o.counts.missed, swapped: o.counts.swapped, added: o.counts.added })}
      </p>
      <p className="text-xs text-gray-600">
        {t(`masteryTrace.aid.${o.aid}`)} · {t(`masteryTrace.mode.${o.mode}`)}
        {o.lines_shown > 0 && <> · {t('masteryTrace.linesShown', { count: o.lines_shown })}</>}
      </p>
      <div className="mt-2 rounded-lg bg-parchment-50 p-2">
        <RecitationMarks lines={o.lines} />
      </div>
      {o.retention && (
        <p className="mt-1 text-xs text-gray-600">
          {t('masteryTrace.retention', { since: o.retention.since, said: o.retention.said, total: o.retention.total })}
        </p>
      )}
      <p className="mt-2 text-sm text-navy-700">
        {t('masteryTrace.proposal', { level: t(`masteryTrace.level.${o.proposed_level}`) })}
        {' · '}{t(`masteryTrace.recitationNext.${o.next_step}`)}
      </p>
      {o.mode === 'spoken' && <p className="mt-1 text-xs text-gray-500">{t('masteryTrace.transcriptionNote')}</p>}
    </li>
  )
}
