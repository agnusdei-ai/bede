import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Volume2, VolumeX } from 'lucide-react'
import type { InstrumentLesson, InstrumentPracticeTransport, InstrumentTask } from '../services/instrumentPracticeTypes'
import RoutineShell, { type RoutineStep } from './routine/RoutineShell'
import { PRACTICE_PRIMARY, PRACTICE_TARGET } from './practiceStyles'
import MusicKeyboard from './MusicKeyboard'
import { PhraseStaff } from './MusicStaff'
import { playKey, playPhrase, stopAllTones, toneSupported } from '../utils/instrumentTones'
import { setVoiceGuard } from '../utils/toneEngine'

/**
 * Instrument Practice, kindergarten to grade 12
 * (homeschool-api/services/instrument_practice.py): a keyboard on the screen
 * whose keys sound tones the app makes itself. Watch one phrase shown and
 * sounded, play one Together with the next key lit, then play three on your
 * own.
 *
 * The server builds every phrase from its fixed tables and checks every
 * answer; this screen draws what it is sent. What it sends back is the list of
 * keys played, in order, and nothing else: no timing, no length of a press, no
 * speed. A wrong key sounds as itself, which is how an instrument works, and
 * is named plainly with no scolding. Every note of a phrase is the same
 * length. It never listens: no microphone, no recording, no pitch detection.
 *
 * Sound is never required. With sound off, or on a device that cannot make
 * tones, the keys still light and are still answered, and a row of key names
 * offers the same phrase to answer by naming the keys in order.
 *
 * The tone engine plays only within a moment of a tap, so every sound here is
 * started inside the tap handler. The only voice is Bede's, through `onSpeak`:
 * only the round's own server-written lines, never the keys the student played.
 */

type Feedback =
  | { kind: 'right' }
  | { kind: 'again'; played: string[] }
  | { kind: 'shown'; keys: string[]; why: string }
  | { kind: 'trouble' }

/** The words Bede reads for a phrase: its lines, then the question. */
export function spokenText(task: InstrumentTask): string {
  return [...task.lines, task.question].join(' ')
}

export default function InstrumentPractice({
  onClose, onSpeak, transport, voice,
}: {
  onClose: () => void
  /** Reads a line aloud, in Bede's own voice. Absent: nothing is spoken. */
  onSpeak?: (text: string) => void
  transport: InstrumentPracticeTransport
  /** Bede's voice, so a tone stops it and never plays over it. */
  voice?: { stop: () => void; isSpeaking: () => boolean }
}) {
  const { t } = useTranslation()
  const [lesson, setLesson] = useState<InstrumentLesson | null>(null)
  const [failed, setFailed] = useState(false)
  const [step, setStep] = useState<RoutineStep>('watch')
  const [index, setIndex] = useState(0)
  const [done, setDone] = useState(false)
  const [feedback, setFeedback] = useState<Feedback | null>(null)
  const [played, setPlayed] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [soundOn, setSoundOn] = useState(true)
  const [soundTrouble, setSoundTrouble] = useState(false)
  const [playing, setPlaying] = useState<string | null>(null)
  const [wrongKey, setWrongKey] = useState<string | null>(null)
  const loadId = useRef(0)
  const transportRef = useRef(transport)
  transportRef.current = transport
  const speakRef = useRef(onSpeak)
  speakRef.current = onSpeak
  const phraseRef = useRef<{ cancel: () => void } | null>(null)

  useEffect(() => {
    setVoiceGuard(voice ?? null)
    return () => { setVoiceGuard(null) }
  }, [voice])

  // Nothing keeps sounding after the screen closes.
  useEffect(() => () => { phraseRef.current?.cancel(); stopAllTones() }, [])

  const reset = () => {
    phraseRef.current?.cancel(); phraseRef.current = null
    setPlayed([]); setFeedback(null); setPlaying(null); setWrongKey(null)
  }

  const load = useCallback(() => {
    const mine = ++loadId.current
    setLesson(null); setFailed(false); setStep('watch'); setIndex(0); setDone(false)
    reset()
    transportRef.current.load()
      .then((l) => { if (mine === loadId.current) setLesson(l) })
      .catch(() => { if (mine === loadId.current) setFailed(true) })
  }, [])

  useEffect(() => { load(); return () => { loadId.current += 1 } }, [load])

  const task: InstrumentTask | null = !lesson || done ? null
    : step === 'watch' ? lesson.watch
      : step === 'together' ? lesson.together[index] : lesson.your_turn[index]
  const watching = step === 'watch'
  const line = task ? spokenText(task) : ''

  useEffect(() => { if (line) speakRef.current?.(line) }, [line, step, index, lesson])

  const next = () => {
    if (!lesson) return
    reset()
    if (step === 'watch') { setStep('together'); setIndex(0); return }
    const list = step === 'together' ? lesson.together : lesson.your_turn
    if (index + 1 < list.length) { setIndex(index + 1); return }
    if (step === 'together') { setStep('your_turn'); setIndex(0); return }
    setDone(true)
  }

  const settled = feedback?.kind === 'right' || feedback?.kind === 'shown'
  const wordsOf = (id: string) => task?.keyboard.keys.find((k) => k.id === id)?.words ?? id

  /** Plays a phrase and lights its keys, inside the tap that asked for it. */
  const hear = (ids: string[]) => {
    phraseRef.current?.cancel()
    const handle = playPhrase(ids, (i) => setPlaying(ids[i]), !soundOn)
    phraseRef.current = handle
    handle.played.then((ok) => {
      if (phraseRef.current !== handle) return
      setPlaying(null)
      if (!ok && soundOn) setSoundTrouble(true)
    })
  }

  const submit = async (keys: string[]) => {
    if (!lesson || !task) return
    setBusy(true)
    try {
      const result = await transportRef.current.answer(lesson.lesson_id, step as 'together' | 'your_turn', index, keys)
      if (result.correct) {
        setFeedback({ kind: 'right' }); speakRef.current?.(t('instrumentPractice.right'))
      } else if (result.reveal) {
        setFeedback({ kind: 'shown', keys: result.reveal.keys, why: result.reveal.why })
        // The server's own words for the keys, never the keys the student played.
        const revealLine = `${t('instrumentPractice.shown')} ${result.reveal.why}`
        speakRef.current?.(revealLine)
        setPlayed([])
      } else {
        setFeedback({ kind: 'again', played: keys }); setPlayed([])
        speakRef.current?.(t('instrumentPractice.again'))
      }
    } catch {
      // Not checked, so not counted; the student can play it again.
      setFeedback({ kind: 'trouble' }); setPlayed([])
    } finally {
      setBusy(false)
    }
  }

  /** One key pressed, by touching it or by naming it. Sounds as itself. */
  const press = (id: string) => {
    if (!task || watching || busy || settled) return
    if (soundOn && toneSupported()) {
      // Started here, inside the tap, which is when the engine will play.
      void playKey(id).then((ok) => { if (!ok) setSoundTrouble(true) })
    }
    setFeedback(null)
    if (step === 'together' && task.guide) {
      const expected = task.guide[played.length]
      if (id !== expected) { setWrongKey(id); return }
    }
    setWrongKey(null)
    const keys = [...played, id]
    setPlayed(keys)
    if (keys.length >= task.count) void submit(keys)
  }

  const startOver = () => { setPlayed([]); setWrongKey(null); setFeedback(null) }

  const title = t('instrumentPractice.title')

  if (failed) {
    return (
      <RoutineShell title={title} step="watch" onClose={onClose}>
        <p role="alert" className="text-lg text-gray-700 text-center">{t('instrumentPractice.loadTrouble')}</p>
        <button type="button" onClick={load} className={PRACTICE_PRIMARY}>{t('instrumentPractice.tryAgain')}</button>
      </RoutineShell>
    )
  }
  if (!lesson) {
    return (
      <RoutineShell title={title} step="watch" onClose={onClose}>
        <p role="status" className="text-lg text-gray-600">{t('instrumentPractice.loading')}</p>
      </RoutineShell>
    )
  }
  if (done || !task) {
    return (
      <RoutineShell title={title} step="your_turn" done onClose={onClose}>
        <p className="text-xl font-semibold text-navy-700 text-center">{t('instrumentPractice.finished')}</p>
        <div className="flex flex-wrap justify-center gap-2">
          <button type="button" onClick={onClose} className={PRACTICE_PRIMARY}>{t('instrumentPractice.backToBede')}</button>
          <button type="button" onClick={load} className={SECONDARY}>{t('instrumentPractice.another')}</button>
        </div>
      </RoutineShell>
    )
  }

  const shownKeys = feedback?.kind === 'shown' ? feedback.keys : null
  const hearIds = watching ? task.guide : shownKeys
  const guide = !watching && step === 'together' && !settled && task.guide ? task.guide[played.length] : undefined
  const lit = shownKeys ?? (playing ? [playing] : guide ? [guide] : [])
  const why = watching ? task.why : feedback?.kind === 'shown' ? feedback.why : undefined
  const noSoundNotice = !toneSupported() ? t('instrumentPractice.soundUnsupported')
    : !soundOn ? t('instrumentPractice.soundOffNotice')
      : soundTrouble ? t('instrumentPractice.soundBlocked') : null
  const showPad = !!noSoundNotice || task.keyboard.black

  return (
    <RoutineShell title={title} step={step} onClose={onClose}>
      <p className="text-base text-gray-600 text-center">{t(`instrumentPractice.lead.${step}`)}</p>
      {task.lines.length > 0 && (
        <div className="w-full rounded-2xl border-2 border-sage-200 bg-white px-4 py-3 text-lg text-navy-800" data-testid="instrument-lines">
          {task.lines.map((l, i) => <p key={i}>{l}</p>)}
        </div>
      )}
      <div className="flex w-full justify-center rounded-2xl border-2 border-sage-200 bg-white px-3 py-3" data-testid="instrument-figure">
        {task.figure.type === 'names' ? (
          <ol
            aria-label={t('instrumentPractice.figure.names')}
            className="flex w-full flex-wrap items-center justify-center gap-2" data-testid="instrument-names"
          >
            {task.figure.words.map((w, i) => (
              <li
                key={i}
                className="flex h-14 min-w-14 items-center justify-center rounded-xl border-2 border-navy-300 bg-white px-3 text-2xl font-semibold text-navy-800"
              >
                {w}
              </li>
            ))}
          </ol>
        ) : <PhraseStaff figure={task.figure} />}
      </div>
      <div className="flex w-full flex-wrap items-center justify-center gap-2">
        <p className="min-w-0 flex-1 text-xl font-medium text-navy-700 text-center" data-testid="instrument-question">{task.question}</p>
        {onSpeak && (
          <button
            type="button" onClick={() => speakRef.current?.(line)}
            aria-label={t('instrumentPractice.hearAgain')} title={t('instrumentPractice.hearAgain')}
            className={`${PRACTICE_TARGET} rounded-xl border-2 border-sage-300 bg-white text-navy-700 flex items-center justify-center`}
          >
            <Volume2 aria-hidden="true" className="h-6 w-6" />
          </button>
        )}
      </div>

      <div className="flex w-full flex-wrap items-center justify-center gap-2">
        {hearIds && (
          <button type="button" onClick={() => hear(hearIds)} className={SECONDARY} data-testid="instrument-hear">
            {t('instrumentPractice.hearPhrase')}
          </button>
        )}
        <button
          type="button" aria-pressed={soundOn} onClick={() => { setSoundOn(!soundOn); if (soundOn) { phraseRef.current?.cancel(); stopAllTones() } }}
          className={`${PRACTICE_TARGET} inline-flex items-center justify-center gap-2 rounded-xl border-2 border-sage-300 bg-white px-3 text-base font-medium text-navy-700`}
          data-testid="instrument-sound-toggle"
        >
          {soundOn ? <Volume2 aria-hidden="true" className="h-5 w-5" /> : <VolumeX aria-hidden="true" className="h-5 w-5" />}
          {soundOn ? t('instrumentPractice.soundOn') : t('instrumentPractice.soundOff')}
        </button>
      </div>
      {noSoundNotice && <p role="status" className="text-center text-base text-navy-700" data-testid="instrument-no-sound">{noSoundNotice}</p>}

      <MusicKeyboard keyboard={task.keyboard} lit={lit} onPress={press} disabled={watching || busy || settled} />

      {showPad && (
        <div role="group" aria-label={t('instrumentPractice.namePad')} className="flex w-full flex-wrap justify-center gap-2" data-testid="instrument-pad">
          {task.keyboard.keys.map((key) => (
            <button
              key={key.id} type="button" data-pad-key={key.id}
              disabled={watching || busy || settled} onClick={() => press(key.id)}
              aria-label={key.words}
              className={`${PRACTICE_TARGET} rounded-xl border-2 border-sage-300 bg-white px-3 text-lg font-medium text-navy-800`}
            >
              {key.label}
            </button>
          ))}
        </div>
      )}

      {!watching && (
        <div className="flex w-full flex-wrap items-center justify-center gap-2">
          <p aria-live="polite" className="text-base text-gray-700" data-testid="instrument-played">
            {played.length > 0 ? t('instrumentPractice.played', { names: played.map(wordsOf).join(', ') }) : ''}
          </p>
          {played.length > 0 && !settled && !busy && (
            <button type="button" onClick={startOver} className={SECONDARY}>{t('instrumentPractice.startOver')}</button>
          )}
        </div>
      )}

      <div aria-live="polite" className="min-h-[2rem] text-center text-lg">
        {feedback?.kind === 'right' && <span className="font-medium text-sage-800">{t('instrumentPractice.right')}</span>}
        {feedback?.kind === 'again' && (
          <span className="text-navy-700">
            {t('instrumentPractice.played', { names: feedback.played.map(wordsOf).join(', ') })} {t('instrumentPractice.again')}
          </span>
        )}
        {feedback?.kind === 'shown' && <span className="text-navy-700">{t('instrumentPractice.shown')}</span>}
        {feedback?.kind === 'trouble' && <span role="alert" className="text-navy-700">{t('instrumentPractice.checkTrouble')}</span>}
        {wrongKey && !feedback && <span className="text-navy-700" data-testid="instrument-guide-miss">{t('instrumentPractice.togetherMiss', { key: wordsOf(wrongKey) })}</span>}
      </div>
      {why && <p className="text-base text-gray-700 text-center" data-testid="instrument-why">{why}</p>}

      {(watching || settled) && (
        <button type="button" onClick={next} className={PRACTICE_PRIMARY}>
          {watching ? t('instrumentPractice.letsTry') : t('instrumentPractice.next')}
        </button>
      )}
    </RoutineShell>
  )
}

const SECONDARY = 'min-h-14 min-w-14 rounded-2xl border-2 border-sage-300 bg-white px-5 py-2 text-lg font-medium text-navy-700'
