import { useTranslation } from 'react-i18next'
import type { MusicFigure as Figure } from '../services/musicPracticeTypes'
import MusicKeyboard from './MusicKeyboard'
import MusicStaff from './MusicStaff'

/** The picture a Music Practice question carries, or nothing. */
export default function MusicFigure({ figure }: { figure: Figure | null }) {
  const { t } = useTranslation()
  if (!figure) return null
  if (figure.type === 'keyboard') return <MusicKeyboard marked={figure.marked} />
  if (figure.type === 'sections') {
    return (
      <ol
        aria-label={t('musicPractice.figure.sections', { letters: figure.letters.join(', ') })}
        className="flex w-full flex-wrap items-center justify-center gap-2" data-testid="music-sections"
      >
        {figure.letters.map((letter, i) => (
          <li
            key={i} aria-hidden="true"
            className="flex h-14 min-w-14 items-center justify-center rounded-xl border-2 border-navy-300 bg-white px-3 text-2xl font-semibold text-navy-800"
          >
            {letter}
          </li>
        ))}
      </ol>
    )
  }
  return <MusicStaff figure={figure} />
}
