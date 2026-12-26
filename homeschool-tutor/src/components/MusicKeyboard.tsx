import { useTranslation } from 'react-i18next'

/**
 * One octave of white keys, C to B, with the black keys drawn between them
 * and one white key marked. Drawn from the server's `marked` index; it
 * computes nothing. The marked key is shown by a fill, a heavier outline and a
 * dot, so colour is never the only sign. Its accessible name says a key is
 * marked and never which one.
 */
const KEY_WIDTH = 28
const WHITE_KEYS = 7
/** A black key sits on the line after these white keys (C, D, F, G, A). */
const BLACK_AFTER = [0, 1, 3, 4, 5]

export default function MusicKeyboard({ marked }: { marked: number }) {
  const { t } = useTranslation()
  const width = KEY_WIDTH * WHITE_KEYS
  return (
    <svg
      role="img" aria-label={t('musicPractice.figure.keyboard')}
      viewBox={`-2 -2 ${width + 4} 96`} className="h-auto w-full max-w-sm"
      data-testid="music-keyboard"
    >
      {Array.from({ length: WHITE_KEYS }, (_, i) => (
        <g key={i}>
          <rect
            x={i * KEY_WIDTH} y={0} width={KEY_WIDTH} height={92}
            fill={i === marked ? '#cfe3cf' : '#ffffff'}
            stroke="#1f2937" strokeWidth={i === marked ? 3 : 1}
            data-marked={i === marked ? '' : undefined}
          />
          {i === marked && <circle cx={i * KEY_WIDTH + KEY_WIDTH / 2} cy={78} r={6} fill="#1f2937" />}
        </g>
      ))}
      {BLACK_AFTER.map((i) => (
        <rect
          key={i} x={(i + 1) * KEY_WIDTH - 8} y={0} width={16} height={56} rx={2}
          fill="#1f2937"
        />
      ))}
    </svg>
  )
}
