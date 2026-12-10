import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { Volume2 } from 'lucide-react'
import type { ClassicalLanguage, ClassicalLesson, ClassicalPracticeTransport, ClassicalTask } from '../services/classicalPracticeTypes'
import { hasGreek } from '../services/classicalPracticeTypes'
import RoutineShell, { type RoutineStep } from './routine/RoutineShell'
import { PRACTICE_PRIMARY, PRACTICE_TARGET } from './practiceStyles'

/**
 * Latin and Greek practice: Watch, Together, Your turn, any grade
 * (homeschool-api/services/classical_practice.py).
 *
 * Every word, letter and line comes from the fixed Latin and Greek texts on
 * the server, which also checks every answer. This screen draws what it is
 * sent, says each instruction in Bede's own voice, and never says "wrong".
 * Greek is shown and never spoken: the server leaves Greek letters out of
 * what the voice may say, and `lineToSay` refuses one anyway. Nothing is
 * kept after it closes, and there is no score, timer or streak.
 */

/** What Bede says for this question: the Watch demonstration, or the
 * instruction. Built only from the server's `args`, never from `shown`. */
export function lineFor(t: TFunction, task: ClassicalTask, step: RoutineStep, answer?: string): string {
  if (step === 'watch' && answer) {
    return t(`classicalPractice.watch.${task.prompt.key}`, { ...task.prompt.args, answer })
  }
  return t(`classicalPractice.prompt.${task.prompt.key}`, task.prompt.args)
}

/** A line the voice may say, or '' when it carries Greek letters. */
export function lineToSay(line: string): string {
  return hasGreek(line) ? '' : line
}

type Feedback = { kind: 'right' } | { kind: 'again' } | { kind: 'shown'; choice: string } | { kind: 'trouble' }

export default function ClassicalPractice({
  language, onClose, onSpeak, transport,
}: {
  language: ClassicalLanguage
  onClose: () => void
  /** Bede's own voice. Only fixed instruction lines are given to it. */
  onSpeak?: (text: string) => void
  transport: ClassicalPracticeTransport
}) {
  const { t } = useTranslation()
  const [lesson, setLesson] = useState<ClassicalLesson | null>(null)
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
  const say = useCallback((line: string) => {
    const spoken = lineToSay(line)
    if (spoken) speakRef.current?.(spoken)
  }, [])

  const load = useCallback(() => {
    const mine = ++loadId.current
    setLesson(null); setFailed(false); setStep('watch'); setIndex(0); setDone(false); setFeedback(null)
    transportRef.current.load()
      .then((l) => { if (mine === loadId.current) setLesson(l) })
      .catch(() => { if (mine === loadId.current) setFailed(true) })
  }, [])
  useEffect(() => { load(); return () => { loadId.current += 1 } }, [load])

  const watching = step === 'watch'
  const task: ClassicalTask | null = !lesson || done ? null
    : watching ? lesson.watch : step === 'together' ? lesson.together[index] : lesson.your_turn[index]
  const line = task ? lineFor(t, task, step, watching ? lesson?.watch.answer.choice : undefined) : ''

  useEffect(() => { if (line) say(line) }, [line, step, index, lesson, say])

  const next = () => {
    if (!lesson) return
    setFeedback(null)
    if (watching) { setStep('together'); setIndex(0); return }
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
      if (result.correct) { setFeedback({ kind: 'right' }); say(t('classicalPractice.right')) }
      else if (result.reveal) { setFeedback({ kind: 'shown', choice: result.reveal.choice }); say(t('classicalPractice.shown')) }
      else { setFeedback({ kind: 'again' }); say(t('classicalPractice.again')) }
    } catch {
      setFeedback({ kind: 'trouble' })
    } finally {
      setBusy(false)
    }
  }

  const title = t(`classicalPractice.title.${language}`)
  const textLang = language === 'greek' ? 'grc' : 'la'

  if (failed) {
    return (
      <RoutineShell title={title} step="watch" onClose={onClose}>
        <p role="alert" className="text-lg text-gray-700 text-center">{t('classicalPractice.loadTrouble')}</p>
        <button type="button" onClick={load} className={PRACTICE_PRIMARY}>{t('classicalPractice.tryAgain')}</button>
      </RoutineShell>
    )
  }
  if (!lesson) {
    return (
      <RoutineShell title={title} step="watch" onClose={onClose}>
        <p role="status" className="text-lg text-gray-600">{t('classicalPractice.loading')}</p>
      </RoutineShell>
    )
  }
  if (done || !task) {
    return (
      <RoutineShell title={title} step="your_turn" done onClose={onClose}>
        <p className="text-xl font-semibold text-navy-700 text-center">{t('classicalPractice.finished')}</p>
        <div className="flex flex-wrap justify-center gap-2">
          <button type="button" onClick={onClose} className={PRACTICE_PRIMARY}>{t('classicalPractice.backToBede')}</button>
          <button type="button" onClick={load} className={SECONDARY}>{t('classicalPractice.another')}</button>
        </div>
      </RoutineShell>
    )
  }

  const shownChoice = watching ? lesson.watch.answer.choice : feedback?.kind === 'shown' ? feedback.choice : undefined

  return (
    <RoutineShell title={title} step={step} onClose={onClose}>
      <p className="text-base text-gray-600 text-center">{t(`classicalPractice.lead.${step}`)}</p>
      <div className="flex flex-wrap items-center justify-center gap-2">
        <p className="text-xl font-medium text-navy-700 text-center" data-testid="classical-line">{line}</p>
        {onSpeak && lineToSay(line) && (
          <button
            type="button" onClick={() => say(line)}
            aria-label={t('classicalPractice.hearAgain')} title={t('classicalPractice.hearAgain')}
            className={`${PRACTICE_TARGET} rounded-xl border-2 border-sage-300 bg-white text-navy-700 flex items-center justify-center`}
          >
            <Volume2 aria-hidden="true" className="h-6 w-6" />
          </button>
        )}
      </div>

      <div className="flex flex-col items-center gap-1 text-center">
        <p lang={textLang} data-testid="classical-shown"
          className={`${task.kind === 'line' ? 'text-xl' : 'text-4xl'} font-semibold text-navy-800 break-words max-w-full`}>
          {task.shown}
        </p>
        {task.translit && <p className="text-base text-gray-600">{t('classicalPractice.sayIt', { translit: task.translit })}</p>}
        {task.ref && <p className="text-sm text-gray-500">{task.ref}</p>}
      </div>

      <div className="flex flex-col items-stretch gap-2 w-full" role="group" aria-label={t('classicalPractice.pickAnAnswer')}>
        {task.choices.map((choice) => {
          const revealed = shownChoice === choice
          return (
            <button
              key={choice} type="button" disabled={watching || busy || settled}
              onClick={() => send(choice)}
              data-revealed={revealed ? '' : undefined}
              className={`min-h-14 rounded-2xl border-4 px-4 py-2 text-lg font-medium text-navy-800 text-left ${
                revealed ? 'border-sage-700 bg-sage-50' : 'border-sage-200 bg-white'
              }`}
            >
              {choice}
              {revealed && <span className="ml-2 text-base font-medium text-sage-800">✓ {t('classicalPractice.thisOne')}</span>}
            </button>
          )
        })}
      </div>

      <div aria-live="polite" className="min-h-[2rem] text-center text-lg">
        {feedback?.kind === 'right' && <span className="font-medium text-sage-800">{t('classicalPractice.right')}</span>}
        {feedback?.kind === 'again' && <span className="text-navy-700">{t('classicalPractice.again')}</span>}
        {feedback?.kind === 'shown' && <span className="text-navy-700">{t('classicalPractice.shown')}</span>}
        {feedback?.kind === 'trouble' && <span role="alert" className="text-navy-700">{t('classicalPractice.checkTrouble')}</span>}
      </div>

      {(watching || settled) && (
        <button type="button" onClick={next} className={PRACTICE_PRIMARY}>
          {watching ? t('classicalPractice.letsTry') : t('classicalPractice.next')}
        </button>
      )}
    </RoutineShell>
  )
}

const SECONDARY = 'min-h-16 min-w-16 rounded-2xl border-2 border-sage-300 bg-white px-6 py-3 text-lg font-medium text-navy-700'
