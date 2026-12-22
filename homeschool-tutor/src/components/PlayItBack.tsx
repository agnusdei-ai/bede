import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Mic, Music, Square, X } from 'lucide-react'
import { useVoiceRecorder } from '../hooks/useVoiceRecorder'
import { fetchPlayBackMelody, sendPlayBackRecording, type PlayBackMelody, type PlayBackResult } from '../services/api'
import { PRACTICE_PRIMARY, PRACTICE_TARGET } from './practiceStyles'

/**
 * Play It Back, grades 3-12 (homeschool-api/services/play_back.py): hear a
 * short melody, then play or sing it back. The server makes the melody, hears
 * the recording and compares the notes; this screen records, plays the sounds
 * it is sent and lights each note the child got.
 *
 * The notes stay hidden until they are played back right (or the child asks to
 * see them), so it can be done by ear. There is no score, timer or streak,
 * nothing is kept, and a miss is never called "wrong".
 */

const MAX_RECORDING_MS = 12_000
const sound = (wav: string) => new Audio(`data:audio/wav;base64,${wav}`)

export default function PlayItBack({ token, studentName, onClose }: {
  token: string
  studentName: string
  onClose: () => void
}) {
  const { t } = useTranslation()
  const [melody, setMelody] = useState<PlayBackMelody | null>(null)
  const [result, setResult] = useState<PlayBackResult | null>(null)
  const [trouble, setTrouble] = useState<'load' | 'check' | 'mic' | null>(null)
  const [checking, setChecking] = useState(false)
  const [showNotes, setShowNotes] = useState(false)
  const playing = useRef<HTMLAudioElement | null>(null)
  const melodyRef = useRef(melody)
  melodyRef.current = melody
  const alive = useRef(true)

  const play = useCallback((wav: string) => {
    playing.current?.pause()
    playing.current = sound(wav)
    playing.current.play()?.catch(() => {})
  }, [])

  const load = useCallback(() => {
    playing.current?.pause()
    setMelody(null); setResult(null); setTrouble(null); setShowNotes(false)
    fetchPlayBackMelody(token, studentName)
      .then((m) => { if (alive.current) setMelody(m) })
      .catch(() => { if (alive.current) setTrouble('load') })
  }, [token, studentName])

  const check = useCallback((recording: Blob) => {
    const current = melodyRef.current
    if (!current || !alive.current) return
    setChecking(true)
    sendPlayBackRecording(token, studentName, current.melody_id, recording)
      .then((r) => {
        if (!alive.current || melodyRef.current !== current) return
        setResult(r)
        if (r.cheer) play(r.cheer)
      })
      .catch(() => { if (alive.current) setTrouble('check') })
      .finally(() => { if (alive.current) setChecking(false) })
  }, [token, studentName, play])

  const recorder = useVoiceRecorder({
    maxDurationMs: MAX_RECORDING_MS,
    onComplete: check,
    onError: () => setTrouble('mic'),
    trackLevel: false,
    rawSound: true,
  })
  const stopRef = useRef(recorder.stopRecording)
  stopRef.current = recorder.stopRecording

  useEffect(() => {
    alive.current = true
    load()
    return () => { alive.current = false; playing.current?.pause(); void stopRef.current() }
  }, [load])

  const record = () => {
    playing.current?.pause()
    setResult(null); setTrouble(null)
    void recorder.startRecording()
  }

  const got = result?.right ? melody?.notes.length ?? 0 : result?.matched ?? 0

  return (
    <div role="dialog" aria-modal="true" aria-label={t('playBack.title')} className="fixed inset-0 z-40 flex flex-col bg-parchment-50">
      <header className="flex items-center gap-2 border-b border-sage-200 bg-white py-2 pl-3 pr-[max(3.75rem,calc(1rem_+_44px))]">
        <h2 className="min-w-0 grow break-words text-base font-semibold text-navy-700">{t('playBack.title')}</h2>
        <button
          type="button" onClick={onClose} aria-label={t('routine.back')} title={t('routine.back')}
          className={`${PRACTICE_TARGET} flex items-center justify-center rounded-lg text-gray-500 hover:bg-gray-100`}
        >
          <X size={20} />
        </button>
      </header>
      <div className="flex-1 overflow-auto px-4 py-4">
        <div className="mx-auto flex max-w-xl flex-col items-center gap-4">
          {!melody && !trouble && <p role="status" className="text-lg text-gray-600">{t('playBack.loading')}</p>}
          {trouble === 'load' && (
            <>
              <p role="alert" className="text-center text-lg text-gray-700">{t('playBack.loadTrouble')}</p>
              <button type="button" onClick={load} className={PRACTICE_PRIMARY}>{t('playBack.tryAgain')}</button>
            </>
          )}
          {melody && (
            <>
              <p className="text-center text-base text-gray-600">{t('playBack.lead')}</p>
              <ol className="flex flex-wrap justify-center gap-2" aria-label={t('playBack.notes')}>
                {melody.notes.map((note, i) => {
                  const lit = i < got
                  return (
                    <li
                      key={i}
                      data-lit={lit ? '' : undefined}
                      style={{ transitionDelay: `${i * 140}ms` }}
                      className={`flex h-14 w-14 items-center justify-center rounded-full border-4 text-lg font-semibold transition-all duration-300 ${
                        lit ? 'scale-110 border-amber-400 bg-amber-100 text-navy-800' : 'border-sage-200 bg-white text-gray-500'
                      }`}
                    >
                      {lit || showNotes ? note : '♪'}
                    </li>
                  )
                })}
              </ol>

              <div className="flex flex-wrap justify-center gap-2">
                <button type="button" onClick={() => play(melody.sound)} disabled={recorder.isRecording} className={SECONDARY}>
                  <Music aria-hidden="true" className="mr-2 inline h-5 w-5" />{t('playBack.hear')}
                </button>
                {recorder.isRecording ? (
                  <button type="button" onClick={() => void recorder.stopRecording()} className={PRACTICE_PRIMARY}>
                    <Square aria-hidden="true" className="mr-2 inline h-5 w-5" />{t('playBack.done')}
                  </button>
                ) : (
                  <button type="button" onClick={record} disabled={checking} className={PRACTICE_PRIMARY}>
                    <Mic aria-hidden="true" className="mr-2 inline h-5 w-5" />{t('playBack.record')}
                  </button>
                )}
              </div>

              <div aria-live="polite" className="min-h-[3rem] text-center text-lg text-navy-700">
                {recorder.isRecording && <p>{t('playBack.listening')}</p>}
                {checking && <p>{t('playBack.checking')}</p>}
                {result?.right && (
                  <p className="text-2xl font-semibold text-navy-800">
                    <span aria-hidden="true" className="mr-2 inline-block motion-safe:animate-bounce">✨</span>
                    {t('playBack.right')}
                    <span aria-hidden="true" className="ml-2 inline-block motion-safe:animate-bounce">🎶</span>
                  </p>
                )}
                {result && !result.right && !result.heard && <p>{t('playBack.notHeard')}</p>}
                {result && !result.right && result.heard && (
                  <p>
                    {result.matched > 0 ? t('playBack.some', { count: result.matched }) : t('playBack.start')}
                    {result.next_note && ` ${t('playBack.next', { note: result.next_note })}`}
                  </p>
                )}
                {trouble === 'check' && <p role="alert">{t('playBack.checkTrouble')}</p>}
                {trouble === 'mic' && <p role="alert">{t('playBack.micTrouble')}</p>}
              </div>

              <div className="flex flex-wrap justify-center gap-2">
                {!showNotes && !result?.right && (
                  <button type="button" onClick={() => setShowNotes(true)} className={SECONDARY}>{t('playBack.showNotes')}</button>
                )}
                <button type="button" onClick={load} disabled={recorder.isRecording} className={SECONDARY}>{t('playBack.another')}</button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

const SECONDARY = 'min-h-16 min-w-16 rounded-2xl border-2 border-sage-300 bg-white px-6 py-3 text-lg font-medium text-navy-700 disabled:opacity-50'
