import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Volume2 } from 'lucide-react'
import type { LogicLesson, LogicPracticeTransport, LogicTask } from '../services/logicPracticeTypes'
import RoutineShell, { type RoutineStep } from './routine/RoutineShell'
import { PRACTICE_PRIMARY, PRACTICE_TARGET } from './practiceStyles'

/**
 * Reasoning Practice, grades 3-12: Watch one worked question, try one
 * Together, then three on your own (homeschool-api/services/logic_practice.py).
 *
 * The server chooses every question from the fixed Logic catalog, writes
 * every word in the session's language, and checks every answer; this
 * screen draws what it is sent, reads it aloud in Bede's voice when one is
 * given, and asks the server whether a tap is right. Answers are taps on the
 * question's own choices only: nothing is typed and nothing is kept after it
 * closes. There is no score, timer or streak, and a miss is never called
 * "wrong": the second miss shows the answer and why.
 *
 * Every target is at least 44 CSS px (Tailwind's min-h-14 is 56px at the
 * default text size, in rem, so it grows with the text-size control).
 */

type Feedback =
  | { kind: 'right' }
  | { kind: 'again' }
  | { kind: 'shown'; choice: string; why: string }
  | { kind: 'trouble' }

/** The words Bede reads for a question: its lines, then the question. */
export function spokenText(task: LogicTask): string {
  return [...task.lines, task.question].join(' ')
}

export default function LogicPractice({
  onClose, onSpeak, transport,
}: {
  onClose: () => void
  /** Reads a line aloud, in Bede's own voice. Absent: nothing is spoken. */
  onSpeak?: (text: string) => void
  transport: LogicPracticeTransport
}) {
  const { t } = useTranslation()
  const [lesson, setLesson] = useState<LogicLesson | null>(null)
  const [failed, setFailed] = useState(false)
  const [step, setStep] = useState<RoutineStep>('watch')
  const [index, setIndex] = useState(0)
  const [done, setDone] = useState(false)
  const [feedback, setFeedback] = useState<Feedback | null>(null)
  const [busy, setBusy] = useState(false)
  const loadId = useRef(0)
  const transportRef = useRef(transport)
  transportRef.current = transport
  const speakRef = useRef(onSpeak)
  speakRef.current = onSpeak

  const load = useCallback(() => {
    const mine = ++loadId.current
    setLesson(null); setFailed(false); setStep('watch'); setIndex(0); setDone(false); setFeedback(null)
    transportRef.current.load()
      .then((l) => { if (mine === loadId.current) setLesson(l) })
      .catch(() => { if (mine === loadId.current) setFailed(true) })
  }, [])

  useEffect(() => { load(); return () => { loadId.current += 1 } }, [load])

  const task: LogicTask | null = !lesson || done ? null
    : step === 'watch' ? lesson.watch
      : step === 'together' ? lesson.together[index] : lesson.your_turn[index]
  const watching = step === 'watch'
  const line = task ? spokenText(task) : ''

  useEffect(() => { if (line) speakRef.current?.(line) }, [line, step, index, lesson])

  const next = () => {
    if (!lesson) return
    setFeedback(null)
    if (step === 'watch') { setStep('together'); setIndex(0); return }
    const list = step === 'together' ? lesson.together : lesson.your_turn
    if (index + 1 < list.length) { setIndex(index + 1); return }
    if (step === 'together') { setStep('your_turn'); setIndex(0); return }
    setDone(true)
  }

  const settled = feedback?.kind === 'right' || feedback?.kind === 'shown'

  const send = async (choice: string) => {
    if (!lesson || !task || busy || settled || watching) return
    setBusy(true)
    try {
      const result = await transportRef.current.answer(lesson.lesson_id, step as 'together' | 'your_turn', index, choice)
      if (result.correct) {
        setFeedback({ kind: 'right' }); speakRef.current?.(t('logicPractice.right'))
      } else if (result.reveal) {
        setFeedback({ kind: 'shown', choice: result.reveal.choice, why: result.reveal.why })
        // The server's own reason for the right answer, never the choice tapped.
        const revealLine = `${t('logicPractice.shown')} ${result.reveal.why}`
        speakRef.current?.(revealLine)
      } else {
        setFeedback({ kind: 'again' }); speakRef.current?.(t('logicPractice.again'))
      }
    } catch {
      // Not checked, so not counted; the student can try again.
      setFeedback({ kind: 'trouble' })
    } finally {
      setBusy(false)
    }
  }

  const title = t('logicPractice.title')

  if (failed) {
    return (
      <RoutineShell title={title} step="watch" onClose={onClose}>
        <p role="alert" className="text-lg text-gray-700 text-center">{t('logicPractice.loadTrouble')}</p>
        <button type="button" onClick={load} className={PRACTICE_PRIMARY}>{t('logicPractice.tryAgain')}</button>
      </RoutineShell>
    )
  }
  if (!lesson) {
    return (
      <RoutineShell title={title} step="watch" onClose={onClose}>
        <p role="status" className="text-lg text-gray-600">{t('logicPractice.loading')}</p>
      </RoutineShell>
    )
  }
  if (done || !task) {
    return (
      <RoutineShell title={title} step="your_turn" done onClose={onClose}>
        <p className="text-xl font-semibold text-navy-700 text-center">{t('logicPractice.finished')}</p>
        <div className="flex flex-wrap justify-center gap-2">
          <button type="button" onClick={onClose} className={PRACTICE_PRIMARY}>{t('logicPractice.backToBede')}</button>
          <button type="button" onClick={load} className={SECONDARY}>{t('logicPractice.another')}</button>
        </div>
      </RoutineShell>
    )
  }

  const shownChoice = watching ? task.answer : feedback?.kind === 'shown' ? feedback.choice : undefined
  const why = watching ? task.why : feedback?.kind === 'shown' ? feedback.why : undefined

  return (
    <RoutineShell title={title} step={step} onClose={onClose}>
      <p className="text-base text-gray-600 text-center">{t(`logicPractice.lead.${step}`)}</p>
      {task.lines.length > 0 && (
        <div className="w-full rounded-2xl border-2 border-sage-200 bg-white px-4 py-3 text-lg text-navy-800" data-testid="logic-lines">
          {task.lines.map((l, i) => <p key={i}>{l}</p>)}
        </div>
      )}
      <div className="flex w-full flex-wrap items-center justify-center gap-2">
        <p className="min-w-0 flex-1 text-xl font-medium text-navy-700 text-center" data-testid="logic-question">{task.question}</p>
        {onSpeak && (
          <button
            type="button" onClick={() => speakRef.current?.(line)}
            aria-label={t('logicPractice.hearAgain')} title={t('logicPractice.hearAgain')}
            className={`${PRACTICE_TARGET} rounded-xl border-2 border-sage-300 bg-white text-navy-700 flex items-center justify-center`}
          >
            <Volume2 aria-hidden="true" className="h-6 w-6" />
          </button>
        )}
      </div>

      <div className="flex w-full flex-col gap-2" role="group" aria-label={t('logicPractice.pickAnAnswer')}>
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
              {revealed && <span className="ml-2 text-base font-medium text-sage-800">✓ {t('logicPractice.thisOne')}</span>}
            </button>
          )
        })}
      </div>

      <div aria-live="polite" className="min-h-[2rem] text-center text-lg">
        {feedback?.kind === 'right' && <span className="font-medium text-sage-800">{t('logicPractice.right')}</span>}
        {feedback?.kind === 'again' && <span className="text-navy-700">{t('logicPractice.again')}</span>}
        {feedback?.kind === 'shown' && <span className="text-navy-700">{t('logicPractice.shown')}</span>}
        {feedback?.kind === 'trouble' && <span role="alert" className="text-navy-700">{t('logicPractice.checkTrouble')}</span>}
      </div>
      {why && <p className="text-base text-gray-700 text-center" data-testid="logic-why">{why}</p>}

      {(watching || settled) && (
        <button type="button" onClick={next} className={PRACTICE_PRIMARY}>
          {watching ? t('logicPractice.letsTry') : t('logicPractice.next')}
        </button>
      )}
    </RoutineShell>
  )
}

const SECONDARY = 'min-h-16 min-w-16 rounded-2xl border-2 border-sage-300 bg-white px-6 py-3 text-lg font-medium text-navy-700'
