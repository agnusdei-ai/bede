import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { Volume2 } from 'lucide-react'
import type {
  HandwritingItem, HandwritingLesson, HandwritingPracticeTransport, HandwritingStroke,
} from '../services/k2HandwritingTypes'
import { canvasPoint } from './HandwritingCanvas'
import RoutineShell, { type RoutineStep } from './routine/RoutineShell'
import { PRACTICE_PRIMARY, PRACTICE_TARGET } from './practiceStyles'

/**
 * Letter Time: handwriting (letter formation) for K-2, Watch, Together, Your
 * turn (docs/K2_PRACTICE.md §5.2).
 *
 * Watch: an animated pen writes the letter stroke by stroke on handwriting
 * lines while Bede says how each stroke goes. Together: the child traces a
 * faint copy, with a numbered dot where each stroke starts and an arrow
 * showing which way it goes. Your turn: the copy hides, the child writes
 * alone, then shows the model over their own letter and compares.
 *
 * Nothing here checks, scores or judges the child's writing, and none of it
 * leaves the device: the ink is drawn on a canvas in this screen's memory and
 * is gone when the round closes. The only request after the lesson says the
 * round was finished. Every step can also be finished by taps alone ("I
 * traced it", "I wrote it", "Show me again"), so a child who cannot yet
 * control a finger or a stylus is never stuck.
 *
 * The letter shapes are the family's chosen style (Parent Setup), drawn by
 * the server's stroke data; this screen draws whatever it is sent. Sizes are
 * in rem, so the writing space grows with the text-size control.
 */

/** The instruction for one item. */
export function promptText(t: TFunction, item: HandwritingItem): string {
  return t(`k2Handwriting.prompt.${item.prompt.key}`, item.prompt.args)
}

/** How one stroke goes, in Bede's fixed words: where it starts, then each move. */
export function strokeText(t: TFunction, stroke: HandwritingStroke, first: boolean): string {
  const start = t(`k2Handwriting.start.${stroke.say.start}`)
  const moves = stroke.say.moves.map((m) => t(`k2Handwriting.move.${m}`)).join(t('k2Handwriting.then'))
  return t(first ? 'k2Handwriting.firstStroke' : 'k2Handwriting.nextStroke', { start, moves })
}

/** How the whole item is written, stroke by stroke, letter by letter. */
export function howToWrite(t: TFunction, item: HandwritingItem): string {
  const many = item.glyphs.length > 1
  return item.glyphs.map((g) => {
    const strokes = g.strokes.map((s, i) => strokeText(t, s, i === 0)).join(' ')
    return many ? `${t('k2Handwriting.glyphIntro', { letter: g.char })} ${strokes}` : strokes
  }).join(' ')
}

/** What Bede says while demonstrating the Watch step. */
export function watchText(t: TFunction, item: HandwritingItem): string {
  return `${t(`k2Handwriting.watch.${item.prompt.key}`, item.prompt.args)} ${howToWrite(t, item)}`
}

function prefersReducedMotion(): boolean {
  try {
    return typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  } catch {
    return false
  }
}

/** How long the pen takes per unit of path, and the pauses around it. */
const PEN_MS_PER_UNIT = 9
const PEN_MIN_MS = 450
const PEN_MAX_MS = 1600
const PEN_PAUSE_MS = 350
/** Wait before the pen starts, so Bede's line is heard first. */
const PEN_START_MS = 900
/** With reduced motion, "Show me again" shows the model this long. */
const PEEK_MS = 3500
/** The canvas draws at this many pixels per unit of the lesson. */
const INK_SCALE = 3
const INK_WIDTH = 6
const INK_COLOR = '#1c2438' // the brand's ink (navy-600)
/** The writing space is never taller than this, in rem. */
const SHEET_MAX_REM = 22

type Mode = 'watch' | 'trace' | 'write' | 'compare'

/**
 * The handwriting lines, the model, and (outside Watch) the child's writing
 * space. Exported for its own tests.
 */
export function LetterSheet({
  item, mode, playKey, label,
}: {
  item: HandwritingItem
  mode: Mode
  /** Bumped to play the pen again ("Show me again"). Watch plays on its own. */
  playKey: number
  label: string
}) {
  const { t } = useTranslation()
  const [vx, vy, vw, vh] = item.view
  const strokes = useMemo(
    () => item.glyphs.flatMap((g) => g.strokes.map((s, i) => ({ g, s, n: i + 1 }))),
    [item],
  )
  const pathRefs = useRef<(SVGPathElement | null)[]>([])
  const penRef = useRef<SVGCircleElement | null>(null)
  const [animating, setAnimating] = useState(false)
  const [peek, setPeek] = useState(false)
  const reduced = useRef(prefersReducedMotion())

  const shouldPlay = mode === 'watch' || playKey > 0
  useEffect(() => {
    if (!shouldPlay) return undefined
    const paths = pathRefs.current.slice(0, strokes.length)
    const canAnimate = !reduced.current && typeof requestAnimationFrame === 'function'
      && paths.every((p) => p && typeof p.getTotalLength === 'function')
    if (!canAnimate) {
      // Reduced motion, or a browser that cannot measure a path: the model
      // is shown whole, at once, and stays up a moment in Your turn.
      if (mode !== 'watch' && playKey > 0) {
        setPeek(true)
        const timer = setTimeout(() => setPeek(false), PEEK_MS)
        return () => clearTimeout(timer)
      }
      return undefined
    }
    const lengths = paths.map((p) => p!.getTotalLength())
    const durations = lengths.map((l) => Math.min(PEN_MAX_MS, Math.max(PEN_MIN_MS, l * PEN_MS_PER_UNIT)))
    for (const p of paths) {
      p!.style.strokeDasharray = '1 1'
      p!.style.strokeDashoffset = '1'
    }
    setAnimating(true)
    let raf = 0
    const begin = performance.now() + (mode === 'watch' ? PEN_START_MS : 250)
    const tick = (now: number) => {
      let elapsed = now - begin
      for (let i = 0; i < paths.length; i += 1) {
        const p = paths[i]!
        const share = Math.max(0, Math.min(1, elapsed / durations[i]))
        p.style.strokeDashoffset = String(1 - share)
        if (share > 0 && share < 1 && penRef.current) {
          // The point is in the stroke's own glyph space; the glyph is drawn
          // at translate(g.x 0), and the pen dot is not, so add the offset or
          // the dot travels over the first letter of a grade 1 or 2 item.
          const at = p.getPointAtLength(share * lengths[i])
          penRef.current.setAttribute('cx', String(at.x + strokes[i].g.x))
          penRef.current.setAttribute('cy', String(at.y))
          penRef.current.style.opacity = '1'
        }
        elapsed -= durations[i] + PEN_PAUSE_MS
      }
      if (elapsed < 0) {
        raf = requestAnimationFrame(tick)
      } else {
        for (const p of paths) { p!.style.strokeDasharray = ''; p!.style.strokeDashoffset = '' }
        if (penRef.current) penRef.current.style.opacity = '0'
        setAnimating(false)
      }
    }
    raf = requestAnimationFrame(tick)
    return () => {
      cancelAnimationFrame(raf)
      for (const p of paths) if (p) { p.style.strokeDasharray = ''; p.style.strokeDashoffset = '' }
      setAnimating(false)
    }
  }, [shouldPlay, playKey, mode, strokes])

  // The model on top: always in Watch, while the pen plays, and when the
  // child compares. In Your turn it is hidden until they ask for it.
  const modelShown = mode === 'watch' || mode === 'compare' || animating || peek
  const guides = mode === 'trace'

  // The child's writing space: a canvas in this screen's memory only.
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const drawing = useRef(false)
  const pen = (e: ReactPointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current!
    return canvasPoint(e.clientX, e.clientY, canvas.getBoundingClientRect(), { width: canvas.width, height: canvas.height })
  }
  const context = () => {
    const ctx = canvasRef.current?.getContext?.('2d') ?? null
    if (ctx) {
      ctx.lineWidth = INK_WIDTH * INK_SCALE
      ctx.lineCap = 'round'
      ctx.lineJoin = 'round'
      ctx.strokeStyle = INK_COLOR
    }
    return ctx
  }
  const down = (e: ReactPointerEvent<HTMLCanvasElement>) => {
    e.preventDefault()
    try { e.currentTarget.setPointerCapture(e.pointerId) } catch { /* not every browser */ }
    drawing.current = true
    const ctx = context()
    const p = pen(e)
    ctx?.beginPath()
    ctx?.moveTo(p.x, p.y)
    ctx?.lineTo(p.x + 0.01, p.y)
    ctx?.stroke()
  }
  const move = (e: ReactPointerEvent<HTMLCanvasElement>) => {
    if (!drawing.current) return
    const ctx = context()
    const p = pen(e)
    ctx?.lineTo(p.x, p.y)
    ctx?.stroke()
  }
  const up = () => { drawing.current = false }

  const ink = mode !== 'watch'
  const aspect = vw / vh
  return (
    <div
      className="relative"
      data-testid="letter-sheet"
      style={{ width: `min(100%, ${(SHEET_MAX_REM * aspect).toFixed(3)}rem)`, aspectRatio: `${vw} / ${vh}` }}
    >
      <svg
        viewBox={`${vx} ${vy} ${vw} ${vh}`} preserveAspectRatio="none" aria-hidden="true"
        className="absolute inset-0 h-full w-full rounded-2xl border-2 border-sage-200 bg-white"
      >
        <line x1={vx} x2={vx + vw} y1={0} y2={0} className="stroke-navy-300" strokeWidth={1.5} />
        <line x1={vx} x2={vx + vw} y1={50} y2={50} className="stroke-navy-200" strokeWidth={1.5} strokeDasharray="6 6" />
        <line x1={vx} x2={vx + vw} y1={100} y2={100} className="stroke-navy-500" strokeWidth={2} />
        <line x1={vx} x2={vx + vw} y1={150} y2={150} className="stroke-navy-100" strokeWidth={1.5} strokeDasharray="2 6" />
        {guides && strokes.map(({ g, s }, i) => (
          <path key={i} d={s.d} transform={`translate(${g.x} 0)`} fill="none"
            className="stroke-sage-100" strokeWidth={15} strokeLinecap="round" strokeLinejoin="round" />
        ))}
        {guides && strokes.map(({ g, s, n }, i) => {
          const [sx, sy] = s.start
          const [hx, hy] = s.heading
          const ax = sx + hx * 16
          const ay = sy + hy * 16
          // A small arrowhead a little way along the direction of travel.
          const px = -hy * 5
          const py = hx * 5
          return (
            <g key={`start-${i}`} transform={`translate(${g.x} 0)`} data-start={n}>
              <path d={`M ${sx} ${sy} L ${ax} ${ay}`} className="stroke-sage-500" strokeWidth={2.5} strokeLinecap="round" />
              <path d={`M ${ax + hx * 6} ${ay + hy * 6} L ${ax + px} ${ay + py} L ${ax - px} ${ay - py} Z`} className="fill-sage-500" />
              <circle cx={sx} cy={sy} r={7.5} className="fill-sage-500" />
              <text x={sx} y={sy + 3.6} textAnchor="middle" fontSize={10} fontWeight={700} className="fill-white">{n}</text>
            </g>
          )
        })}
      </svg>
      {ink && (
        <canvas
          ref={canvasRef}
          width={Math.round(vw * INK_SCALE)} height={Math.round(vh * INK_SCALE)}
          role="img" aria-label={t('k2Handwriting.writingSpace')}
          data-testid="letter-ink"
          className="absolute inset-0 h-full w-full touch-none"
          onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onPointerLeave={up}
        />
      )}
      <svg
        viewBox={`${vx} ${vy} ${vw} ${vh}`} preserveAspectRatio="none"
        role="img" aria-label={label}
        data-testid="letter-model" data-shown={modelShown ? '' : undefined}
        className={`pointer-events-none absolute inset-0 h-full w-full ${modelShown ? '' : 'invisible'}`}
      >
        {strokes.map(({ g, s }, i) => (
          <path
            key={i} ref={(el) => { pathRefs.current[i] = el }}
            d={s.d} transform={`translate(${g.x} 0)`} pathLength={1} fill="none"
            className={mode === 'compare' && !animating ? 'stroke-madder-500' : 'stroke-navy-600'}
            strokeOpacity={mode === 'compare' && !animating ? 0.7 : 1}
            strokeWidth={INK_WIDTH} strokeLinecap="round" strokeLinejoin="round"
          />
        ))}
        <circle ref={penRef} r={5} className="fill-gold-500" style={{ opacity: 0 }} />
      </svg>
    </div>
  )
}

export default function K2HandwritingPractice({
  onClose, onSpeak, canSpeak, transport,
}: {
  onClose: () => void
  /** Reads a line aloud in Bede's voice. Every instruction is also shown. */
  onSpeak?: (text: string) => void
  /** Whether the round can be spoken (false with Bede's voice off, null while
   * still checking). No Letter Time step works only by ear, so this changes
   * nothing but the lesson id. */
  canSpeak?: boolean | null
  transport: HandwritingPracticeTransport
}) {
  const { t } = useTranslation()
  const [lesson, setLesson] = useState<HandwritingLesson | null>(null)
  const [failed, setFailed] = useState(false)
  const [step, setStep] = useState<RoutineStep>('watch')
  const [index, setIndex] = useState(0)
  const [revealed, setRevealed] = useState(false)
  const [done, setDone] = useState(false)
  const [playKey, setPlayKey] = useState(0)
  // Bumped to give the child a fresh writing space (a new item, or "Clear").
  const [sheetKey, setSheetKey] = useState(0)
  const loadId = useRef(0)
  const finished = useRef<string | null>(null)
  const transportRef = useRef(transport)
  transportRef.current = transport
  const speakRef = useRef(onSpeak)
  speakRef.current = onSpeak

  // No Letter Time step works only by ear, so whether the device can speak
  // changes nothing but the lesson id. It is read when a lesson is fetched
  // and is deliberately NOT a dependency of `load`: the voice check settling
  // (null to false) must never fetch a new lesson over the one on screen.
  const audioRef = useRef(true)
  audioRef.current = canSpeak === undefined ? !!onSpeak : canSpeak !== false
  const load = useCallback(() => {
    const mine = ++loadId.current
    setLesson(null); setFailed(false); setStep('watch'); setIndex(0); setDone(false); setRevealed(false)
    setPlayKey(0); setSheetKey((k) => k + 1)
    transportRef.current.load(audioRef.current)
      .then((l) => { if (mine === loadId.current) setLesson(l) })
      .catch(() => { if (mine === loadId.current) setFailed(true) })
  }, [])
  useEffect(() => { load(); return () => { loadId.current += 1 } }, [load])

  const item: HandwritingItem | null = !lesson || done ? null
    : step === 'watch' ? lesson.watch
      : step === 'together' ? lesson.together[index] : lesson.your_turn[index]
  const watching = step === 'watch'
  const line = !item ? '' : watching ? watchText(t, item)
    : step === 'together' ? `${promptText(t, item)} ${t('k2Handwriting.traceHint')}` : promptText(t, item)
  const howLine = item ? howToWrite(t, item) : ''

  // Keyed on the item as well as the words: two items can share a line.
  useEffect(() => { if (line) speakRef.current?.(line) }, [line, step, index, lesson])

  const showAgain = () => {
    speakRef.current?.(howLine)
    setPlayKey((k) => k + 1)
  }
  const clear = () => setSheetKey((k) => k + 1)

  const finishRound = (l: HandwritingLesson) => {
    if (finished.current === l.lesson_id) return
    finished.current = l.lesson_id
    // Says only that the round was finished; one quiet retry, and a failure
    // never stops the child (nothing about their writing depends on it).
    transportRef.current.finish(l.lesson_id, l.your_turn.length)
      .catch(() => transportRef.current.finish(l.lesson_id, l.your_turn.length))
      .catch(() => undefined)
  }

  const next = () => {
    if (!lesson) return
    setRevealed(false); setPlayKey(0); setSheetKey((k) => k + 1)
    if (step === 'watch') { setStep('together'); setIndex(0); return }
    const list = step === 'together' ? lesson.together : lesson.your_turn
    if (index + 1 < list.length) { setIndex(index + 1); return }
    if (step === 'together') { setStep('your_turn'); setIndex(0); return }
    setDone(true)
    finishRound(lesson)
  }

  const reveal = () => {
    setRevealed(true)
    setPlayKey(0)
    speakRef.current?.(t('k2Handwriting.compare'))
  }
  const tryAgain = () => { setRevealed(false); setPlayKey(0); setSheetKey((k) => k + 1) }

  const title = t('k2Handwriting.title')

  if (failed) {
    return (
      <RoutineShell title={title} step="watch" onClose={onClose}>
        <p role="alert" className="text-lg text-gray-700 text-center">{t('k2Handwriting.loadTrouble')}</p>
        <button type="button" onClick={load} className={PRIMARY}>{t('k2Handwriting.tryAgain')}</button>
      </RoutineShell>
    )
  }
  if (!lesson) {
    return (
      <RoutineShell title={title} step="watch" onClose={onClose}>
        <p role="status" className="text-lg text-gray-600">{t('k2Handwriting.loading')}</p>
      </RoutineShell>
    )
  }
  if (done || !item) {
    return (
      <RoutineShell title={title} step="your_turn" done onClose={onClose}>
        <p className="text-xl font-semibold text-navy-700 text-center">{t('k2Handwriting.finished')}</p>
        <div className="flex flex-wrap justify-center gap-2">
          <button type="button" onClick={onClose} className={PRIMARY}>{t('k2Handwriting.backToBede')}</button>
          <button type="button" onClick={load} className={SECONDARY}>{t('k2Handwriting.another')}</button>
        </div>
      </RoutineShell>
    )
  }

  const mode: Mode = watching ? 'watch' : step === 'together' ? 'trace' : revealed ? 'compare' : 'write'
  const modelLabel = t('k2Handwriting.modelLabel', { text: item.text })

  return (
    <RoutineShell title={title} step={step} onClose={onClose}>
      <p className="text-base text-gray-600 text-center">{t(`k2Handwriting.lead.${step}`)}</p>
      <div className="flex flex-wrap items-center justify-center gap-2">
        <p className="text-xl font-medium text-navy-700 text-center" data-testid="handwriting-line">
          {watching ? t(`k2Handwriting.watch.${item.prompt.key}`, item.prompt.args) : promptText(t, item)}
        </p>
        <button
          type="button" onClick={() => speakRef.current?.(line)}
          aria-label={t('k2Handwriting.hearAgain')} title={t('k2Handwriting.hearAgain')}
          className={`${TARGET} rounded-xl border-2 border-sage-300 bg-white text-navy-700 flex items-center justify-center`}
        >
          <Volume2 aria-hidden="true" className="h-6 w-6" />
        </button>
      </div>

      <LetterSheet
        key={`${step}-${index}-${sheetKey}`}
        item={item} mode={mode} playKey={playKey} label={modelLabel}
      />

      {(watching || step === 'together') && (
        <p className="text-base text-gray-700 text-center" data-testid="handwriting-how">{howLine}</p>
      )}
      {revealed && (
        <p aria-live="polite" className="text-lg text-navy-700 text-center" data-testid="handwriting-compare">
          {t('k2Handwriting.compare')}
        </p>
      )}

      <div className="flex flex-wrap justify-center gap-2">
        <button type="button" onClick={showAgain} className={SECONDARY}>
          {watching ? t('k2Handwriting.watchAgain') : t('k2Handwriting.showAgain')}
        </button>
        {!watching && !revealed && (
          <button type="button" onClick={clear} className={SECONDARY}>{t('k2Handwriting.clear')}</button>
        )}
        {revealed && (
          <button type="button" onClick={tryAgain} className={SECONDARY}>{t('k2Handwriting.writeAgain')}</button>
        )}
        {watching && <button type="button" onClick={next} className={PRIMARY}>{t('k2Handwriting.letsTry')}</button>}
        {step === 'together' && <button type="button" onClick={next} className={PRIMARY}>{t('k2Handwriting.traced')}</button>}
        {step === 'your_turn' && !revealed && (
          <button type="button" onClick={reveal} className={PRIMARY}>{t('k2Handwriting.wrote')}</button>
        )}
        {step === 'your_turn' && revealed && (
          <button type="button" onClick={next} className={PRIMARY}>{t('k2Handwriting.next')}</button>
        )}
      </div>
    </RoutineShell>
  )
}

/** A child's tap target: at least 56 CSS px at the default text size. */
const TARGET = PRACTICE_TARGET
/** The main action: at least 64 CSS px. */
const PRIMARY = PRACTICE_PRIMARY
const SECONDARY = 'min-h-16 min-w-16 rounded-2xl border-2 border-sage-300 bg-white px-6 py-3 text-lg font-medium text-navy-700'
