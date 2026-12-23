import { useTranslation } from 'react-i18next'
import type { InstrumentFigure } from '../services/instrumentPracticeTypes'
import type { MusicFigure, NoteValue, RhythmItem } from '../services/musicPracticeTypes'

/**
 * The staff and the rhythm line, drawn as inline SVG from what the server
 * sends. The client decides nothing about the answer: a note's `position` is
 * a number of steps above the clef's bottom line (every line and every space
 * is one step), and a rhythm item is a note or rest of one value. Ledger
 * lines are drawn for any note that reaches them.
 *
 * The accessible name says what is drawn ("one note on the treble staff",
 * "a bar of 4/4 with 4 symbols") and never which letter, how many beats or
 * whether a bar is full. Everything scales with its box (viewBox), so a
 * larger text size never overflows sideways.
 */

const LINE_GAP = 10           // one line to the next
const STEP = LINE_GAP / 2     // one step: a line to the space beside it
const INK = '#1f2937'

function stepY(bottomLineY: number, position: number): number {
  return bottomLineY - position * STEP
}

function Notehead({ x, y, open }: { x: number; y: number; open: boolean }) {
  return (
    <ellipse
      cx={x} cy={y} rx={6.5} ry={4.6} transform={`rotate(-20 ${x} ${y})`}
      fill={open ? '#ffffff' : INK} stroke={INK} strokeWidth={1.6}
    />
  )
}

/** One note drawn on a line at (x, y) with its stem, flags and dot. */
function NoteShape({ x, y, value, stemUp = true }: { x: number; y: number; value: NoteValue; stemUp?: boolean }) {
  const open = value === 'whole' || value === 'half' || value === 'dotted_half'
  const dotted = value.startsWith('dotted')
  const stem = value !== 'whole'
  const flags = value === 'eighth' ? 1 : value === 'sixteenth' ? 2 : 0
  const stemX = stemUp ? x + 6 : x - 6
  const stemEnd = stemUp ? y - 30 : y + 30
  return (
    <g>
      <Notehead x={x} y={y} open={open} />
      {stem && <line x1={stemX} y1={y} x2={stemX} y2={stemEnd} stroke={INK} strokeWidth={1.6} />}
      {Array.from({ length: flags }, (_, i) => (
        <path
          key={i}
          d={`M ${stemX} ${stemEnd + i * 6} q 9 5 6 14`}
          fill="none" stroke={INK} strokeWidth={1.8}
        />
      ))}
      {dotted && <circle cx={x + 13} cy={y - 1} r={1.8} fill={INK} />}
    </g>
  )
}

function RestShape({ x, y, value }: { x: number; y: number; value: NoteValue }) {
  // y is the middle line of a one-line rhythm staff.
  if (value === 'whole') return <rect x={x - 7} y={y - 5} width={14} height={5} fill={INK} />
  if (value === 'half') return <rect x={x - 7} y={y} width={14} height={5} fill={INK} />
  if (value === 'quarter') {
    return <path d={`M ${x - 3} ${y - 14} l 7 8 l -7 7 l 7 8`} fill="none" stroke={INK} strokeWidth={2.4} strokeLinecap="round" strokeLinejoin="round" />
  }
  return (
    <g>
      <circle cx={x - 2} cy={y - 6} r={2.6} fill={INK} />
      <path d={`M ${x - 2} ${y - 6} l 6 -2 l -8 20`} fill="none" stroke={INK} strokeWidth={1.8} strokeLinecap="round" />
    </g>
  )
}

const SPACING = 38
const LEFT = 44

function RhythmLine({ time, items }: { time: string | null; items: RhythmItem[] }) {
  const { t } = useTranslation()
  const width = LEFT + items.length * SPACING + 22
  const mid = 50
  const gap = items.some((i) => i.missing)
  const shown = items.filter((i) => !i.missing).length
  const label = time
    ? t('musicPractice.figure.rhythmBar', { time, count: shown })
    : t('musicPractice.figure.rhythm', { count: shown })
  const [top, bottom] = time ? time.split('/') : ['', '']
  return (
    <svg
      role="img" aria-label={gap ? `${label} ${t('musicPractice.figure.rhythmGap')}` : label}
      viewBox={`0 0 ${width} 100`} className="h-auto w-full" style={{ maxWidth: `${Math.max(width, 120) * 1.8}px` }}
      data-testid="music-rhythm"
    >
      <line x1={4} y1={mid} x2={width - 4} y2={mid} stroke={INK} strokeWidth={1.4} />
      <line x1={4} y1={mid - 18} x2={4} y2={mid + 18} stroke={INK} strokeWidth={1.4} />
      <line x1={width - 4} y1={mid - 18} x2={width - 4} y2={mid + 18} stroke={INK} strokeWidth={1.4} />
      {time && (
        <g fontFamily="serif" fontWeight={700} fontSize={22} fill={INK} textAnchor="middle">
          <text x={24} y={mid - 2}>{top}</text>
          <text x={24} y={mid + 20}>{bottom}</text>
        </g>
      )}
      {items.map((item, index) => {
        const x = LEFT + index * SPACING + SPACING / 2
        if (item.missing) {
          return (
            <g key={index} data-missing="">
              <rect x={x - 14} y={mid - 30} width={28} height={60} rx={6} fill="none" stroke={INK} strokeWidth={2} strokeDasharray="5 4" />
              <text x={x} y={mid + 8} textAnchor="middle" fontSize={24} fill={INK} fontWeight={700}>?</text>
            </g>
          )
        }
        return item.rest
          ? <RestShape key={index} x={x} y={mid} value={item.value} />
          : <NoteShape key={index} x={x} y={mid} value={item.value} />
      })}
    </svg>
  )
}

function Staff({ clef, position }: { clef: 'treble' | 'bass'; position: number }) {
  const { t } = useTranslation()
  const bottomLine = 80
  const lines = [0, 2, 4, 6, 8]
  const y = stepY(bottomLine, position)
  // Ledger lines: every even position beyond the staff the note reaches.
  const ledgers = [-4, -2, 10, 12].filter((q) => (q < 0 ? position <= q : position >= q))
  const clefName = t(`musicPractice.clef.${clef}`)
  return (
    <figure className="flex w-full flex-col items-center gap-1">
      <svg
        role="img" aria-label={t('musicPractice.figure.staff', { clef: clefName.toLowerCase() })}
        viewBox="0 0 200 120" className="h-auto w-full max-w-xs" data-testid="music-staff"
      >
        {lines.map((p) => (
          <line key={p} x1={8} y1={stepY(bottomLine, p)} x2={192} y2={stepY(bottomLine, p)} stroke={INK} strokeWidth={1.2} />
        ))}
        <text
          x={14} y={clef === 'treble' ? 76 : 66} fontSize={clef === 'treble' ? 52 : 40} fill={INK}
          fontFamily="'Noto Music', 'Bravura', 'Apple Symbols', 'Segoe UI Symbol', serif" aria-hidden="true"
        >
          {clef === 'treble' ? '\u{1D11E}' : '\u{1D122}'}
        </text>
        {ledgers.map((q) => (
          <line key={q} x1={88} y1={stepY(bottomLine, q)} x2={112} y2={stepY(bottomLine, q)} stroke={INK} strokeWidth={1.4} />
        ))}
        <NoteShape x={100} y={y} value="whole" />
      </svg>
      <figcaption className="text-sm font-medium text-gray-600">{clefName}</figcaption>
    </figure>
  )
}

export default function MusicStaff({ figure }: { figure: Extract<MusicFigure, { type: 'rhythm' | 'staff' }> }) {
  return figure.type === 'rhythm'
    ? <RhythmLine time={figure.time} items={figure.items} />
    : <Staff clef={figure.clef} position={figure.position} />
}

// ── Instrument Practice: a phrase of notes on one staff ──────────────────────

/** Where each sharp or flat of a key signature sits, as steps above the
 * clef's bottom line, in the order they are written. */
const SIGNATURE_STEPS: Record<'treble' | 'bass', Record<'sharps' | 'flats', number[]>> = {
  treble: { sharps: [8, 5, 9, 6], flats: [4, 7, 3, 6] },
  bass: { sharps: [6, 3, 7, 4], flats: [2, 5, 1, 4] },
}
const SIGN_GLYPH = { '#': '\u266F', b: '\u266D', n: '\u266E' } as const
const NOTE_GAP = 34
const MUSIC_FONT = "'Noto Music', 'Bravura', 'Apple Symbols', 'Segoe UI Symbol', serif"

/**
 * A phrase: one clef, an optional key signature, and notes left to right,
 * each at a staff position with an optional sign beside it. Every note is
 * drawn the same length on purpose: the round asks which keys, never how
 * long. The accessible name says how many notes and which clef, never a
 * letter, a sign or a key.
 */
export function PhraseStaff({ figure }: { figure: Extract<InstrumentFigure, { type: 'phrase' }> }) {
  const { t } = useTranslation()
  const bottomLine = 80
  const clefName = t(`musicPractice.clef.${figure.clef}`)
  const signSteps = figure.signature ? SIGNATURE_STEPS[figure.clef][figure.signature.kind].slice(0, figure.signature.count) : []
  const signStart = 52
  const notesStart = signStart + signSteps.length * 11 + 14
  const width = notesStart + figure.notes.length * NOTE_GAP + 12
  const label = figure.signature
    ? t('instrumentPractice.figure.phraseSigned', {
      count: figure.notes.length, clef: clefName.toLowerCase(),
      signs: t(`instrumentPractice.figure.${figure.signature.kind}`, { count: figure.signature.count }),
    })
    : t('instrumentPractice.figure.phrase', { count: figure.notes.length, clef: clefName.toLowerCase() })
  return (
    <figure className="flex w-full flex-col items-center gap-1">
      <svg
        role="img" aria-label={label} viewBox={`0 0 ${width} 130`}
        className="h-auto w-full" style={{ maxWidth: `${Math.max(width, 160) * 1.7}px` }}
        data-testid="phrase-staff"
      >
        {[0, 2, 4, 6, 8].map((p) => (
          <line key={p} x1={6} y1={stepY(bottomLine, p) + 6} x2={width - 6} y2={stepY(bottomLine, p) + 6} stroke={INK} strokeWidth={1.2} />
        ))}
        <text
          x={12} y={figure.clef === 'treble' ? 82 : 72} fontSize={figure.clef === 'treble' ? 52 : 40} fill={INK}
          fontFamily={MUSIC_FONT} aria-hidden="true"
        >
          {figure.clef === 'treble' ? '\u{1D11E}' : '\u{1D122}'}
        </text>
        {signSteps.map((step, i) => (
          <text
            key={i} x={signStart + i * 11} y={stepY(bottomLine, step) + 12} fontSize={22} fill={INK}
            fontFamily={MUSIC_FONT} aria-hidden="true" data-signature=""
          >
            {SIGN_GLYPH[figure.signature?.kind === 'flats' ? 'b' : '#']}
          </text>
        ))}
        {figure.notes.map((note, i) => {
          const x = notesStart + i * NOTE_GAP + NOTE_GAP / 2
          const y = stepY(bottomLine, note.position) + 6
          const ledgers = [-4, -2, 10, 12].filter((q) => (q < 0 ? note.position <= q : note.position >= q))
          return (
            <g key={i} data-note="">
              {ledgers.map((q) => (
                <line key={q} x1={x - 11} y1={stepY(bottomLine, q) + 6} x2={x + 11} y2={stepY(bottomLine, q) + 6} stroke={INK} strokeWidth={1.4} />
              ))}
              {note.sign && (
                <text x={x - 20} y={y + 6} fontSize={20} fill={INK} fontFamily={MUSIC_FONT} aria-hidden="true" data-sign={note.sign}>
                  {SIGN_GLYPH[note.sign]}
                </text>
              )}
              <NoteShape x={x} y={y} value="quarter" stemUp={note.position < 6} />
            </g>
          )
        })}
      </svg>
      <figcaption className="text-sm font-medium text-gray-600">{clefName}</figcaption>
    </figure>
  )
}
