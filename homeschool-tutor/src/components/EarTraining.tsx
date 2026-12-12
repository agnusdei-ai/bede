import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Eye, Headphones, Volume2 } from 'lucide-react'
import type { EarLesson, EarTask, EarTrainingTransport } from '../services/earTrainingTypes'
import RoutineShell, { type RoutineStep } from './routine/RoutineShell'
import { PRACTICE_PRIMARY, PRACTICE_TARGET } from './practiceStyles'
import EarFigure from './EarFigure'
import { noteHz, playSequence, setVoiceGuard, stopAllTones, toneSupported, type ToneStep } from '../utils/toneEngine'

/**
 * Ear Training, grades 3-12: Watch one worked question, try one Together, then
 * three on your own (homeschool-api/services/ear_training.py).
 *
 * The server sends note names and lengths; this screen asks the tone engine
 * (utils/toneEngine.ts) to play them, from the child's own tap, as many times
 * as they like. The tones are made by the browser: no recording, no file, no
 * network, not Bede's voice. The server writes every word, decides every
 * answer and keeps nothing about how anyone answered; this screen shows no
 * score, count, timer or streak, never says "wrong", and never rates
 * anyone's hearing. A listening question is not a test of talent.
 *
 * Every question can be read instead of heard: a device that makes no sound,
 * a muted one, or a child who would rather look gets the same question
 * drawn as notes, with the same choices, and nobody is held back by sound.
 *
 * Targets are at least 44 CSS px (min-h-14 is 56px at the default text size,
 * in rem, so it grows with the text-size control). Nothing needs dragging.
 */

type Feedback =
  | { kind: 'right' }
  | { kind: 'again' }
  | { kind: 'shown'; choice: string; why: string }
  | { kind: 'trouble' }

type PlayState = 'idle' | 'playing' | 'blocked'

/** The words Bede reads for a question: its lines, then the question. */
export function spokenText(task: EarTask, written: boolean): string {
  return [...(written ? [] : task.lines), written ? task.written.question : task.question].join(' ')
}

export function stepsFor(task: EarTask): ToneStep[] {
  return task.tones.map((tone) => ({ hz: noteHz(tone.note), ms: tone.ms, gapMs: tone.gap_ms }))
}

export default function EarTraining({
  onClose, onSpeak, transport, voice,
}: {
  onClose: () => void
  /** Reads a line aloud, in Bede's own voice. Absent: nothing is spoken. */
  onSpeak?: (text: string) => void
  transport: EarTrainingTransport
  /** Bede's voice, so a tone can stop it first and never play over it. */
  voice?: { stop: () => void; isSpeaking: () => boolean }
}) {
  const { t } = useTranslation()
  const canMakeTones = toneSupported()
  const [lesson, setLesson] = useState<EarLesson | null>(null)
  const [failed, setFailed] = useState(false)
  const [step, setStep] = useState<RoutineStep>('watch')
  const [index, setIndex] = useState(0)
  const [done, setDone] = useState(false)
  const [feedback, setFeedback] = useState<Feedback | null>(null)
  const [busy, setBusy] = useState(false)
  const [written, setWritten] = useState(!canMakeTones)
  const [played, setPlayed] = useState(false)
  const [playState, setPlayState] = useState<PlayState>('idle')
  const loadId = useRef(0)
  const playId = useRef(0)
  const finishedFor = useRef<string | null>(null)
  const transportRef = useRef(transport)
  transportRef.current = transport
  const speakRef = useRef(onSpeak)
  speakRef.current = onSpeak

  // Bede's voice goes quiet before a tone, and a tone never starts over it.
  useEffect(() => {
    setVoiceGuard(voice ?? null)
    return () => { setVoiceGuard(null) }
  }, [voice])
  // A tone never outlives this screen.
  useEffect(() => () => { stopAllTones() }, [])

  const load = useCallback(() => {
    const mine = ++loadId.current
    stopAllTones()
    setLesson(null); setFailed(false); setStep('watch'); setIndex(0); setDone(false); setFeedback(null)
    setPlayed(false); setPlayState('idle')
    transportRef.current.load()
      .then((l) => { if (mine === loadId.current) setLesson(l) })
      .catch(() => { if (mine === loadId.current) setFailed(true) })
  }, [])

  useEffect(() => { load(); return () => { loadId.current += 1 } }, [load])

  const task: EarTask | null = !lesson || done ? null
    : step === 'watch' ? lesson.watch
      : step === 'together' ? lesson.together[index] : lesson.your_turn[index]
  const watching = step === 'watch'
  const line = task ? spokenText(task, written) : ''

  // A new question starts quiet: no tone carries over, and nothing plays on its own.
  useEffect(() => { stopAllTones(); setPlayed(false); setPlayState('idle') }, [step, index, lesson])
  useEffect(() => { if (line) speakRef.current?.(line) }, [line, step, index, lesson])

  const play = (current: EarTask) => {
    // Must run inside the tap: the engine only starts a tone soon after one.
    const mine = ++playId.current
    setPlayed(true)
    setPlayState('playing')
    void playSequence(stepsFor(current)).then((result) => {
      if (mine !== playId.current) return
      setPlayState(result.ok ? 'idle' : 'blocked')
    })
  }

  const finishRound = (lessonId: string) => {
    if (finishedFor.current === lessonId) return
    finishedFor.current = lessonId
    // Says only that the round was walked to its end. A failure is not the child's problem.
    void transportRef.current.finish(lessonId).catch(() => undefined)
  }

  const next = () => {
    if (!lesson) return
    setFeedback(null)
    stopAllTones()
    if (step === 'watch') { setStep('together'); setIndex(0); return }
    const list = step === 'together' ? lesson.together : lesson.your_turn
    if (index + 1 < list.length) { setIndex(index + 1); return }
    if (step === 'together') { setStep('your_turn'); setIndex(0); return }
    setDone(true)
    finishRound(lesson.lesson_id)
  }

  const settled = feedback?.kind === 'right' || feedback?.kind === 'shown'

  const send = async (choice: string) => {
    if (!lesson || !task || busy || settled || watching) return
    setBusy(true)
    try {
      const result = await transportRef.current.answer(lesson.lesson_id, step as 'together' | 'your_turn', index, choice)
      if (result.correct) {
        setFeedback({ kind: 'right' }); speakRef.current?.(t('earTraining.right'))
      } else if (result.reveal) {
        setFeedback({ kind: 'shown', choice: result.reveal.choice, why: result.reveal.why })
        speakRef.current?.(`${t('earTraining.shown')} ${result.reveal.why}`)
      } else {
        setFeedback({ kind: 'again' })
        speakRef.current?.(t(written ? 'earTraining.againWritten' : 'earTraining.again'))
      }
    } catch {
      // Not checked; the student can try again.
      setFeedback({ kind: 'trouble' })
    } finally {
      setBusy(false)
    }
  }

  const title = t('earTraining.title')

  if (failed) {
    return (
      <RoutineShell title={title} step="watch" onClose={onClose}>
        <p role="alert" className="text-lg text-gray-700 text-center">{t('earTraining.loadTrouble')}</p>
        <button type="button" onClick={load} className={PRACTICE_PRIMARY}>{t('earTraining.tryAgain')}</button>
      </RoutineShell>
    )
  }
  if (!lesson) {
    return (
      <RoutineShell title={title} step="watch" onClose={onClose}>
        <p role="status" className="text-lg text-gray-600">{t('earTraining.loading')}</p>
      </RoutineShell>
    )
  }
  if (done || !task) {
    return (
      <RoutineShell title={title} step="your_turn" done onClose={onClose}>
        <p className="text-xl font-semibold text-navy-700 text-center">{t('earTraining.finished')}</p>
        <div className="flex flex-wrap justify-center gap-2">
          <button type="button" onClick={onClose} className={PRACTICE_PRIMARY}>{t('earTraining.backToBede')}</button>
          <button type="button" onClick={load} className={SECONDARY}>{t('earTraining.another')}</button>
        </div>
      </RoutineShell>
    )
  }

  const shownChoice = watching ? task.answer : feedback?.kind === 'shown' ? feedback.choice : undefined
  const why = watching ? task.why : feedback?.kind === 'shown' ? feedback.why : undefined
  // The drawing is also the "here it is written" picture once a question is settled.
  const showFigure = written || watching || settled
  const question = written ? task.written.question : task.question

  return (
    <RoutineShell title={title} step={step} onClose={onClose}>
      <p className="text-base text-gray-600 text-center">{t(`earTraining.lead.${step}`)}</p>
      {!written && task.lines.length > 0 && (
        <div className="w-full rounded-2xl border-2 border-sage-200 bg-white px-4 py-3 text-lg text-navy-800" data-testid="ear-lines">
          {task.lines.map((l, i) => <p key={i}>{l}</p>)}
        </div>
      )}
      {written && !canMakeTones && (
        <p className="w-full rounded-2xl border-2 border-sage-200 bg-white px-4 py-3 text-base text-navy-800" data-testid="ear-no-sound">
          {t('earTraining.noSoundDevice')}
        </p>
      )}

      {!written && (
        <div className="flex w-full flex-col items-center gap-2">
          <button
            type="button" onClick={() => play(task)} data-testid="ear-play"
            aria-label={t(played ? 'earTraining.listenAgainLabel' : 'earTraining.listenLabel')}
            className={`${PRACTICE_PRIMARY} flex items-center justify-center gap-2`}
          >
            <Headphones aria-hidden="true" className="h-6 w-6" />
            {t(played ? 'earTraining.listenAgain' : 'earTraining.listen')}
          </button>
          <div aria-live="polite" className="min-h-[1.5rem] text-center text-base text-gray-700">
            {playState === 'playing' && <span>{t('earTraining.playing')}</span>}
            {playState === 'blocked' && <span role="alert" data-testid="ear-blocked">{t('earTraining.blocked')}</span>}
          </div>
          {played && playState !== 'blocked' && (
            <p className="text-sm text-gray-600 text-center" data-testid="ear-sound-hint">{t('earTraining.soundHint')}</p>
          )}
        </div>
      )}

      {showFigure && (
        <div className="flex w-full flex-col items-center gap-1 rounded-2xl border-2 border-sage-200 bg-white px-3 py-3" data-testid="ear-figure">
          {!written && <p className="text-sm font-medium text-gray-600">{t('earTraining.writtenCaption')}</p>}
          <EarFigure figure={task.written.figure} />
        </div>
      )}

      <div className="flex w-full flex-wrap items-center justify-center gap-2">
        <p className="min-w-0 flex-1 text-xl font-medium text-navy-700 text-center" data-testid="ear-question">{question}</p>
        {onSpeak && (
          <button
            type="button" onClick={() => { stopAllTones(); speakRef.current?.(line) }}
            aria-label={t('earTraining.hearAgain')} title={t('earTraining.hearAgain')}
            className={`${PRACTICE_TARGET} rounded-xl border-2 border-sage-300 bg-white text-navy-700 flex items-center justify-center`}
          >
            <Volume2 aria-hidden="true" className="h-6 w-6" />
          </button>
        )}
      </div>

      <div className="flex w-full flex-col gap-2" role="group" aria-label={t('earTraining.pickAnAnswer')}>
        {task.choices.map((choice) => {
          const revealed = shownChoice === choice.id
          return (
            <button
              key={choice.id} type="button" disabled={watching || busy || settled}
              onClick={() => send(choice.id)}
              data-choice={choice.id}
              data-revealed={revealed ? '' : undefined}
              className={`${PRACTICE_TARGET} w-full rounded-2xl border-4 px-4 py-2 text-left text-lg font-medium text-navy-800 ${
                revealed ? 'border-sage-700 bg-sage-50' : 'border-sage-200 bg-white'
              }`}
            >
              {choice.words}
              {revealed && <span className="ml-2 text-base font-medium text-sage-800">✓ {t('earTraining.thisOne')}</span>}
            </button>
          )
        })}
      </div>

      <div aria-live="polite" className="min-h-[2rem] text-center text-lg">
        {feedback?.kind === 'right' && <span className="font-medium text-sage-800">{t('earTraining.right')}</span>}
        {feedback?.kind === 'again' && <span className="text-navy-700">{t(written ? 'earTraining.againWritten' : 'earTraining.again')}</span>}
        {feedback?.kind === 'shown' && <span className="text-navy-700">{t('earTraining.shown')}</span>}
        {feedback?.kind === 'trouble' && <span role="alert" className="text-navy-700">{t('earTraining.checkTrouble')}</span>}
      </div>
      {why && <p className="text-base text-gray-700 text-center" data-testid="ear-why">{why}</p>}

      {(watching || settled) && (
        <button type="button" onClick={next} className={PRACTICE_PRIMARY}>
          {watching ? t('earTraining.letsTry') : t('earTraining.next')}
        </button>
      )}

      {canMakeTones && (
        <button
          type="button" data-testid="ear-toggle"
          onClick={() => { stopAllTones(); setPlayState('idle'); setWritten((w) => !w) }}
          className={`${SECONDARY} flex items-center justify-center gap-2`}
        >
          {written ? <Headphones aria-hidden="true" className="h-5 w-5" /> : <Eye aria-hidden="true" className="h-5 w-5" />}
          {t(written ? 'earTraining.listenInstead' : 'earTraining.showNotes')}
        </button>
      )}
    </RoutineShell>
  )
}

const SECONDARY = 'min-h-16 min-w-16 rounded-2xl border-2 border-sage-300 bg-white px-6 py-3 text-lg font-medium text-navy-700'
