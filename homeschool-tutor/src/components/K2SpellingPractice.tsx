import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Volume2 } from 'lucide-react'
import type { SpellingLesson, SpellingPracticeTransport, SpellingTask } from '../services/k2SpellingTypes'
import { Picture } from './Diagram'
import RoutineShell, { type RoutineStep } from './routine/RoutineShell'
import { PRACTICE_PRIMARY, PRACTICE_TARGET } from './practiceStyles'

/**
 * Sound Time's spelling step for kindergarten to grade 2: Watch, Together, Your turn
 * (homeschool-api/services/k2_practice/phonics.py's build_spelling_*).
 *
 * Grades 1 and 2: Bede says a word and shows its picture; the child taps
 * letter tiles into order to spell it. Kindergarten is sounds to letters,
 * never conventional spelling: one lesson asks one of four kinds (the letter
 * for a sound heard; the letter a pictured word starts with, or ends with;
 * or sound boxes: tap a box to hear a sound, then choose its letter). The server builds every word and tile and checks every
 * answer, which is only ever the tile positions tapped: nothing typed or
 * said. The word is spoken and never printed, since printing it would spell
 * it for the child. No score, timer or streak, and never "wrong": a miss
 * shows the way.
 *
 * Opened from the end of a Sound Time round (K2PhonicsPractice's `onSpell`)
 * only when Bede's voice can speak, since every question is heard.
 */

type Feedback =
  | { kind: 'right' }
  | { kind: 'again' }
  | { kind: 'shown' }
  | { kind: 'trouble' }

export default function K2SpellingPractice({
  onClose, onSpeak, transport,
}: {
  onClose: () => void
  /** Reads a line aloud in Bede's voice. Every instruction is spoken. */
  onSpeak?: (text: string) => void
  transport: SpellingPracticeTransport
}) {
  const { t } = useTranslation()
  const [lesson, setLesson] = useState<SpellingLesson | null>(null)
  const [failed, setFailed] = useState(false)
  const [step, setStep] = useState<RoutineStep>('watch')
  const [index, setIndex] = useState(0)
  const [done, setDone] = useState(false)
  const [picked, setPicked] = useState<number[]>([])
  const [feedback, setFeedback] = useState<Feedback | null>(null)
  const [busy, setBusy] = useState(false)
  const loadId = useRef(0)
  const transportRef = useRef(transport)
  transportRef.current = transport

  const load = useCallback(() => {
    const mine = ++loadId.current
    setLesson(null); setFailed(false); setStep('watch'); setIndex(0); setDone(false)
    setPicked([]); setFeedback(null)
    transportRef.current.load()
      .then((l) => { if (mine === loadId.current) setLesson(l) })
      .catch(() => { if (mine === loadId.current) setFailed(true) })
  }, [])

  useEffect(() => { load(); return () => { loadId.current += 1 } }, [load])

  const task: SpellingTask | null = !lesson || done ? null
    : step === 'watch' ? lesson.watch
      : step === 'together' ? lesson.together[index] : lesson.your_turn[index]
  const watching = step === 'watch'
  const watchLetters = lesson && watching ? lesson.watch.answer.tiles.map((i) => lesson.watch.tiles[i]).join(', ') : ''
  const kind = task?.prompt.key ?? 'spell_word'
  const early = kind !== 'spell_word'
  const line = !task ? '' : watching
    ? (early
      ? t(`k2Spelling.kinds.${kind}.watch`, { ...task.prompt.args, letters: watchLetters })
      : t('k2Spelling.watch', { word: task.prompt.args.word, letters: watchLetters }))
    : (early
      ? t(`k2Spelling.kinds.${kind}.prompt`, task.prompt.args)
      : t('k2Spelling.prompt', { word: task.prompt.args.word }))

  // Fixed feedback lines (kindergarten's are about a letter, not a word).
  const rightLine = t(early ? 'k2Spelling.rightK' : 'k2Spelling.right')
  const shownLine = t(early ? 'k2Spelling.shownK' : 'k2Spelling.shown')
  const againLine = t(early ? 'k2Spelling.againK' : 'k2Spelling.again')

  const speakRef = useRef(onSpeak)
  speakRef.current = onSpeak
  useEffect(() => { if (line) speakRef.current?.(line) }, [line, step, index, lesson])

  const settled = feedback?.kind === 'right' || feedback?.kind === 'shown'
  const slots = task?.display.slots ?? 0
  const shownTiles = watching && lesson ? lesson.watch.answer.tiles : picked

  const next = () => {
    if (!lesson) return
    setFeedback(null); setPicked([])
    if (step === 'watch') { setStep('together'); setIndex(0); return }
    const list = step === 'together' ? lesson.together : lesson.your_turn
    if (index + 1 < list.length) { setIndex(index + 1); return }
    if (step === 'together') { setStep('your_turn'); setIndex(0); return }
    setDone(true)
  }

  const place = (tile: number) => {
    if (!task || watching || busy || settled || picked.includes(tile) || picked.length >= slots) return
    const sound = step === 'together' ? task.tile_sounds?.[tile] : undefined
    if (sound) speakRef.current?.(sound)
    setPicked([...picked, tile])
    if (feedback?.kind === 'again' || feedback?.kind === 'trouble') setFeedback(null)
  }

  const takeOut = (position: number) => {
    if (watching || busy || settled) return
    setPicked(picked.filter((_, i) => i !== position))
  }

  const check = async () => {
    if (!lesson || !task || busy || settled || watching || picked.length !== slots) return
    setBusy(true)
    try {
      const result = await transportRef.current.answer(lesson.lesson_id, step as 'together' | 'your_turn', index, picked)
      if (result.correct) { setFeedback({ kind: 'right' }); speakRef.current?.(rightLine) }
      else if (result.reveal) {
        setPicked(result.reveal.tiles); setFeedback({ kind: 'shown' }); speakRef.current?.(shownLine)
      } else { setPicked([]); setFeedback({ kind: 'again' }); speakRef.current?.(againLine) }
    } catch {
      // Not checked, so not counted; the child can try again.
      setFeedback({ kind: 'trouble' })
    } finally {
      setBusy(false)
    }
  }

  const title = t(lesson?.level === 'K' ? 'k2Spelling.titleK' : 'k2Spelling.title')

  if (failed) {
    return (
      <RoutineShell title={title} step="watch" onClose={onClose}>
        <p role="alert" className="text-lg text-gray-700 text-center">{t('k2Spelling.loadTrouble')}</p>
        <button type="button" onClick={load} className={PRIMARY}>{t('k2Spelling.tryAgain')}</button>
      </RoutineShell>
    )
  }
  if (!lesson) {
    return (
      <RoutineShell title={title} step="watch" onClose={onClose}>
        <p role="status" className="text-lg text-gray-600">{t('k2Spelling.loading')}</p>
      </RoutineShell>
    )
  }
  if (done || !task) {
    return (
      <RoutineShell title={title} step="your_turn" done onClose={onClose}>
        <p className="text-xl font-semibold text-navy-700 text-center">{t(lesson.level === 'K' ? 'k2Spelling.finishedK' : 'k2Spelling.finished')}</p>
        <div className="flex flex-wrap justify-center gap-2">
          <button type="button" onClick={onClose} className={PRIMARY}>{t('k2Spelling.backToBede')}</button>
          <button type="button" onClick={load} className={SECONDARY}>{t(lesson.level === 'K' ? 'k2Spelling.anotherK' : 'k2Spelling.another')}</button>
        </div>
      </RoutineShell>
    )
  }

  return (
    <RoutineShell title={title} step={step} onClose={onClose}>
      <p className="text-base text-gray-600 text-center">{t(`k2Spelling.lead.${step}`)}</p>
      <div className="flex flex-wrap items-center justify-center gap-2">
        {/* The word is heard, never printed: printing it would spell it. */}
        <p className="text-xl font-medium text-navy-700 text-center" data-testid="spelling-line">
          {early ? t(`k2Spelling.kinds.${kind}.shown`) : t('k2Spelling.promptShown')}
        </p>
        <button
          type="button" onClick={() => speakRef.current?.(line)}
          aria-label={t('k2Spelling.hearAgain')} title={t('k2Spelling.hearAgain')}
          className={`${TARGET} rounded-xl border-2 border-sage-300 bg-white text-navy-700 flex items-center justify-center`}
        >
          <Volume2 aria-hidden="true" className="h-6 w-6" />
        </button>
      </div>

      {task.display.icon && (
        <Picture name={task.display.icon} label={t('k2Spelling.thePicture')} size="h-24 w-24" hideWord />
      )}

      <div className="flex flex-wrap justify-center gap-2" role="group"
        aria-label={kind === 'spell_word' || kind === 'sound_boxes' ? t('k2Spelling.yourWord') : t('k2Spelling.yourLetter')}
        data-testid="spelling-slots">
        {Array.from({ length: slots }, (_, position) => {
          const tile = shownTiles[position]
          const boxSound = task.display.box_sounds?.[position]
          const letter = tile === undefined ? '' : task.tiles[tile]
          return letter && !watching && !settled ? (
            <button key={position} type="button" onClick={() => takeOut(position)} disabled={busy}
              aria-label={t('k2Spelling.takeOut', { letter })}
              className={`${TARGET} rounded-xl border-2 border-navy-300 bg-white px-3 text-4xl font-semibold text-navy-800`}>
              {letter}
            </button>
          ) : boxSound && !letter ? (
            // A sound box: tap it to hear its sound (never in "Your turn").
            <button key={position} type="button" onClick={() => speakRef.current?.(boxSound)}
              aria-label={t('k2Spelling.hearBox', { n: position + 1 })}
              className={`${TARGET} rounded-xl border-2 border-dashed border-sage-500 bg-white px-3 text-2xl text-navy-600`}>
              <Volume2 aria-hidden="true" className="h-6 w-6" />
            </button>
          ) : (
            <span key={position} data-filled={letter ? '' : undefined}
              className={`${TARGET} inline-flex items-center justify-center rounded-xl border-2 border-dashed px-3 text-4xl font-semibold ${
                letter ? 'border-sage-700 bg-sage-50 text-navy-800' : 'border-gray-300 bg-white text-gray-400'}`}>
              {letter || ' '}
            </span>
          )
        })}
      </div>

      <div className="flex flex-wrap justify-center gap-2" role="group" aria-label={t('k2Spelling.letters')}
        data-testid="spelling-tiles">
        {task.tiles.map((tile, i) => (
          <button key={i} type="button" onClick={() => place(i)}
            disabled={watching || busy || settled || shownTiles.includes(i) || picked.length >= slots}
            className={`${TARGET} rounded-2xl border-4 border-sage-200 bg-white px-3 text-3xl font-semibold text-navy-800 disabled:opacity-40`}>
            {tile}
          </button>
        ))}
      </div>

      <div aria-live="polite" className="min-h-[2rem] text-center text-lg">
        {feedback?.kind === 'right' && <span className="font-medium text-sage-800">{rightLine}</span>}
        {feedback?.kind === 'again' && <span className="text-navy-700">{againLine}</span>}
        {feedback?.kind === 'shown' && <span className="text-navy-700">{shownLine}</span>}
        {feedback?.kind === 'trouble' && <span role="alert" className="text-navy-700">{t('k2Spelling.checkTrouble')}</span>}
      </div>

      {!watching && !settled && (
        <div className="flex flex-wrap justify-center gap-2">
          <button type="button" onClick={() => setPicked([])} disabled={busy || picked.length === 0} className={SECONDARY}>
            {t('k2Spelling.clear')}
          </button>
          <button type="button" onClick={check} disabled={busy || picked.length !== slots} className={PRIMARY}>
            {t('k2Spelling.check')}
          </button>
        </div>
      )}
      {(watching || settled) && (
        <button type="button" onClick={next} className={PRIMARY}>
          {watching ? t('k2Spelling.letsTry') : t('k2Spelling.next')}
        </button>
      )}
    </RoutineShell>
  )
}

const TARGET = PRACTICE_TARGET
const PRIMARY = `${PRACTICE_PRIMARY} disabled:opacity-50`
const SECONDARY = 'min-h-16 min-w-16 rounded-2xl border-2 border-sage-300 bg-white px-6 py-3 text-lg font-medium text-navy-700 disabled:opacity-50'
