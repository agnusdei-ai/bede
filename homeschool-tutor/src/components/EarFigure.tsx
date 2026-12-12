import { useTranslation } from 'react-i18next'
import type { EarFigure as Figure } from '../services/earTrainingTypes'
import MusicStaff from './MusicStaff'

/**
 * The written version of an Ear Training question: a few notes on a treble
 * staff, or the shapes of notes of different lengths. Drawn from the
 * server's geometry (a position is steps above the staff's bottom line;
 * every line and every space is one step) and nothing else; it decides
 * nothing. Its accessible name says how many notes are drawn and never which
 * letters, which is higher, or which lasts longer.
 */
const LINE_GAP = 10
const STEP = LINE_GAP / 2
const INK = '#1f2937'
const BOTTOM = 80
const NOTE_SPACING = 40

function NotesStaff({ positions }: { positions: number[] }) {
  const { t } = useTranslation()
  const width = Math.max(200, 70 + positions.length * NOTE_SPACING)
  return (
    <svg
      role="img" aria-label={t('earTraining.figure.notes', { count: positions.length })}
      viewBox={`0 0 ${width} 120`} className="h-auto w-full" style={{ maxWidth: `${width * 1.5}px` }}
      data-testid="ear-staff"
    >
      {[0, 2, 4, 6, 8].map((p) => (
        <line key={p} x1={8} y1={BOTTOM - p * STEP} x2={width - 8} y2={BOTTOM - p * STEP} stroke={INK} strokeWidth={1.2} />
      ))}
      <text
        x={14} y={76} fontSize={52} fill={INK} aria-hidden="true"
        fontFamily="'Noto Music', 'Bravura', 'Apple Symbols', 'Segoe UI Symbol', serif"
      >
        {'\u{1D11E}'}
      </text>
      {positions.map((position, i) => {
        const x = 70 + i * NOTE_SPACING
        const y = BOTTOM - position * STEP
        // A ledger line for every even position the note reaches beyond the staff.
        const ledgers = [-4, -2, 10, 12].filter((q) => (q < 0 ? position <= q : position >= q))
        return (
          <g key={i} data-note="">
            {ledgers.map((q) => (
              <line key={q} x1={x - 11} y1={BOTTOM - q * STEP} x2={x + 11} y2={BOTTOM - q * STEP} stroke={INK} strokeWidth={1.4} />
            ))}
            <ellipse cx={x} cy={y} rx={6.5} ry={4.6} transform={`rotate(-20 ${x} ${y})`} fill={INK} stroke={INK} strokeWidth={1.6} />
            <line x1={x + 6} y1={y} x2={x + 6} y2={y - 30} stroke={INK} strokeWidth={1.6} />
          </g>
        )
      })}
    </svg>
  )
}

export default function EarFigure({ figure }: { figure: Figure }) {
  return figure.type === 'rhythm'
    ? <MusicStaff figure={{ type: 'rhythm', time: null, items: figure.items }} />
    : <NotesStaff positions={figure.positions} />
}
