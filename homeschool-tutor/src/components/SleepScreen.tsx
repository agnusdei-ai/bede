import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'

/**
 * The resting screen a paused child lesson goes to at the idle limit instead
 * of signing out (guards/AppShell.tsx, utils/idleTimeout.ts's idleAction).
 *
 * Dark, still and silent: nothing moves, nothing plays, and nothing is sent
 * to the server while it shows. The whole screen is one button, so any tap
 * wakes it; a key press does too. AppShell checks the sign-in is still good
 * before the lesson comes back, still paused, with Keep going where it was.
 */
export default function SleepScreen({ onWake }: { onWake: () => void | Promise<void> }) {
  const { t } = useTranslation()
  const waking = useRef(false)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const wake = () => {
    if (waking.current) return
    waking.current = true
    Promise.resolve(onWake()).finally(() => { waking.current = false })
  }
  const wakeRef = useRef(wake)
  wakeRef.current = wake
  useEffect(() => {
    buttonRef.current?.focus()
    const onKey = () => wakeRef.current()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  return (
    <div className="fixed inset-0 z-[200] bg-gray-950" data-testid="sleep-screen">
      <button
        ref={buttonRef}
        type="button"
        onClick={wake}
        className="w-full h-full flex flex-col items-center justify-center gap-8 px-6 text-center focus-visible:outline-none"
      >
        <span className="text-xl text-gray-300 max-w-md">{t('common.sleepMessage')}</span>
        <span className="inline-flex items-center justify-center min-h-[3.5rem] px-8 rounded-2xl border-2 border-gray-500 text-lg font-semibold text-gray-100">
          {t('common.sleepWake')}
        </span>
      </button>
    </div>
  )
}
