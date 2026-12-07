/**
 * The passage with each word marked as the check found it, for grown-ups
 * (docs/DECISIONS.md entry 56). Only the passage's own words are drawn: an
 * added word is a mark with no word, and a swapped word shows the passage's
 * word, never what the child said, because the attempt is never kept.
 */
import { useTranslation } from 'react-i18next'
import type { TraceMark } from '../services/api'

export default function RecitationMarks({ lines }: { lines: TraceMark[][] }) {
  const { t } = useTranslation()
  return (
    <div className="font-serif text-sm leading-relaxed text-gray-800" data-testid="recitation-marks">
      {lines.map((line, li) => (
        <p key={li}>
          {line.map((m, wi) => {
            if (m.s === 'added') {
              return (
                <span key={wi} className="mx-0.5 rounded bg-gold-100 px-1 text-xs text-gold-800" data-mark="added">
                  +<span className="sr-only"> {t('masteryTrace.markAdded')}</span>
                </span>
              )
            }
            const style = m.s === 'missed'
              ? 'text-madder-700 underline decoration-dotted decoration-2'
              : m.s === 'swapped' ? 'text-navy-700 underline decoration-wavy' : ''
            return (
              <span key={wi} data-mark={m.s}>
                <span className={style}>{m.w}</span>
                {m.s === 'missed' && <span className="sr-only"> ({t('masteryTrace.markMissed')})</span>}
                {m.s === 'swapped' && <span className="sr-only"> ({t('masteryTrace.markSwapped')})</span>}
                {' '}
              </span>
            )
          })}
        </p>
      ))}
    </div>
  )
}
