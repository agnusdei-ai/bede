import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Eye, Keyboard, Mic, Paperclip, Pause, PenLine, Play, RotateCcw, Square, Volume2, X } from 'lucide-react'

import { useHybridVoiceInput } from '../hooks/useHybridVoiceInput'
import {
  appendHeard, MAX_ATTEMPT_CHARS,
  type Comparison, type OratorTransport, type StudioPassage, type StudioPassageSummary, type StudioTurn,
} from '../services/oratorsStudioTypes'
import {
  AIDS, applyAid, elapsedLabel, isMine, OWN_FILE_MAX_BYTES, ownFileKind, speechLanguage, type Aid,
} from '../utils/oratorAids'
import { ShakespeareArt } from './StudioArt'

type Stage = 'choose' | 'part' | 'rehearse' | 'finished'

/** The order the passage list is grouped in, after the suggested passage. */
const GROUPS: readonly StudioPassageSummary['kind'][] = ['shakespeare', 'scene', 'poem', 'parent', 'prayer', 'scripture']

/** What Bede reads aloud for a turn: the passage's own fixed lines, and
 * nothing the child said or typed. */
export function turnText(turn: StudioTurn): string {
  return turn.lines.join(' ')
}

/** A file's bytes as base64, for the request. */
function fileBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',', 2)[1] ?? '')
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(file)
  })
}

function newRehearsalId(): string {
  try {
    return crypto.randomUUID()
  } catch {
    return `r-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
  }
}

const BUTTON = 'inline-flex min-h-[44px] items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50'
const PRIMARY = `${BUTTON} bg-navy-600 text-white hover:bg-navy-700`
const SECONDARY = `${BUTTON} border border-navy-300 bg-white text-navy-700 hover:bg-navy-50`

/**
 * Orator's Studio: a student (grades 3-12) rehearses a passage to say aloud
 * by heart. For a scene, the child takes one part and Bede reads the others
 * in Bede's own voice; with no working voice the other parts are on screen
 * and the rehearsal goes on.
 *
 * Help, never a verdict. The time counts up and is never a target. The
 * memorization aids (first letters, blanks, hidden, "Show a line") are the
 * child's choice. "Check my words" lines the child's words up with the
 * passage and marks missed, swapped and extra words plainly; it gives no
 * count, score or percentage, says nothing about how the passage was spoken,
 * and says that transcription is imperfect. Prayer and Scripture are not
 * checked at all (the server refuses), and nothing the child says is kept.
 */
export default function OratorsStudio({ token, transport, onClose, onSpeak }: {
  /** For the voice input only; every passage request goes through `transport`. */
  token: string
  transport: OratorTransport
  onClose: () => void
  /** Bede's own voice (SocraticChat's speakInBedesVoice); absent when it cannot speak. */
  onSpeak?: (text: string) => void
}) {
  const { t, i18n } = useTranslation()
  const [library, setLibrary] = useState<{ suggested: string | null; passages: StudioPassageSummary[] } | null>(null)
  const [failed, setFailed] = useState(false)
  const [passage, setPassage] = useState<StudioPassage | null>(null)
  const [opening, setOpening] = useState<string | null>(null)
  const [part, setPart] = useState<string | null>(null)
  const [stage, setStage] = useState<Stage>('choose')
  const [turn, setTurn] = useState(0)
  const [aid, setAid] = useState<Aid>('full')
  const [revealed, setRevealed] = useState<Record<number, number>>({})
  const [attempt, setAttempt] = useState('')
  const [result, setResult] = useState<Comparison | null>(null)
  const [checking, setChecking] = useState(false)
  const [checkFailed, setCheckFailed] = useState(false)
  const [seconds, setSeconds] = useState(0)
  const [paused, setPaused] = useState(false)
  // The student's own passage: typed, pasted or read from a file they add.
  // It lives only here and goes with each check; nothing keeps it.
  const [ownOpen, setOwnOpen] = useState(false)
  const [ownText, setOwnText] = useState('')
  const [ownFaith, setOwnFaith] = useState(false)
  const [ownNote, setOwnNote] = useState<string | null>(null)
  const [ownBusy, setOwnBusy] = useState(false)
  const ownUsedRef = useRef('')
  // The words box: shown when the student chooses to type, when there is no
  // microphone, or once their spoken words are in it.
  const [typing, setTyping] = useState(false)
  // Words just heard are checked straight away: one step fewer.
  const [autoCheck, setAutoCheck] = useState(false)
  // Bumped by every (re)start, so "Start again from the top" reads the other
  // part's opening line again even though the turn is already 0.
  const [run, setRun] = useState(0)
  const rehearsalIdRef = useRef(newRehearsalId())
  // Whether any of this attempt was spoken, for the grown-ups' observation
  // (entry 56). Only the mode is sent, never what was said.
  const spokenRef = useRef(false)
  const onSpeakRef = useRef(onSpeak)
  onSpeakRef.current = onSpeak
  // A caller may build its transport on every render; the screen asks for
  // the library once, on opening, whatever object it is handed.
  const transportRef = useRef(transport)
  transportRef.current = transport

  const voice = useHybridVoiceInput({
    token,
    language: passage ? speechLanguage(passage.lang) : i18n.language === 'es' ? 'es-MX' : 'en-US',
    onFinal: (heard) => { spokenRef.current = true; setAttempt((prev) => appendHeard(prev, heard)); setAutoCheck(true) },
  })
  const stopVoiceRef = useRef(voice.stop)
  stopVoiceRef.current = voice.stop
  useEffect(() => () => stopVoiceRef.current(), [])

  useEffect(() => {
    let live = true
    transportRef.current.passages()
      .then((lib) => { if (live) setLibrary(lib) })
      .catch(() => { if (live) setFailed(true) })
    return () => { live = false }
  }, [])

  // The time only ever counts up, and only while rehearsing.
  useEffect(() => {
    if (stage !== 'rehearse' || paused) return
    const id = window.setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => window.clearInterval(id)
  }, [stage, paused])

  const turns = passage?.turns ?? []
  const current = turns[turn]
  const mine = current ? isMine(current.speaker, part) : false

  /** The one place this screen speaks: a turn of the passage, in Bede's voice. */
  const speakTurn = useCallback((index: number) => {
    const target = passage?.turns[index]
    if (target) onSpeakRef.current?.(turnText(target))
  }, [passage])

  // Another part's line is read aloud by Bede when it comes up.
  useEffect(() => {
    if (stage === 'rehearse' && current && !mine) speakTurn(turn)
  }, [stage, turn, current, mine, speakTurn, run])

  const resetTurn = () => {
    voice.stop()
    setAttempt(''); setResult(null); setCheckFailed(false); setTyping(false); setAutoCheck(false)
    spokenRef.current = false
  }

  const begin = (p: StudioPassage, chosenPart: string | null) => {
    setPassage(p); setPart(chosenPart); setTurn(0); setRevealed({}); setSeconds(0); setPaused(false)
    // A prayer is shown in full; the aids are not offered for it.
    if (!p.aids) setAid('full')
    setRun((n) => n + 1)
    rehearsalIdRef.current = newRehearsalId()
    resetTurn()
    setStage('rehearse')
  }

  const choose = async (id: string) => {
    setOpening(id)
    try {
      const p = await transportRef.current.passage(id)
      if (p.parts.length > 0) { setPassage(p); setPart(null); setStage('part') } else begin(p, null)
    } catch {
      setFailed(true)
    } finally {
      setOpening(null)
    }
  }

  const check = async () => {
    if (!passage || !attempt.trim()) return
    setChecking(true); setCheckFailed(false)
    try {
      const own = passage.kind === 'own' ? ownUsedRef.current : undefined
      setResult(await transportRef.current.compare(passage.id, turn, attempt, own, {
        aid: passage.aids ? aid : 'full',
        linesShown: revealed[turn] ?? 0,
        mode: spokenRef.current ? 'spoken' : 'typed',
        rehearsalId: rehearsalIdRef.current,
      }))
    } catch {
      setCheckFailed(true)
    } finally {
      setChecking(false)
    }
  }

  const checkRef = useRef(check)
  checkRef.current = check
  useEffect(() => {
    if (autoCheck && attempt.trim()) { setAutoCheck(false); void checkRef.current() }
  }, [autoCheck, attempt])

  const addFile = async (file: File | undefined) => {
    if (!file) return
    const kind = ownFileKind(file)
    if (!kind) { setOwnNote(t('oratorsStudio.ownFileKind')); return }
    if (file.size > OWN_FILE_MAX_BYTES[kind]) { setOwnNote(t('oratorsStudio.ownFileTooBig')); return }
    setOwnBusy(true); setOwnNote(t('oratorsStudio.ownReading'))
    try {
      const read = await transportRef.current.readFile(kind, await fileBase64(file))
      if (read.text) { setOwnText(read.text); setOwnNote(t('oratorsStudio.ownReadDone')) } else setOwnNote(read.message ?? t('oratorsStudio.ownFileFailed'))
    } catch {
      setOwnNote(t('oratorsStudio.ownFileFailed'))
    } finally {
      setOwnBusy(false)
    }
  }

  const useOwn = async () => {
    if (!ownText.trim()) return
    setOwnBusy(true); setOwnNote(null)
    try {
      const made = await transportRef.current.ownPassage(ownText, ownFaith)
      if (!made.passage) { setOwnNote(made.message ?? t('oratorsStudio.ownFailed')); return }
      ownUsedRef.current = ownText
      if (made.passage.parts.length > 0) { setPassage(made.passage); setPart(null); setStage('part') } else begin(made.passage, null)
    } catch {
      setOwnNote(t('oratorsStudio.ownFailed'))
    } finally {
      setOwnBusy(false)
    }
  }

  const next = () => {
    resetTurn()
    if (turn + 1 < turns.length) { setTurn(turn + 1); return }
    if (passage) transportRef.current.finish(passage.id, rehearsalIdRef.current).catch(() => {})
    setStage('finished')
  }

  // The passages under plain headings, the suggested one first, so a long
  // list reads as a few short ones.
  const groups = useMemo(() => {
    if (!library) return []
    const s = library.suggested
    const out: { key: string; passages: StudioPassageSummary[] }[] = []
    const suggested = library.passages.filter((p) => p.id === s)
    if (suggested.length) out.push({ key: 'suggested', passages: suggested })
    for (const kind of GROUPS) {
      const these = library.passages.filter((p) => p.kind === kind && p.id !== s)
      if (these.length) out.push({ key: kind, passages: these })
    }
    return out
  }, [library])

  // Each step opens at its top: a passage chosen far down the list must not
  // open its rehearsal scrolled past the title.
  const scrollRef = useRef<HTMLDivElement>(null)
  useEffect(() => { scrollRef.current?.scrollTo?.({ top: 0 }) }, [stage, passage])

  // The result of a check appears below the box; bring it into view.
  const resultRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (result) resultRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'nearest' })
  }, [result])

  const speakerLabel = (speaker: string | null) => (speaker === 'All' ? t('oratorsStudio.everyone') : speaker ?? '')

  const shownLine = (line: string, index: number, turnIndex: number, isChilds: boolean) => {
    if (!isChilds) return line
    if (index < (revealed[turnIndex] ?? 0)) return line
    return applyAid(line, aid)
  }

  let body: React.ReactNode
  if (failed) {
    body = <p className="text-sm text-gray-700" role="alert">{t('oratorsStudio.loadFailed')}</p>
  } else if (!library) {
    body = <p className="text-sm text-gray-500">{t('oratorsStudio.loading')}</p>
  } else if (stage === 'choose') {
    body = (
      <>
        {/* Shakespeare in pencil beside how it works, in three short steps. */}
        <div className="mb-4 flex flex-col items-center gap-4 sm:flex-row sm:items-start">
          <ShakespeareArt />
          <section className="w-full flex-1 rounded-xl border border-sage-200 bg-white p-3" data-testid="orator-how">
            <h3 className="mb-1 text-sm font-semibold text-navy-800">{t('oratorsStudio.howTitle')}</h3>
            <ol className="list-decimal space-y-0.5 pl-5 text-sm text-gray-700">
              <li>{t('oratorsStudio.how1')}</li>
              <li>{t('oratorsStudio.how2')}</li>
              <li>{t('oratorsStudio.how3')}</li>
            </ol>
          </section>
        </div>
        {/* The student's own passage: typed, pasted, or read from a file. */}
        <section className="mb-4" data-testid="orator-own">
          {!ownOpen ? (
            <button type="button" onClick={() => setOwnOpen(true)} className={SECONDARY}>
              <PenLine size={16} aria-hidden="true" /> {t('oratorsStudio.ownOpen')}
            </button>
          ) : (
            <div className="rounded-xl border border-sage-200 bg-white p-3">
              <label htmlFor="orator-own-text" className="block text-sm font-medium text-gray-800">{t('oratorsStudio.ownLabel')}</label>
              <textarea
                id="orator-own-text" value={ownText} rows={6} maxLength={4000}
                onChange={(e) => { setOwnText(e.target.value.slice(0, 4000)); setOwnNote(null) }}
                className="mt-1 w-full rounded-xl border border-gray-300 p-3 text-base"
              />
              <p className="mt-1 text-xs text-gray-600">{t('oratorsStudio.ownHint')}</p>
              {/* A prayer or Scripture is for praying and pondering: shown in
                  full, never checked word by word. */}
              <label className="mt-2 flex min-h-[44px] items-center gap-2 text-sm text-gray-800">
                <input type="checkbox" checked={ownFaith} onChange={(e) => setOwnFaith(e.target.checked)} className="h-5 w-5" />
                {t('oratorsStudio.ownFaith')}
              </label>
              <div className="mt-2 flex flex-wrap gap-2">
                <button type="button" onClick={useOwn} disabled={ownBusy || !ownText.trim()} className={PRIMARY}>
                  {t('oratorsStudio.ownUse')}
                </button>
                <label className={`${SECONDARY} cursor-pointer ${ownBusy ? 'pointer-events-none opacity-50' : ''}`}>
                  <Paperclip size={16} aria-hidden="true" /> {t('oratorsStudio.ownFile')}
                  <input
                    type="file" className="sr-only" accept=".txt,.pdf,image/jpeg,image/png,text/plain,application/pdf"
                    disabled={ownBusy} data-testid="orator-own-file"
                    onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; void addFile(f) }}
                  />
                </label>
              </div>
              {ownNote && <p className="mt-2 text-sm text-gray-700" role="status">{ownNote}</p>}
            </div>
          )}
        </section>
        <h3 className="mb-2 text-base font-semibold text-navy-800">{t('oratorsStudio.choose')}</h3>
        <div className="space-y-4" data-testid="orator-passages">
          {groups.map((g) => (
            <section key={g.key} aria-labelledby={`orator-group-${g.key}`}>
              <h4 id={`orator-group-${g.key}`} className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-sage-700">
                {t(`oratorsStudio.group.${g.key}`)}
              </h4>
              <ul className="space-y-2">
                {g.passages.map((p) => (
                  <li key={p.id}>
                    <button
                      type="button" onClick={() => choose(p.id)} disabled={opening !== null}
                      className="w-full min-h-[44px] rounded-xl border border-sage-200 bg-white px-4 py-3 text-left hover:bg-sage-50 disabled:opacity-60"
                    >
                      <span className="block font-semibold text-navy-800 [overflow-wrap:anywhere]">{p.title}</span>
                      <span className="block text-sm text-gray-600 [overflow-wrap:anywhere]">{p.source}</span>
                      <span className="mt-1 flex flex-wrap gap-1.5 text-xs">
                        <span className="rounded-full bg-parchment-100 px-2 py-0.5 text-gray-700">{t(`oratorsStudio.kind.${p.kind}`)}</span>
                        {p.id === library.suggested && (
                          <span className="rounded-full bg-sage-100 px-2 py-0.5 text-sage-800">{t('oratorsStudio.suggested')}</span>
                        )}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      </>
    )
  } else if (stage === 'part' && passage) {
    body = (
      <>
        <h3 className="text-lg font-semibold text-navy-800 [overflow-wrap:anywhere]">{passage.title}</h3>
        <p className="mb-3 text-sm text-gray-600">{passage.source}</p>
        <p className="font-medium text-gray-800">{t('oratorsStudio.choosePart')}</p>
        <p className="mb-3 text-sm text-gray-600">{t('oratorsStudio.choosePartHint')}</p>
        <div className="flex flex-wrap gap-2" data-testid="orator-parts">
          {passage.parts.map((name) => (
            <button key={name} type="button" onClick={() => begin(passage, name)} className={SECONDARY}>{name}</button>
          ))}
        </div>
        <button type="button" onClick={() => setStage('choose')} className={`mt-4 ${SECONDARY}`}>{t('oratorsStudio.back')}</button>
      </>
    )
  } else if (stage === 'finished' && passage) {
    body = (
      <div role="status">
        <p className="mb-4 text-base font-medium text-navy-800 [overflow-wrap:anywhere]">
          {t('oratorsStudio.finishedTitle', { title: passage.title })}
        </p>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => begin(passage, part)} className={SECONDARY}>{t('oratorsStudio.again')}</button>
          <button type="button" onClick={() => { setPassage(null); setStage('choose') }} className={SECONDARY}>{t('oratorsStudio.another')}</button>
          <button type="button" onClick={onClose} className={PRIMARY}>{t('oratorsStudio.backToBede')}</button>
        </div>
      </div>
    )
  } else if (passage && current) {
    const multi = passage.parts.length > 0
    const hiddenLeft = passage.aids && mine && aid !== 'full' && (revealed[turn] ?? 0) < current.lines.length
    // Prayer and Scripture (the passages never checked) show no clock.
    const showTimer = passage.checks
    body = (
      <>
        <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <h3 className="text-lg font-semibold text-navy-800 [overflow-wrap:anywhere]">{passage.title}</h3>
            <p className="text-sm text-gray-600 [overflow-wrap:anywhere]">{passage.source}</p>
            {part && <p className="text-sm text-gray-700">{t('oratorsStudio.yourPart', { part })}</p>}
          </div>
          {/* A quiet clock that counts up from zero. It is only ever shown:
              nothing on this screen reads the count but elapsedLabel. */}
          {showTimer && (
            <div className="flex items-center gap-1 text-xs text-gray-500" data-testid="orator-timer">
              <span>{t('oratorsStudio.time')}</span>
              <span className="min-w-[3.5ch] tabular-nums" aria-live="off">{elapsedLabel(seconds)}</span>
              <button
                type="button" onClick={() => setPaused((p) => !p)}
                aria-label={paused ? t('oratorsStudio.resume') : t('oratorsStudio.pause')}
                title={paused ? t('oratorsStudio.resume') : t('oratorsStudio.pause')}
                className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-lg text-gray-400 hover:bg-gray-100"
              >
                {paused ? <Play size={14} aria-hidden="true" /> : <Pause size={14} aria-hidden="true" />}
              </button>
            </div>
          )}
        </div>

        {passage.aids && (
        <fieldset className="mb-3">
          <legend className="mb-1 text-sm font-medium text-gray-700">{t('oratorsStudio.aidLabel')}</legend>
          <p className="mb-1.5 text-xs text-gray-600">{t('oratorsStudio.aidTip')}</p>
          <div className="flex flex-wrap gap-1.5" role="radiogroup">
            {AIDS.map((a) => (
              <button
                key={a} type="button" role="radio" aria-checked={aid === a} onClick={() => setAid(a)}
                className={`min-h-[44px] rounded-lg border px-3 py-2 text-sm font-medium ${
                  aid === a ? 'border-navy-600 bg-navy-600 text-white' : 'border-gray-300 bg-white text-gray-700 hover:bg-gray-50'}`}
              >
                {t(`oratorsStudio.aid.${a}`)}
              </button>
            ))}
          </div>
        </fieldset>
        )}

        <div className="space-y-2" data-testid="orator-script">
          {turns.map((tn, i) => {
            if (multi && i > turn) return null
            const childs = isMine(tn.speaker, part)
            const now = i === turn
            return (
              <div
                key={i} data-testid={now ? 'orator-current-turn' : undefined}
                className={`rounded-xl border p-3 font-serif text-base leading-relaxed ${
                  now ? 'border-navy-400 bg-white shadow-sm' : 'border-sage-100 bg-parchment-50 text-gray-600'}`}
              >
                {multi && (
                  <p className="mb-1 font-sans text-xs font-semibold uppercase tracking-wide text-sage-700">
                    {speakerLabel(tn.speaker)}{childs && tn.speaker !== 'All' ? ` · ${t('oratorsStudio.you')}` : ''}
                  </p>
                )}
                {tn.lines.map((line, k) => {
                  const shown = shownLine(line, k, i, childs && now)
                  return (
                    <p key={k} className="min-h-[1.5em] [overflow-wrap:anywhere]" data-testid={childs && now ? 'orator-my-line' : undefined}>
                      {shown || <span className="sr-only">{t('oratorsStudio.hiddenLine')}</span>}
                    </p>
                  )
                })}
              </div>
            )
          })}
        </div>

        {!mine ? (
          <div className="mt-3" data-testid="orator-their-turn">
            <p className="text-sm text-gray-700">{onSpeak ? t('oratorsStudio.bedeReads') : t('oratorsStudio.readOnScreen')}</p>
            <div className="mt-2 flex flex-wrap gap-2">
              {onSpeak && (
                <button type="button" onClick={() => speakTurn(turn)} className={SECONDARY}>
                  <Volume2 size={16} aria-hidden="true" /> {t('oratorsStudio.hearAgain')}
                </button>
              )}
              <button type="button" onClick={next} className={PRIMARY}>{t('oratorsStudio.next')}</button>
            </div>
          </div>
        ) : (
          <div className="mt-3" data-testid="orator-my-turn">
            <div className="flex flex-wrap gap-2">
              {hiddenLeft && (
                <button
                  type="button" className={SECONDARY}
                  onClick={() => setRevealed((r) => ({ ...r, [turn]: (r[turn] ?? 0) + 1 }))}
                >
                  <Eye size={16} aria-hidden="true" /> {t('oratorsStudio.showLine')}
                </button>
              )}
              {onSpeak && (
                <button type="button" onClick={() => speakTurn(turn)} className={SECONDARY}>
                  <Volume2 size={16} aria-hidden="true" /> {t('oratorsStudio.hear')}
                </button>
              )}
              {passage.checks && voice.isSupported && (
                voice.isListening ? (
                  <button type="button" onClick={() => voice.release()} className={PRIMARY} data-testid="orator-mic">
                    <Square size={16} aria-hidden="true" /> {t('oratorsStudio.done')}
                  </button>
                ) : (
                  <button
                    type="button" disabled={voice.isTranscribing} data-testid="orator-mic"
                    onClick={() => { voice.clearMicError(); setResult(null); voice.start() }} className={SECONDARY}
                  >
                    <Mic size={16} aria-hidden="true" /> {voice.isTranscribing ? t('oratorsStudio.listeningBack') : t('oratorsStudio.sayIt')}
                  </button>
                )
              )}
            </div>
            {voice.isListening && voice.interim && (
              <p className="mt-2 text-sm italic text-gray-600" aria-live="polite">{voice.interim}</p>
            )}
            {voice.micError && (
              <p className="mt-2 text-sm text-gray-700" role="status">
                {t(voice.micError === 'permission-denied' || voice.micError === 'unavailable' ? 'oratorsStudio.micUnavailable'
                  : voice.micError === 'no-speech-heard' ? 'oratorsStudio.noSpeech' : 'oratorsStudio.micNetwork')}
              </p>
            )}
            {passage.checks && voice.isSupported && !typing && !attempt && (
              <button type="button" onClick={() => setTyping(true)} className={`mt-2 ${SECONDARY}`}>
                <Keyboard size={16} aria-hidden="true" /> {t('oratorsStudio.typeInstead')}
              </button>
            )}
            {passage.checks ? (typing || attempt || !voice.isSupported) && (
              <>
                <label htmlFor="orator-attempt" className="mt-3 block text-sm font-medium text-gray-700">{t('oratorsStudio.attemptLabel')}</label>
                <textarea
                  id="orator-attempt" value={attempt} rows={4} maxLength={MAX_ATTEMPT_CHARS}
                  onChange={(e) => { setAttempt(e.target.value.slice(0, MAX_ATTEMPT_CHARS)); setResult(null) }}
                  className="mt-1 w-full rounded-xl border border-gray-300 p-3 text-base"
                />
                <p className="mt-1 text-xs text-gray-500">{t('oratorsStudio.notKept')}</p>
                <button type="button" onClick={check} disabled={checking || !attempt.trim()} className={`mt-2 ${SECONDARY}`}>
                  {t('oratorsStudio.compare')}
                </button>
              </>
            ) : (
              <p className="mt-2 text-sm text-gray-700" data-testid="orator-not-checked">{t('oratorsStudio.notChecked')}</p>
            )}
            {checkFailed && <p className="mt-2 text-sm text-gray-700" role="status">{t('oratorsStudio.checkFailed')}</p>}
            {result && <div ref={resultRef}><ComparisonView result={result} /></div>}
            <div className="mt-4 flex flex-wrap gap-2">
              <button type="button" onClick={next} className={PRIMARY}>
                {turn + 1 < turns.length ? t('oratorsStudio.next') : t('oratorsStudio.finish')}
              </button>
            </div>
          </div>
        )}
        <button type="button" onClick={() => begin(passage, part)} className={`mt-4 ${SECONDARY}`}>
          <RotateCcw size={16} aria-hidden="true" /> {t('oratorsStudio.startOver')}
        </button>
      </>
    )
  }

  return (
    <div role="dialog" aria-modal="true" aria-label={t('oratorsStudio.title')} className="fixed inset-0 z-40 flex flex-col bg-parchment-50">
      {/* The right padding keeps the way back clear of the floating text-size
          button (TextSizeControl, fixed top-right). */}
      <header className="flex items-center gap-2 border-b border-sage-200 bg-white py-2 pl-3 pr-16 sm:pl-4">
        <h2 className="min-w-0 flex-1 truncate text-base font-semibold text-navy-700">{t('oratorsStudio.title')}</h2>
        <button
          type="button" onClick={onClose} aria-label={t('oratorsStudio.backToBede')} title={t('oratorsStudio.backToBede')}
          className="flex min-h-14 min-w-14 items-center justify-center rounded-lg text-gray-500 hover:bg-gray-100"
        >
          <X size={20} aria-hidden="true" />
        </button>
      </header>
      <div ref={scrollRef} className="flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-2xl px-4 py-4">{body}</div>
      </div>
    </div>
  )
}

/** The child's words lined up with the passage. Marked words are plain:
 * missed, came out differently, or extra. No count and no score. */
export function ComparisonView({ result }: { result: Comparison }) {
  const { t } = useTranslation()
  if (result.heard_nothing) {
    return <p className="mt-3 text-sm text-gray-700" role="status">{t('oratorsStudio.heardNothing')}</p>
  }
  return (
    <div className="mt-3 rounded-xl border border-sage-200 bg-white p-3" role="status" data-testid="orator-comparison">
      <p className="mb-1 text-sm text-gray-700">{t('oratorsStudio.legend')}</p>
      <p className="mb-2 text-xs text-gray-500">{t('oratorsStudio.heardNote')}</p>
      {result.checked_all === false && (
        <p className="mb-2 text-xs text-gray-500" data-testid="orator-partial">{t('oratorsStudio.checkedOpening')}</p>
      )}
      <div className="font-serif text-base leading-relaxed">
        {result.lines.map((line, i) => (
          <p key={i} className="[overflow-wrap:anywhere]">
            {line.map((w, k) => {
              const space = k > 0 ? ' ' : ''
              if (w.status === 'said') return <span key={k}>{space}{w.word}</span>
              if (w.status === 'added') {
                return (
                  <span key={k}>{space}<span data-status="added" className="rounded bg-gray-100 px-0.5 text-gray-600">
                    [{w.word}] <span className="font-sans text-xs">{t('oratorsStudio.added')}</span>
                  </span></span>
                )
              }
              return (
                <span key={k}>{space}<mark data-status={w.status} className="rounded bg-gold-100 px-0.5 text-gray-900 underline decoration-dotted">
                  {w.word}
                  {w.status === 'swapped' && w.heard && (
                    <span className="font-sans text-xs text-gray-700"> ({t('oratorsStudio.heardInstead', { word: w.heard })})</span>
                  )}
                  {w.status === 'missed' && <span className="sr-only"> ({t('oratorsStudio.missed')})</span>}
                </mark></span>
              )
            })}
          </p>
        ))}
      </div>
    </div>
  )
}
