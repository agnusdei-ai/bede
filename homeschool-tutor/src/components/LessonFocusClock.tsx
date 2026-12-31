import { useEffect, useRef, useState } from 'react'
import { Clock3, Pause } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { effectiveSessionCap } from '../utils/gradeTimer'
import { TODAY_CLOCK_KEY } from '../store/sessionStore'

type Mode = 'elapsed' | 'remaining'
const MODE_KEY = 'bede.instructor.lesson-clock-mode'

function readInstructorMode(): Mode {
  try { return window.localStorage.getItem(MODE_KEY) === 'remaining' ? 'remaining' : 'elapsed' }
  catch { return 'elapsed' }
}

function readSaved(id: string | undefined): number {
  if (!id) return 0
  try {
    const d = JSON.parse(window.sessionStorage.getItem(TODAY_CLOCK_KEY) ?? 'null') as { id?: unknown; ms?: unknown } | null
    return d && d.id === id && typeof d.ms === 'number' && Number.isFinite(d.ms) && d.ms > 0 ? d.ms : 0
  } catch { return 0 }
}

/** Instruction-time display; enforcement remains on the existing wall-clock timers. */
export default function LessonFocusClock({
  paused, instructor = false, capMinutes, persistKey,
}: {
  paused: boolean
  instructor?: boolean
  capMinutes?: number | null
  /** A today session's id: the reading then survives a reload. */
  persistKey?: string
}) {
  const { t } = useTranslation()
  // Read in the initializer: the sampling effect below would otherwise have
  // written 0 before a later effect could read.
  const [saved] = useState(() => readSaved(persistKey))
  const accruedMs = useRef(saved)
  const lastSampleMs = useRef(Date.now())
  const pausedRef = useRef(paused)
  const [elapsedMs, setElapsedMs] = useState(saved)
  const [mode, setMode] = useState<Mode>(() => instructor ? readInstructorMode() : 'elapsed')

  useEffect(() => {
    const sample = () => {
      const now = Date.now()
      if (!pausedRef.current) accruedMs.current += Math.max(0, now - lastSampleMs.current)
      lastSampleMs.current = now
      setElapsedMs(accruedMs.current)
      if (persistKey && accruedMs.current >= readSaved(persistKey)) {
        try {
          window.sessionStorage.setItem(TODAY_CLOCK_KEY, JSON.stringify({ id: persistKey, ms: accruedMs.current }))
        } catch { /* blocked storage: a reload starts the reading again */ }
      }
    }
    sample()
    pausedRef.current = paused
    const id = window.setInterval(sample, 1000)
    return () => window.clearInterval(id)
  }, [paused, persistKey])

  const remaining = instructor && mode === 'remaining'
  const seconds = Math.floor(elapsedMs / 1000)
  const shownSeconds = remaining
    ? Math.max(0, effectiveSessionCap(capMinutes) * 60 - seconds)
    : seconds
  const time = `${Math.floor(shownSeconds / 60)}:${String(shownSeconds % 60).padStart(2, '0')}`
  // Read aloud and shown on hover/tap, so in the reader's language.
  const description = t(remaining ? 'tutorSession.clockRemainingHelp' : 'tutorSession.clockElapsedHelp')
  const reading = t(remaining ? 'tutorSession.clockRemaining' : 'tutorSession.clockElapsed', { time })
  const accessibleLabel = paused ? t('tutorSession.clockPaused', { label: reading }) : reading

  const face = (
    <>
      {paused ? <Pause size={12} aria-hidden="true" /> : <Clock3 size={13} aria-hidden="true" />}
      <span className="font-mono text-xs font-semibold tabular-nums">{time}</span>
    </>
  )
  const compact = 'inline-flex shrink-0 items-center gap-1.5 rounded-full border border-sage-200 bg-parchment-100 px-2.5 py-1 text-sage-800 shadow-sm'
  return instructor ? (
    <button
      type="button"
      aria-label={t(remaining ? 'tutorSession.clockTapToShowElapsed' : 'tutorSession.clockTapToShowRemaining', { label: accessibleLabel })}
      title={t('tutorSession.clockTapToSwitch', { help: description })}
      // A tap target, so at least 44px tall (the child's read-only face
      // below stays compact).
      className={`${compact} min-h-[44px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-sage-600`}
      onClick={() => {
        const next = remaining ? 'elapsed' : 'remaining'
        setMode(next)
        try { window.localStorage.setItem(MODE_KEY, next) } catch { /* Private browsing: session-only choice */ }
      }}
    >{face}</button>
  ) : (
    <div role="timer" aria-label={accessibleLabel} aria-live="off" title={description} className={compact}>
      {face}
    </div>
  )
}
