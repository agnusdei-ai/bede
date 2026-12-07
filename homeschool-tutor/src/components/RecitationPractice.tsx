import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Volume2 } from 'lucide-react'

import RoutineShell, { type RoutineStep } from './routine/RoutineShell'
import { checkAttempt, fetchPassage, type Passage, type RecallResult } from '../services/recitationApi'

/** A line with every other word cut to its first letter, as a cue. */
export function cueLine(line: string, offset: number): string {
  let n = offset
  return line.split(/(\s+)/).map((part) => {
    if (!part.trim()) return part
    const keep = n++ % 2 === 0
    if (keep) return part
    const m = part.match(/^([^A-Za-z]*)([A-Za-z])([A-Za-z'’-]*)(.*)$/)
    return m ? `${m[1]}${m[2]}${'_'.repeat(Math.max(1, m[3].length))}${m[4]}` : part
  }).join('')
}

/**
 * Shakespeare recitation, Art & Music's third strand: Watch (read and hear
 * the passage), Together (say it with every other word cut to a cue,
 * nothing recorded), Your turn (from memory; the words said back are counted
 * and that count, never the words, is kept for the parent).
 */
function newAttemptId(): string {
  try {
    return crypto.randomUUID()
  } catch {
    return `a-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
  }
}

export default function RecitationPractice({ token, studentName, onClose, onSpeak }: {
  token: string
  studentName: string
  onClose: () => void
  onSpeak?: (text: string) => void
}) {
  const { t } = useTranslation()
  const [passage, setPassage] = useState<Passage | null>(null)
  const [failed, setFailed] = useState(false)
  const [step, setStep] = useState<RoutineStep>('watch')
  const [text, setText] = useState('')
  // One id per attempt, reused if the same attempt is sent again, so a retry
  // never records twice. A new step or a changed answer is a new attempt.
  const attemptIdRef = useRef(newAttemptId())
  const [result, setResult] = useState<RecallResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(false)

  useEffect(() => {
    let live = true
    fetchPassage(token, studentName)
      .then((p) => { if (live) setPassage(p) })
      .catch(() => { if (live) setFailed(true) })
    return () => { live = false }
  }, [token, studentName])

  const go = (next: RoutineStep) => {
    setStep(next); setText(''); setResult(null); setError(false); attemptIdRef.current = newAttemptId()
  }

  const check = async () => {
    if (!passage || !text.trim()) return
    setBusy(true); setError(false)
    try {
      setResult(await checkAttempt(token, studentName, passage.id, step === 'together' ? 'together' : 'your_turn', text,
        attemptIdRef.current))
    } catch {
      setError(true)
    } finally {
      setBusy(false)
    }
  }

  const title = t('recitation.title')
  if (failed) {
    return (
      <RoutineShell title={title} step="watch" onClose={onClose}>
        <p className="text-sm text-gray-700" role="alert">{t('recitation.loadFailed')}</p>
      </RoutineShell>
    )
  }
  if (!passage) {
    return <RoutineShell title={title} step="watch" onClose={onClose}><p className="text-sm text-gray-500">{t('recitation.loading')}</p></RoutineShell>
  }

  const heading = (
    <div className="mb-3">
      <h3 className="text-lg font-semibold text-navy-800 [overflow-wrap:anywhere]">{passage.title}</h3>
      <p className="text-sm text-gray-600">{t('recitation.source', { speaker: passage.speaker, play: passage.play, act: passage.act, scene: passage.scene })}</p>
    </div>
  )
  const lines = (render: (line: string, i: number) => React.ReactNode) => (
    <div className="rounded-xl border border-sage-200 bg-white p-4 font-serif text-base leading-relaxed text-gray-800" data-testid="recitation-text">
      {passage.text.map((line, i) => <p key={i} className="[overflow-wrap:anywhere]">{render(line, i)}</p>)}
    </div>
  )
  let wordOffset = 0
  const box = (label: string) => (
    <div className="mt-4">
      <label htmlFor="recitation-attempt" className="text-sm font-medium text-gray-700">{label}</label>
      <textarea
        id="recitation-attempt" value={text} rows={6} maxLength={4000}
        onChange={(e) => { setText(e.target.value); attemptIdRef.current = newAttemptId() }}
        className="mt-1 w-full rounded-xl border border-gray-300 p-3 text-base"
      />
      <p className="mt-1 text-xs text-gray-500">{t('recitation.notKept')}</p>
      <button
        type="button" onClick={check} disabled={busy || !text.trim()}
        className="mt-2 min-h-[44px] rounded-lg bg-navy-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
      >
        {t('recitation.check')}
      </button>
      {error && <p className="mt-2 text-sm text-red-600" role="alert">{t('recitation.checkFailed')}</p>}
    </div>
  )

  return (
    <RoutineShell title={title} step={step} done={step === 'your_turn' && result !== null} onClose={onClose}>
      {heading}
      {step === 'watch' && (
        <>
          <p className="mb-2 text-sm text-gray-700">{t('recitation.watchIntro')}</p>
          {lines((line) => line)}
          <div className="mt-4 flex flex-wrap gap-2">
            {onSpeak && (
              <button type="button" onClick={() => onSpeak(passage.text.join('\n'))}
                className="inline-flex min-h-[44px] items-center gap-2 rounded-lg border border-navy-300 bg-white px-3 py-2 text-sm font-medium text-navy-700">
                <Volume2 size={16} aria-hidden="true" /> {t('recitation.hear')}
              </button>
            )}
            <button type="button" onClick={() => go('together')}
              className="min-h-[44px] rounded-lg bg-navy-600 px-4 py-2 text-sm font-semibold text-white">
              {t('recitation.toTogether')}
            </button>
          </div>
        </>
      )}
      {step === 'together' && (
        <>
          <p className="mb-2 text-sm text-gray-700">{t('recitation.togetherIntro')}</p>
          {lines((line) => { const out = cueLine(line, wordOffset); wordOffset += line.split(/\s+/).filter(Boolean).length; return out })}
          {box(t('recitation.togetherLabel'))}
          {result && <p className="mt-3 text-sm text-sage-800" role="status">{t('recitation.togetherResult', { recalled: result.recalled, total: result.total })}</p>}
          <button type="button" onClick={() => go('your_turn')}
            className="mt-4 min-h-[44px] rounded-lg border border-navy-300 bg-white px-4 py-2 text-sm font-semibold text-navy-700">
            {t('recitation.toYourTurn')}
          </button>
        </>
      )}
      {step === 'your_turn' && (
        <>
          {!result ? (
            <>
              <p className="mb-2 text-sm text-gray-700">{t('recitation.yourTurnIntro')}</p>
              {box(t('recitation.yourTurnLabel'))}
            </>
          ) : (
            <div role="status">
              <p className="mb-3 text-base font-medium text-navy-800">{t('recitation.yourTurnResult', { recalled: result.recalled, total: result.total })}</p>
              <p className="mb-2 text-sm text-gray-600">{t('recitation.missedShown')}</p>
              {lines((line, i) => {
                const flags = result.lines[i] ?? []
                let w = 0
                return line.split(/(\s+)/).map((part, k) => {
                  if (!part.trim()) return part
                  const said = flags[w++] ?? true
                  return said ? <span key={k}>{part}</span>
                    : <mark key={k} className="rounded bg-gold-100 px-0.5 text-gray-900" data-testid="recitation-missed">{part}</mark>
                })
              })}
              <div className="mt-4 flex flex-wrap gap-2">
                <button type="button" onClick={() => go('your_turn')}
                  className="min-h-[44px] rounded-lg border border-navy-300 bg-white px-4 py-2 text-sm font-semibold text-navy-700">
                  {t('recitation.tryAgain')}
                </button>
                <button type="button" onClick={onClose}
                  className="min-h-[44px] rounded-lg bg-navy-600 px-4 py-2 text-sm font-semibold text-white">
                  {t('recitation.done')}
                </button>
              </div>
            </div>
          )}
        </>
      )}
    </RoutineShell>
  )
}
