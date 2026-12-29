import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'
import {
  IDLE_CHECK_INTERVAL_MS, idleAction, idleStatus, isSessionBusy,
} from '../utils/idleTimeout'
import SleepScreen from '../components/SleepScreen'
import { clearSpeechCache } from '../utils/speechCache'
import { setLogoutNotice, type LogoutReason } from '../utils/logoutNotice'
import TextSizeControl from '../components/TextSizeControl'
import TouchTitles from '../components/TouchTitles'
import { AgnusDeiMark, BedeWordmark } from '../components/BedeMark'
import { flushActiveLesson } from '../hooks/useLessonSaving'
import { answerOtherTabs } from '../services/openSessions'

const VALIDATE_INTERVAL_MS = 5 * 60 * 1000   // re-validate token every 5 min
// The 30-minute window and what counts as activity both live in
// utils/idleTimeout.ts now — see that file for why input events alone were
// the wrong measure, and why the window itself is deliberately unchanged.

/**
 * AppShell — zero-trust SSO gate for the entire application.
 *
 * Rules:
 *  1. Nothing renders until a valid JWT is confirmed server-side.
 *  2. Token is validated immediately on mount and every 5 minutes.
 *  3. 30 minutes of inactivity triggers immediate logout and wipe.
 *  4. Any 401 from the API clears state and forces re-authentication.
 *  5. Token lives in React state (Zustand) only — never localStorage or cookies.
 *  6. On logout, all session state is cleared from memory.
 *
 * Unprotected paths (/): renders the login page which is the ONLY entry point.
 */
export default function AppShell({ children }: { children: React.ReactNode }) {
  const navigate = useNavigate()
  const { token, locale, logout, isStreaming, voiceActive, role, lessonPaused } = useSessionStore()
  const [ready, setReady] = useState(false)
  const [idleWarning, setIdleWarning] = useState(false)
  // A paused child lesson past the idle limit sleeps instead of signing out
  // (utils/idleTimeout.ts's idleAction). While asleep nothing is sent to the
  // server, the periodic token check included; waking re-validates first.
  const [asleep, setAsleep] = useState(false)
  const asleepRef = useRef(false)
  asleepRef.current = asleep
  const roleRef = useRef(role)
  roleRef.current = role
  const pausedRef = useRef(lessonPaused)
  pausedRef.current = lessonPaused
  // Read through a ref so the monitor below sees the CURRENT value without
  // taking these as effect dependencies — they change constantly during a
  // turn, and re-running the effect would reset the idle clock every time,
  // which would silently disable the logout altogether.
  const busyRef = useRef(false)
  busyRef.current = isSessionBusy({ isStreaming, voiceActive })
  const lastActivityRef = useRef(Date.now())
  const validateTimerRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const inactivityTimerRef = useRef<ReturnType<typeof setInterval> | null>(null)

  // A page refresh mid-session loses Login.tsx's live i18n.changeLanguage()
  // call (that only ran once, in memory) — the persisted store still knows
  // which language was picked at login, so restore it here rather than
  // silently falling back to VITE_LOCALE's build-time default.
  useEffect(() => {
    if (locale && i18n.language !== locale) i18n.changeLanguage(locale)
  }, [locale])

  // `notice` is what the person will actually read on the login screen;
  // `detail` is only for the console. They are separate arguments because
  // the console wording is a developer's and has never been shown to anyone
  // — "Token rejected by server" is not an explanation a parent can act on.
  const forceLogout = (notice: LogoutReason, detail: string) => {
    console.warn('[AppShell] Forced logout:', detail)
    setLogoutNotice(notice)
    logout(notice === 'inactivity' ? 'idle' : undefined)
    setReady(false)
    navigate('/', { replace: true })
  }

  const validateToken = async (currentToken: string) => {
    try {
      const res = await fetch('/api/auth/validate', {
        headers: { Authorization: `Bearer ${currentToken}` },
        credentials: 'same-origin',
      })
      // Only a refusal signs out. A server that cannot check right now has
      // not ended the sign-in, and the lesson's own requests are refused
      // until it can.
      if (res.status === 401 || res.status === 403) {
        // The answer is about a sign-in that has already been replaced.
        if (useSessionStore.getState().token !== currentToken) return false
        forceLogout('session-expired', 'Token rejected by server')
        return false
      }
      return true
    } catch {
      // Network error — don't force logout on flaky network; retry on next interval
      return true
    }
  }

  useEffect(() => {
    if (!token) {
      setReady(true)  // allow login page to render (RequireAuth handles redirect)
      return
    }

    // A new sign-in (or a sign-out) never inherits a sleeping screen.
    setAsleep(false)

    // Validate immediately
    validateToken(token).then((ok) => {
      if (ok) setReady(true)
    })

    // Re-validate periodically
    validateTimerRef.current = setInterval(() => {
      // Asleep: nothing goes to the server. Waking validates instead.
      if (token && !asleepRef.current) validateToken(token)
    }, VALIDATE_INTERVAL_MS)

    // Inactivity monitor
    const resetActivity = () => {
      lastActivityRef.current = Date.now()
      setIdleWarning((shown) => (shown ? false : shown))
    }
    const activityEvents = ['mousedown', 'keydown', 'touchstart', 'scroll']
    activityEvents.forEach((e) => window.addEventListener(e, resetActivity, { passive: true }))

    inactivityTimerRef.current = setInterval(() => {
      if (asleepRef.current) return
      // Being busy IS activity: a child sitting still while Bede reads a
      // passage aloud is the most engaged they get, and produces no input
      // events at all. Bumping here (rather than only short-circuiting the
      // status) means the full window restarts once Bede stops, instead of
      // resuming a countdown that ran underneath the reading.
      if (busyRef.current) {
        resetActivity()
        setIdleWarning(false)
        return
      }
      const status = idleStatus({ lastActiveAt: lastActivityRef.current, now: Date.now() })
      const action = idleAction({ status, role: roleRef.current, lessonPaused: pausedRef.current })
      if (action === 'logout') {
        // Save the open lesson first when the parent opted in; logout()
        // clears the messages this would read.
        flushActiveLesson()
        forceLogout('inactivity', 'Inactivity timeout')
      } else if (action === 'sleep') {
        setIdleWarning(false)
        // The spoken lines kept for this session go when the screen sleeps.
        clearSpeechCache()
        setAsleep(true)
      }
      else setIdleWarning(action === 'warn')
    }, IDLE_CHECK_INTERVAL_MS)

    // A copied tab shares this sign-in. If that one is forgotten, it asks
    // before ending the sign-in for both.
    const stopAnswering = answerOtherTabs(token, () => asleepRef.current || busyRef.current || idleAction({
      status: idleStatus({ lastActiveAt: lastActivityRef.current, now: Date.now() }),
      role: roleRef.current, lessonPaused: pausedRef.current,
    }) !== 'logout')

    return () => {
      stopAnswering()
      if (validateTimerRef.current) clearInterval(validateTimerRef.current)
      if (inactivityTimerRef.current) clearInterval(inactivityTimerRef.current)
      activityEvents.forEach((e) => window.removeEventListener(e, resetActivity))
    }
  }, [token]) // eslint-disable-line react-hooks/exhaustive-deps

  // Waking: check the token is still good BEFORE showing the lesson again.
  // An expired or revoked token goes to sign-in with the usual notice; the
  // sleeping screen never stands in for a session that has ended.
  const wake = async () => {
    const current = useSessionStore.getState().token
    if (!current) { setAsleep(false); return }
    const ok = await validateToken(current)
    if (!ok) return  // validateToken already signed out
    lastActivityRef.current = Date.now()
    setAsleep(false)
  }

  return (
    <>
      {/* First in the DOM, so it is first in keyboard order: it floats at the
          top right, where a reader's eye and a keyboard user's first Tab
          both expect it. A fixed box, so this changes no layout. */}
      <TextSizeControl />
      {ready ? children : <SplashScreen />}
      {idleWarning && (
        // A notice, not a modal. The session has not ended and nothing is
        // blocked — a child reading quietly should be able to ignore this,
        // glance at it, or touch anything at all to clear it. The previous
        // behaviour was a cold forceLogout with no warning, which mid-lesson
        // is indistinguishable from the app crashing.
        <div
          role="status"
          aria-live="polite"
          className="fixed bottom-4 left-1/2 -translate-x-1/2 z-50 max-w-md px-4 py-3 rounded-2xl
                     bg-amber-50 text-amber-900 border border-amber-200 shadow-lg text-sm text-center"
        >
          {i18n.t('common.idleWarning')}
        </div>
      )}
      {asleep && token && <SleepScreen onWake={wake} />}
      <TouchTitles />
    </>
  )
}

function SplashScreen() {
  return (
    <div className="min-h-screen bg-gradient-to-br from-parchment-100 via-sage-50 to-madder-100 flex items-center justify-center">
      <div className="text-center">
        <AgnusDeiMark className="w-16 h-16 mx-auto mb-4 animate-pulse-soft" />
        <p className="text-sage-600 font-display text-lg font-semibold">
          <BedeWordmark />
        </p>
        <p className="text-xs text-gray-400 mt-2">Verifying session…</p>
      </div>
    </div>
  )
}
