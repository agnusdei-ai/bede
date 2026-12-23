import { useTranslation } from 'react-i18next'
import type { InstrumentKeyboard } from '../services/instrumentPracticeTypes'

/**
 * One octave of white keys, C to B, with the black keys drawn between them.
 *
 * Two uses, one component. With `marked`, it is a picture: one white key is
 * marked (by the server's index; it computes nothing) by a fill, a heavier
 * outline and a dot, so colour is never the only sign, and its accessible name
 * says a key is marked and never which one. With `keyboard`, it is the
 * playable keyboard of Instrument Practice: every key is a real button the
 * student taps (no dragging, no timing is read from a press), a key the server
 * lights is marked the same three ways, and a key's name is the key itself
 * ("C", "C sharp or D flat"), never anything about the phrase.
 */
const KEY_WIDTH = 28
const WHITE_KEYS = 7
/** A black key sits on the line after these white keys (C, D, F, G, A). */
const BLACK_AFTER = [0, 1, 3, 4, 5]

interface PlayableProps {
  keyboard: InstrumentKeyboard
  /** Key ids to mark: the key to play next, or the keys of a shown answer. */
  lit?: string[]
  onPress: (id: string) => void
  disabled?: boolean
}

export default function MusicKeyboard(props: { marked: number } | PlayableProps) {
  if ('keyboard' in props) return <PlayableKeyboard {...props} />
  return <KeyboardPicture marked={props.marked} />
}

function KeyboardPicture({ marked }: { marked: number }) {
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

function PlayableKeyboard({ keyboard, lit = [], onPress, disabled }: PlayableProps) {
  const { t } = useTranslation()
  const whites = keyboard.keys.filter((k) => !k.black)
  const blacks = keyboard.keys.filter((k) => k.black)
  const slot = 100 / whites.length
  return (
    <div
      role="group" aria-label={t('instrumentPractice.keyboard')}
      className="relative h-44 w-full max-w-md select-none" data-testid="instrument-keyboard"
    >
      <div className="flex h-full w-full">
        {whites.map((key) => {
          const marked = lit.includes(key.id)
          return (
            <button
              key={key.id} type="button" disabled={disabled} onClick={() => onPress(key.id)}
              data-key={key.id} data-lit={marked ? '' : undefined}
              aria-label={marked ? `${key.words}, ${t('instrumentPractice.nextKey')}` : key.words}
              className={`relative flex min-h-14 min-w-0 flex-1 flex-col items-center justify-end gap-1 border pb-2 text-base font-semibold text-navy-800 ${
                marked ? 'border-4 border-sage-700 bg-sage-100' : 'border-navy-800 bg-white'
              }`}
            >
              {marked && <span aria-hidden="true" className="h-3 w-3 rounded-full bg-navy-800" />}
              <span aria-hidden="true">{keyboard.labels === 'all' || key.label === 'C' ? key.label : ' '}</span>
            </button>
          )
        })}
      </div>
      {blacks.map((key) => {
        // Between the white key whose letter it is named for and the next one.
        const left = (whites.findIndex((w) => w.id[0] === key.id[0]) + 1) * slot
        const marked = lit.includes(key.id)
        return (
          <button
            key={key.id} type="button" disabled={disabled} onClick={() => onPress(key.id)}
            data-key={key.id} data-lit={marked ? '' : undefined}
            aria-label={marked ? `${key.words}, ${t('instrumentPractice.nextKey')}` : key.words}
            style={{ left: `${left}%`, width: `${slot * 0.62}%`, transform: 'translateX(-50%)' }}
            className={`absolute top-0 z-10 flex h-[62%] min-w-11 items-end justify-center rounded-b border-2 pb-1 ${
              marked ? 'border-sage-500 bg-sage-700' : 'border-navy-900 bg-navy-900'
            }`}
          >
            {marked && <span aria-hidden="true" className="h-3 w-3 rounded-full bg-white" />}
          </button>
        )
      })}
    </div>
  )
}
