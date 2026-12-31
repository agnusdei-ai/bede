import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router'
import { useTranslation } from 'react-i18next'
import { LogOut, FileText, ChevronDown, Loader2, AlertCircle, PenLine, Mail, Check, MessageSquare, HelpCircle, Bug, ListChecks } from 'lucide-react'
import { useShallow } from 'zustand/react/shallow'
import { getSummaryMessages, useSessionStore } from '../store/sessionStore'
import SocraticChat from '../components/SocraticChat'
import SubjectDrawer from '../components/SubjectDrawer'
import FeedbackModal from '../components/FeedbackModal'
import ThemePicker from '../components/ThemePicker'
import MeetBede from '../components/MeetBede'
import DebugOverlay from '../components/DebugOverlay'
import LessonFocusClock from '../components/LessonFocusClock'
import EssayStudioEntry from '../components/EssayStudioEntry'
import OratorsStudioEntry from '../components/OratorsStudioEntry'
import MoreMenu, { MORE_ITEM_CLASS, MoreGroup } from '../components/MoreMenu'
import VoiceSpeedControl from '../components/VoiceSpeedControl'
import ReplyDepthControl from '../components/ReplyDepthControl'
import { voiceSpeaks } from '../hooks/useTextToSpeech'
import {
  ACTIONS_CLASS, BRAND_CLASS, ESSAY_SLOT_CLASS, HEADER_CLASS, HEADER_ROW_CLASS, LESSON_CLASS,
  MORE_SLOT_CLASS, NAME_CLASS, ORATOR_MENU_SLOT_CLASS, ORATOR_SLOT_CLASS, STATUS_CLASS,
  SUBJECT_BUTTON_CLASS, SUBJECT_ICON_CLASS, SUBJECT_LABEL_CLASS, SUBJECT_PILL_CLASS,
} from '../utils/lessonHeaderLayout'
import { useChatTheme } from '../hooks/useChatTheme'
import { useMeetBede } from '../hooks/useMeetBede'
import { emailSessionSummary, fetchSessionSummary, fetchStudentConfig, isFeedbackEnabled, isSessionNotesEmailEnabled } from '../services/api'
import { SUBJECT_MAP } from '../types'
import {
  getTimerConfig, getPhase, fmtTime, effectiveEyeRestMinutes, effectiveSessionCap,
  getSuggestedBreak, SESSION_STUDY_MINUTES, SESSION_BREAK_MINUTES,
  cleanSprintMinutes,
  suggestedBreakIntervalMinutes,
} from '../utils/gradeTimer'
import { renderEmphasis } from '../utils/renderEmphasis'
import { readingStyle } from '../utils/readingPresentation'
import { useReadingPresentation } from '../hooks/useReadingPresentation'
import { pickBreakActivity } from '../utils/breakActivities'
import { setLogoutNotice } from '../utils/logoutNotice'
import { pausedLessonSleeps } from '../utils/idleTimeout'
import { useLessonSaving } from '../hooks/useLessonSaving'
import { Coffee, Eye, Footprints } from 'lucide-react'
import { subjectLabel } from '../utils/subjectLabel'
import { fetchSavedToday, todayItems } from '../utils/todayPlan'
import type { Subject } from '../types'

// The "move on" row. Sizes are container queries in rem, so they follow the
// text size (utils/chatBarLayout.ts does the same).
const MOVE_ON_BAR = 'shrink-0 border-t border-sage-200 bg-white px-[8px] py-[6px] shadow-lg [container-type:inline-size]'
const MOVE_ON_WORDS = 'w-full [@container(max-width:30rem)]:sr-only'
const MOVE_ON_BUTTON = 'inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-2 rounded-xl px-[10px] text-sm font-medium'
const MOVE_ON_LONG = '[@container(max-width:16rem)]:hidden'
const MOVE_ON_SHORT = 'hidden [@container(max-width:16rem)]:inline'
const MOVE_ON_LIST = '[@container(max-width:16rem)]:hidden'
const MOVE_ON_LIST_WORDS = '[@container(max-width:30rem)]:hidden'

// A break screen tells the child to step away from the device — if nobody
// comes back to it (taps, types, or otherwise touches the page) for this
// long, the session is almost certainly just sitting abandoned on a shared
// tablet rather than genuinely paused. Deliberately shorter than
// AppShell.tsx's own 30-minute general inactivity timeout, which has to
// stay generous for ACTIVE learning (a child reading a physical book or
// thinking through a Socratic question can easily go several minutes
// without touching the screen) — this one only ever counts down while a
// break overlay is actually showing, where there's no legitimate reason to
// still be interacting at all.
const BREAK_INACTIVITY_LOGOUT_MS = 5 * 60 * 1000

export default function TutorSession() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const studentParam = searchParams.get('student')

  // Selected field by field rather than the whole store: the chat's
  // displayMessages change on every streamed chunk, and this page only needs
  // them inside the summary handlers, which read them at call time.
  const {
    token, role, sessionConfig, currentSubject, subjectsCompleted,
    sessionStartedAt, subjectStartedAt, isStreaming, sessionId,
    nextSubject, endSession, setSessionConfig, startSession, logout, setEssayDraftId, setOratorsStudioOpen,
    itemSpentMs, showPlanOnStart, lessonPaused,
  } = useSessionStore(useShallow((s) => ({
    token: s.token, role: s.role, sessionConfig: s.sessionConfig, currentSubject: s.currentSubject,
    subjectsCompleted: s.subjectsCompleted, sessionStartedAt: s.sessionStartedAt,
    subjectStartedAt: s.subjectStartedAt, isStreaming: s.isStreaming, sessionId: s.sessionId,
    nextSubject: s.nextSubject, endSession: s.endSession, setSessionConfig: s.setSessionConfig,
    startSession: s.startSession, logout: s.logout, setEssayDraftId: s.setEssayDraftId,
    setOratorsStudioOpen: s.setOratorsStudioOpen,
    itemSpentMs: s.itemSpentMs, showPlanOnStart: s.showPlanOnStart, lessonPaused: s.lessonPaused,
  })))

  // Opt-in lesson saving (utils/lessonSaving.ts): saves each subject as the
  // child moves on, and the rest at the end. Does nothing unless the parent
  // turned on "Keep this child's lesson conversations".
  const flushLessonSaving = useLessonSaving()

  // Declared here with the other hooks, well before the sessionConfig guard
  // below — every hook in this component has to be, and this one reads the
  // config it may be null for, which it handles.
  const { presentation: readingPresentation } = useReadingPresentation(
    sessionConfig,
    sessionConfig?.student_name,
  )

  const [showSummary, setShowSummary] = useState(false)
  const [summary, setSummary] = useState('')
  const [summaryLoading, setSummaryLoading] = useState(false)
  const [summaryDurationMin, setSummaryDurationMin] = useState(0)
  const [configLoading, setConfigLoading] = useState(false)
  const [configError, setConfigError] = useState('')
  const [drawerOpen, setDrawerOpen] = useState(false)
  const { theme, setThemeId, bubble, setBubbleId } = useChatTheme()
  const [feedbackEnabled, setFeedbackEnabled] = useState(false)
  const [showFeedback, setShowFeedback] = useState(false)
  // Whether Bede's voice can speak for this sign-in (GET /tutor/voice, the
  // same remembered answer the voice hook and the chat read). The voice
  // speed row in More shows only when it can, so it never offers a speed
  // for a voice that is not speaking.
  const [voiceCanSpeak, setVoiceCanSpeak] = useState(false)
  useEffect(() => {
    if (!token) { setVoiceCanSpeak(false); return }
    let live = true
    voiceSpeaks(token).then((ok) => { if (live) setVoiceCanSpeak(ok) })
    return () => { live = false }
  }, [token])
  // Voice-flow debug panel — a developer/tester tool, not something an
  // ordinary parent or child ever needs. Lives here in the header, not
  // among SocraticChat's own input-bar controls (mic, pencil, send), so
  // it's never mixed in among the things a family actually taps during a
  // lesson. Off by default — see DebugOverlay.tsx.
  const [showDebug, setShowDebug] = useState(false)
  // Hooks must run unconditionally (see the sessionConfig-null comment
  // below), so this reads before sessionConfig is known — '' is a safe
  // placeholder key since MeetBede is never actually shown until
  // sessionConfig exists (introOpen below is gated on role === 'child',
  // which is null until sessionConfig loads).
  const { seen: introSeen, markSeen: markIntroSeen } = useMeetBede(sessionConfig?.student_name ?? '')
  // Lets a child reopen the introduction later from the header's "?" — a
  // one-time-only screen with no way back would mean a kid who skimmed it
  // nervously the first time never gets a second look.
  const [introReopened, setIntroReopened] = useState(false)
  // K-3 only: the 20-minute break SUGGESTION the child can wave off (see
  // getSuggestedBreak). Both hold the suggestion's own key rather than a
  // bare boolean, so each answer applies to exactly the mark it answered:
  // `dismissedBreakKey` is "we waved this one off, keep going", and
  // `acceptedBreakKey` is "we're taking this one" — a break the child also
  // ends themselves. Neither can leak into the next mark or past a
  // mandatory break.
  const [dismissedBreakKey, setDismissedBreakKey] = useState<string | null>(null)
  const [acceptedBreakKey, setAcceptedBreakKey] = useState<string | null>(null)

  useEffect(() => {
    // Checked once so the button never appears only to fail on submit on a
    // deployment where FEEDBACK_EMAIL isn't set.
    isFeedbackEnabled().then(setFeedbackEnabled)
  }, [])

  // Emailing the session notes is off unless the installation chose it.
  const [notesEmailEnabled, setNotesEmailEnabled] = useState(false)
  useEffect(() => {
    if (token) isSessionNotesEmailEnabled(token).then(setNotesEmailEnabled)
  }, [token])

  // Subjects the child chose to stay in past today's time for them.
  const [keptSubjects, setKeptSubjects] = useState<ReadonlySet<Subject>>(new Set())

  // Reads today's saved plan again. Every failure is silent: the last plan stays.
  const loadToday = useCallback(async () => {
    const before = useSessionStore.getState()
    const config = before.sessionConfig
    if (!before.token || !config || config.focused_lesson) return
    if (before.role !== 'parent' && before.role !== 'child') return
    const today = await fetchSavedToday(before.token, config.student_name)
    if (today === undefined) return
    const now = useSessionStore.getState()
    if (now.token !== before.token || now.sessionConfig?.student_name !== config.student_name) return
    now.applyFetchedToday(today)
  }, [])
  // While a lesson runs: not while paused, since a sleeping screen sends
  // nothing, and a rejected token there would sign the child out.
  const refreshToday = useCallback(() => {
    const s = useSessionStore.getState()
    if (s.sessionStartedAt && !s.lessonPaused) loadToday()
  }, [loadToday])
  useEffect(() => {
    if (drawerOpen) refreshToday()
  }, [drawerOpen, refreshToday])
  useEffect(() => {
    const onVisible = () => { if (document.visibilityState === 'visible') refreshToday() }
    document.addEventListener('visibilitychange', onVisible)
    return () => document.removeEventListener('visibilitychange', onVisible)
  }, [refreshToday])
  const lastSubjectRef = useRef<Subject | null>(null)
  useEffect(() => {
    if (!sessionStartedAt) { lastSubjectRef.current = null; return }
    const changed = lastSubjectRef.current !== null && lastSubjectRef.current !== currentSubject
    lastSubjectRef.current = currentSubject
    if (changed) refreshToday()
  }, [currentSubject, sessionStartedAt, refreshToday])

  const startingRef = useRef(false)
  const mountedRef = useRef(true)
  useEffect(() => {
    mountedRef.current = true
    return () => { mountedRef.current = false }
  }, [])

  useEffect(() => {
    if (!token) { navigate('/'); return }
    // A reload keeps the saved plan (sessionStorage) but not the session
    // itself, which is deliberately not persisted. Without starting one, the
    // lesson sat on the store's default subject (Morning Time, even when the
    // plan never included it) and with no start time the session cap and the
    // mandatory hourly break never ran. Start a fresh session from the plan.
    // Today's plan is read first, so the first lesson is the right one.
    if (sessionConfig && !sessionStartedAt) {
      if (startingRef.current) return
      startingRef.current = true
      loadToday().finally(() => {
        startingRef.current = false
        const s = useSessionStore.getState()
        if (mountedRef.current && s.token === token && s.sessionConfig && !s.sessionStartedAt) {
          s.startSession({ resume: true })
        }
      })
      return
    }
    if (!sessionConfig) {
      if (studentParam && token) {
        setConfigLoading(true)
        setConfigError('')
        fetchStudentConfig(token, studentParam)
          .then((config) => { setSessionConfig(config); startSession({ resume: true }) })
          .catch((err) => setConfigError(err instanceof Error ? err.message : t('tutorSession.couldNotLoadSession')))
          .finally(() => setConfigLoading(false))
      } else if (role === 'parent') {
        navigate('/setup')
      }
    }
  }, [token, sessionConfig, sessionStartedAt, role, studentParam, navigate, setSessionConfig, startSession, loadToday])

  // The session-level cap — every grade, by design: the session concludes
  // at session_cap_minutes (2-hour default, 4-hour ceiling, enforced by
  // effectiveSessionCap even against a bad stored value). Hooks must run
  // unconditionally on every render, so this lives here (before the
  // sessionConfig-null return below) rather than alongside the rest of the
  // timer logic further down, which depends on sessionConfig and can't run
  // until after that check. endSessionRef defers to handleEndSession
  // (defined later, once sessionConfig is known) so the actual
  // end-of-session logic — generating the parent summary, logging out —
  // lives in exactly one place.
  const endSessionRef = useRef<() => void>(() => {})
  const hasAutoConcludedRef = useRef(false)
  // The 4-second "wrapping up" pause before the cap ends the session. Kept so
  // it can be cancelled: a parent pressing End session inside those seconds,
  // or the page going away, must not run the end of the session a second
  // time (a second summary request, a stray logout after leaving).
  const concludeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  useEffect(() => () => {
    if (concludeTimerRef.current) clearTimeout(concludeTimerRef.current)
  }, [])
  const [, setCapTick] = useState(0)
  const [showConcludedMessage, setShowConcludedMessage] = useState(false)
  useEffect(() => {
    if (!sessionConfig || !sessionStartedAt) return
    // Forces a re-render every 15s so the cap is noticed promptly even if
    // nothing else (chat activity, etc.) happens to re-render in the meantime.
    const id = setInterval(() => setCapTick((n) => n + 1), 15000)
    return () => clearInterval(id)
  }, [sessionConfig, sessionStartedAt])

  // Today's plan: time on the current item is active time. No break, pause
  // (which covers the sleep screen) or wrap-up counts toward it.
  const planApplied = !!todayItems(sessionConfig)
  const itemStoppedRef = useRef(false)
  useEffect(() => {
    if (!planApplied || !sessionStartedAt) return
    let last = Date.now()
    const id = setInterval(() => {
      const now = Date.now()
      // A tablet that slept counts one tick, not the hours it was away.
      const elapsed = Math.min(now - last, 10_000)
      last = now
      const s = useSessionStore.getState()
      if (!itemStoppedRef.current && !s.lessonPaused) s.addItemTime(elapsed)
    }, 5000)
    return () => clearInterval(id)
  }, [planApplied, sessionStartedAt])

  // The day's list opens once by itself, after Meet Bede, so the child sees
  // the parent's note without tapping.
  const introPending = role === 'child' && (!introSeen || introReopened)
  useEffect(() => {
    if (!showPlanOnStart || !sessionConfig || introPending) return
    setDrawerOpen(true)
    useSessionStore.getState().clearShowPlanOnStart()
  }, [showPlanOnStart, sessionConfig, introPending])

  // Break-inactivity auto-logout. isOnBreak itself isn't computed until
  // after the sessionConfig-null guard below, but hooks must run
  // unconditionally — same bridge-via-ref pattern as endSessionRef above:
  // this effect (declared here, before the guard) reads isOnBreakRef's
  // CURRENT value from inside its interval callback, while the ref itself
  // is kept in sync by a plain assignment right after isOnBreak is computed
  // further down (plain assignments aren't hooks, so they're safe to place
  // after the guard). lastBreakActivityRef resets on ANY interaction
  // regardless of break state — harmless while not on break, and means the
  // 5-minute countdown always reflects genuinely how long it's been since
  // the child last touched anything, not just how long the break has run.
  const isOnBreakRef = useRef(false)
  const lastBreakActivityRef = useRef(Date.now())
  useEffect(() => {
    const resetBreakActivity = () => { lastBreakActivityRef.current = Date.now() }
    const events = ['pointerdown', 'keydown', 'touchstart']
    events.forEach((e) => window.addEventListener(e, resetBreakActivity, { passive: true }))
    const id = setInterval(() => {
      // A child who paused the lesson asked Bede to wait: the break keeps
      // that pause (or the sleep screen it became) instead of signing them
      // out. utils/idleTimeout.ts's pausedLessonSleeps says who, and why.
      const { role: currentRole, lessonPaused } = useSessionStore.getState()
      if (isOnBreakRef.current && !pausedLessonSleeps(currentRole, lessonPaused) && Date.now() - lastBreakActivityRef.current > BREAK_INACTIVITY_LOGOUT_MS) {
        // Say so on the login screen. This one is the most confusing of the
        // automated logouts to be on the receiving end of: the child walked
        // away from a break they were TOLD to take, and came back to a login
        // screen. docs/CHILD_GUIDE.md already promises them this rule in
        // words; the notice is that promise kept at the moment it applies.
        setLogoutNotice('break-inactivity')
        flushLessonSaving([useSessionStore.getState().currentSubject])
        logout()
        navigate('/', { replace: true })
      }
    }, 15000)
    return () => {
      events.forEach((e) => window.removeEventListener(e, resetBreakActivity))
      clearInterval(id)
    }
  }, [logout, navigate, flushLessonSaving])
  useEffect(() => {
    if (!sessionConfig || !sessionStartedAt) return
    const { phase } = getPhase(
      sessionStartedAt, SESSION_STUDY_MINUTES, SESSION_BREAK_MINUTES,
      effectiveSessionCap(sessionConfig.session_cap_minutes),
    )
    if (phase === 'concluded' && !hasAutoConcludedRef.current) {
      hasAutoConcludedRef.current = true  // guard against re-firing on every subsequent render
      // Show a brief, friendly heads-up before actually ending the session —
      // neither role has ever had their session end programmatically before
      // this, and a silent instant logout (especially for a child, who has
      // no "End Session" button of their own to begin with) would be jarring.
      setShowConcludedMessage(true)
      concludeTimerRef.current = setTimeout(() => {
        concludeTimerRef.current = null
        endSessionRef.current()
      }, 4000)
    }
    // No dependency array on purpose — this should re-check on every render,
    // including the capTick-driven interval tick above and any organic
    // re-render (chat streaming, etc.), not just when specific values change.
  })

  if (!sessionConfig) {
    if (configLoading) return (
      <div className="min-h-screen bg-parchment-50 flex flex-col items-center justify-center gap-4">
        <Loader2 size={28} className="text-navy-500 animate-spin" />
        <p className="text-sm text-gray-500">{t('tutorSession.loadingSession')}</p>
      </div>
    )
    if (configError) return (
      <div className="min-h-screen bg-parchment-50 flex flex-col items-center justify-center gap-4 p-8 text-center">
        <AlertCircle size={36} className="text-gray-400" />
        <p className="text-gray-700 font-medium">{t('tutorSession.sessionNotFound')}</p>
        <p className="text-sm text-gray-500 max-w-sm">{configError}</p>
        <button onClick={() => { logout(); navigate('/') }} className="mt-2 text-sm text-navy-600 underline">
          {t('tutorSession.backToLogin')}
        </button>
      </div>
    )
    return null
  }

  const sessionCapMin = effectiveSessionCap(sessionConfig.session_cap_minutes)
  const timerCfg = getTimerConfig(sessionConfig.grade, sessionConfig.session_cap_minutes)
  const timerStartedAt = timerCfg.isYounger ? subjectStartedAt : sessionStartedAt
  const { phase: currentPhase, remainingSecs } = getPhase(
    timerStartedAt, timerCfg.blockMinutes, timerCfg.breakMinutes, timerCfg.totalCapMinutes
  )
  const isSubjectBreak = currentPhase === 'break'

  // Session-level 60/10 rhythm + cap, for EVERY grade. For 4-8 this is the
  // same clock as their subject timer above (both run on session time); for
  // K-3 it adds the mandatory hourly break their per-subject pacing never
  // had — a K-3 sitting that runs past an hour breaks like everyone else's.
  const sessionPhase = getPhase(
    sessionStartedAt, SESSION_STUDY_MINUTES, SESSION_BREAK_MINUTES, sessionCapMin,
  )
  const isSessionBreak = sessionPhase.phase === 'break'

  // Parent-set total on-screen time cap, tracked across the whole session
  // (independent of the grade-based per-subject cycle above). Forces a
  // mandatory eye-rest break, floored to 30 minutes, once reached.
  const screenTimeLimitMin = sessionConfig.screen_time_limit_minutes
  const screenTimeEnabled = !!screenTimeLimitMin
  const eyeRestMin = effectiveEyeRestMinutes(sessionConfig.eye_rest_break_minutes)
  const screenPhase = screenTimeEnabled
    ? getPhase(sessionStartedAt, screenTimeLimitMin!, eyeRestMin)
    : null
  const isEyeRestBreak = screenPhase?.phase === 'break'

  const isOnBreak = isSubjectBreak || isSessionBreak || isEyeRestBreak

  // K-3's optional 20-minute rhythm, offered inside the hour the mandatory
  // rhythm already governs. Suppressed entirely while a mandatory break is
  // running or the session has concluded — a suggestion must never compete
  // with, or look like, something the child is allowed to dismiss.
  // frequent_break_offers lets a parent reach this rhythm at any grade —
  // see getSuggestedBreak's own comment for why that is removing an age
  // gate rather than a claim about attention.
  // sprint_minutes, when the adult set one, decides the rhythm instead.
  const sprintMinutes = cleanSprintMinutes(sessionConfig?.sprint_minutes)
  const suggestedBreak = getSuggestedBreak(
    sessionPhase, timerCfg.isYounger, sessionConfig?.frequent_break_offers ?? false,
    sprintMinutes,
  )

  // Both flags are keyed to the SUGGESTION they answer, not kept as bare
  // booleans, which makes them self-clearing: getSuggestedBreak returns null
  // during a mandatory break and a fresh key at each new mark, so a
  // voluntary break can never outlive the hour it was taken in, survive a
  // mandatory break, or silently continue into the next block. No effect is
  // needed to tidy up after it — which matters here, because every hook in
  // this component has to be declared before the sessionConfig guard above.
  const voluntaryBreakActive =
    !!suggestedBreak &&
    acceptedBreakKey === suggestedBreak.key &&
    !isOnBreak &&
    !showConcludedMessage
  const showBreakSuggestion =
    !!suggestedBreak &&
    !isOnBreak &&
    !voluntaryBreakActive &&
    !showConcludedMessage &&
    suggestedBreak.key !== dismissedBreakKey &&
    suggestedBreak.key !== acceptedBreakKey

  // A voluntary break is still a break: the chat pauses and the
  // inactivity-logout guard applies, exactly as it would for a mandatory
  // one. It just ends when the child says so rather than on a clock.
  const isPaused = isOnBreak || voluntaryBreakActive
  // Keeps the pre-guard break-inactivity effect (above) in sync — a plain
  // assignment, not a hook, so it's safe to run after the sessionConfig
  // guard even though the effect itself had to be declared before it.
  isOnBreakRef.current = isPaused
  const breakRemainingSecs = isEyeRestBreak
    ? screenPhase!.remainingSecs
    : isSessionBreak
      ? sessionPhase.remainingSecs
      : remainingSecs
  // Every mandatory break gets a suggested off-screen activity, not just
  // the eye-rest kind — the hourly break exists to be with nature, rest
  // the eyes, or reflect on God, so it should suggest as much.
  const breakActivity = isEyeRestBreak
    ? pickBreakActivity(screenPhase!.cycleIndex)
    : isOnBreak
      ? pickBreakActivity(sessionPhase.cycleIndex)
      : voluntaryBreakActive && suggestedBreak
        // Offset by the mark so the 20- and 40-minute breaks in the same
        // hour don't suggest the identical activity twice.
        ? pickBreakActivity(sessionPhase.cycleIndex + suggestedBreak.mark)
        : null

  // How much working time the child actually has for a task Bede might start
  // now: the soonest of the three clocks that can stop them, because
  // whichever runs out first is the one that ends the task. The subject block
  // alone would be wrong for a child two minutes from the session cap.
  // Sent to the backend so Bede can decline to open a narration or a drawing
  // it cannot finish — see api.ts's time_remaining_seconds.
  // With a today plan the item's own minutes replace K-3's fixed 20-minute
  // block; "Keep going" lifts that limit for the subject.
  itemStoppedRef.current = isPaused || showConcludedMessage
  const planList = todayItems(sessionConfig)
  const planIndex = planList?.findIndex((i) => i.kind === 'subject' && i.subject === currentSubject) ?? -1
  const planItem = planList && planIndex >= 0 ? planList[planIndex] : null
  const itemRemaining = planItem && !keptSubjects.has(currentSubject)
    ? planItem.minutes * 60 - itemSpentMs / 1000
    : Number.POSITIVE_INFINITY
  const taskBudgetSecs = Math.max(0, Math.floor(Math.min(
    planList ? itemRemaining : remainingSecs,
    sessionPhase.remainingSecs,
    screenPhase ? screenPhase.remainingSecs : Number.POSITIVE_INFINITY,
  )))

  // No red countdown on a K-3 item of today's plan; older grades keep the
  // break countdown.
  const isWarning = !(planList && timerCfg.isYounger)
    && !isOnBreak && remainingSecs > 0 && remainingSecs <= timerCfg.warningMinutes * 60

  const allDone = sessionConfig.subjects.every((s) => subjectsCompleted.includes(s))
  const anotherOpen = sessionConfig.subjects.some((s) => s !== currentSubject && !subjectsCompleted.includes(s))
  const nextOnList = planList && planIndex >= 0 ? planList[planIndex + 1] : undefined
  // Offered, never done for the child.
  const showMoveOn = !!planItem && itemRemaining <= 0 && !!sessionStartedAt
    && !isPaused && !lessonPaused && !showConcludedMessage && !isStreaming && !allDone
    && !showBreakSuggestion && !introPending

  const handleEndSession = async () => {
    // Ending by hand inside the cap's wrapping-up pause: the pending timer
    // would otherwise end it a second time.
    if (concludeTimerRef.current) {
      clearTimeout(concludeTimerRef.current)
      concludeTimerRef.current = null
    }
    // Captured BEFORE endSession() clears it. The summary is the one moment
    // a session-scoped mastery estimate is reported (and then released) on
    // deployments that keep no profile between sessions, so reading it off
    // a stale hook closure afterwards would work only by accident.
    const endingSessionId = sessionId
    // Before endSession() and before any sign-out: the save reads the live
    // token and messages, which logout() clears.
    const placeSaved = flushLessonSaving([currentSubject])
    endSession()
    // endSession() has just added the current subject; the value this render
    // captured does not have it, and the summary would leave the lesson out.
    const covered = useSessionStore.getState().subjectsCompleted
    if (role === 'parent' && token) {
      setSummaryLoading(true)
      setShowSummary(true)
      try {
        // Rounded up: the server looks back this many minutes for the
        // session's math movement, and rounding down dropped the first answers.
        const elapsed = sessionStartedAt ? Math.ceil((Date.now() - sessionStartedAt.getTime()) / 60000) : 0
        setSummaryDurationMin(elapsed)
        // Read now: a sign-out during the wait below clears the messages.
        const history = getSummaryMessages(useSessionStore.getState().displayMessages)
        await placeSaved
        const text = await fetchSessionSummary(token, sessionConfig, history, covered, elapsed, endingSessionId)
        setSummary(text)
      } catch {
        setSummary(t('tutorSession.unableToGenerateSummary'))
      } finally {
        setSummaryLoading(false)
      }
    } else {
      logout(); navigate('/')
    }
  }
  endSessionRef.current = handleEndSession

  if (showSummary) return (
    <SessionSummaryView
      summary={summary}
      loading={summaryLoading}
      onDone={() => { logout({ forgetPlace: true }); navigate('/') }}
      onEmail={notesEmailEnabled ? (email) => emailSessionSummary(
        token!, email, sessionConfig, getSummaryMessages(useSessionStore.getState().displayMessages), subjectsCompleted, summaryDurationMin
      ) : undefined}
    />
  )

  const subjectInfo = SUBJECT_MAP[currentSubject]
  // Parent-role sessions (previewing/testing, e.g. straight from ParentSetup's
  // single-student shortcut) never see this — it's written to the child.
  const showIntro = role === 'child' && (!introSeen || introReopened)

  return (
    // Chat mode leaves the plain white behind for a nature palette — the
    // default is warm parchment tan flowing into light sage, with leaf-green
    // accents on the speaking surfaces (see SocraticChat), and the reader
    // can pick a different nature-drawn background from the header's
    // ThemePicker (persisted per device via useChatTheme).
    // h-dvh (dynamic viewport height), not h-screen (100vh, a fixed unit
    // computed as if the mobile browser's address-bar chrome were always
    // collapsed). On mobile Safari/Chrome, 100vh is routinely TALLER than
    // what's actually visible whenever that chrome is showing — the extra
    // height pushed the header (shrink-0, meant to stay fixed while only
    // the chat below scrolls) into the page's own overflow, so scrolling
    // the chat dragged the whole page including the header off-screen,
    // needing several scroll-back-up attempts to reach the subject
    // switcher again. dvh tracks the real visible viewport as the browser
    // chrome shows/hides, so this container's height always matches what's
    // actually on screen and the header never leaves it.
    <div className={`h-dvh flex flex-col ${theme.bgClass} overflow-hidden`}>
      {showDebug && <DebugOverlay onClose={() => setShowDebug(false)} />}
      {/* ── Lesson top bar ──
          Rebuilt after the demo's (#941): the subject, the two studios and a
          labelled More menu stay in the bar; the background theme, Meet Bede
          again, feedback, ending the session, logging out and the debug panel
          are rows in More, each with its name written out. The layout is
          decided by the bar's own width in rem, so 200% text on a phone gets
          the narrow layout rather than a row running off the screen (the
          Essay Studio button used to start at x=372 on a 375 px phone). See
          utils/lessonHeaderLayout.ts for the layouts and the right padding
          that keeps clear of the floating text-size button. */}
      <header className={HEADER_CLASS} data-testid="lesson-header">
        <div className={HEADER_ROW_CLASS}>
          <div className={BRAND_CLASS}>
            <img src="/bede-icon.webp" alt="Bede" className="w-6 h-6 rounded-full object-cover shrink-0" />
            <span className={NAME_CLASS}>{sessionConfig.student_name}</span>
          </div>

          {/* The subject and the clocks: their own row on a phone, inline on
              a wide screen. */}
          <div className={LESSON_CLASS}>
            {/* Subject selector — tap to open drawer */}
            <button
              type="button"
              onClick={() => setDrawerOpen(true)}
              className={SUBJECT_BUTTON_CLASS}
            >
              <span className={SUBJECT_LABEL_CLASS}>
                {t('tutorSession.learningSubject')}
              </span>
              <span className={SUBJECT_PILL_CLASS}>
                {subjectInfo && <subjectInfo.Icon size={16} className={SUBJECT_ICON_CLASS} />}
                <span className="min-w-0 truncate">{currentSubject ? subjectLabel(t, currentSubject) : subjectInfo?.label}</span>
                <ChevronDown size={14} className="shrink-0" />
              </span>
            </button>

            <div className={STATUS_CLASS}>
              {/* Quiet focus-time indicator; the separate safety clocks below
                  still enforce wall-clock caps and mandatory break duration. */}
              <LessonFocusClock key={sessionId ?? 'starting'} persistKey={planApplied ? sessionId ?? undefined : undefined}
                paused={isPaused} instructor={role === 'parent' || role === 'educator'} capMinutes={sessionCapMin} />

              {/* Timer — only visible in warning zone or on break */}
              {(isWarning || isOnBreak) && (
                <div className={`text-xs font-mono font-semibold tabular-nums ${
                  isOnBreak ? 'text-amber-600' : 'text-red-500'
                }`}>
                  {fmtTime(isOnBreak ? breakRemainingSecs : remainingSecs)}
                </div>
              )}
            </div>
          </div>

          <div className={ACTIONS_CLASS}>
            {/* Essay Studio, on every subject (owner direction 2026-11-29). It
                opens over the lesson; where the studio is not open to this
                child yet, its panel says why. */}
            {token && (
              <div className={ESSAY_SLOT_CLASS}>
                <EssayStudioEntry
                  token={token} studentName={sessionConfig.student_name}
                  subject={currentSubject} plan={sessionConfig.subjects}
                  timeRemainingSeconds={isPaused || showConcludedMessage ? null : taskBudgetSecs}
                  disabled={isPaused || showConcludedMessage || isStreaming}
                  onOpen={setEssayDraftId}
                />
              </div>
            )}

            {/* Orator's Studio, on every subject, beside Essay Studio. Its
                panel says why when the studio is not open to this child. On
                a phone at large text it is a row in More instead (below). */}
            {token && (
              <div className={ORATOR_SLOT_CLASS}>
                <OratorsStudioEntry
                  token={token} studentName={sessionConfig.student_name}
                  disabled={isPaused || showConcludedMessage || isStreaming}
                  onOpen={() => setOratorsStudioOpen(true)}
                />
              </div>
            )}

            <div className={MORE_SLOT_CLASS}>
              <MoreMenu label={t('tutorSession.more')}>
                {(close) => (
                  <>
                    {/* Whose lesson this is: a plain heading line, not a row. */}
                    <p className="px-3 pb-1 pt-1 text-sm font-semibold text-navy-800 truncate">{sessionConfig.student_name}</p>

                    {/* This lesson: the things that act on the lesson itself. */}
                    {(token || role === 'child' || role === 'parent' || feedbackEnabled) && (
                      <MoreGroup title={t('moreMenu.thisLesson')}>
                        {/* Orator's Studio, as a row, only where the bar has no room
                            for its button (ORATOR_MENU_SLOT_CLASS). Its panel opens
                            in place under the row. */}
                        {token && (
                          <div className={ORATOR_MENU_SLOT_CLASS}>
                            <OratorsStudioEntry
                              variant="menu"
                              token={token} studentName={sessionConfig.student_name}
                              disabled={isPaused || showConcludedMessage || isStreaming}
                              onOpen={() => { close(); setOratorsStudioOpen(true) }}
                            />
                          </div>
                        )}

                        {/* How long Bede thinks before answering, for this sitting,
                            when the parent allows the learner to choose. */}
                        {sessionConfig.student_reply_choice !== false && <ReplyDepthControl />}

                        {role === 'child' && (
                          <button type="button" data-more-item="" className={MORE_ITEM_CLASS}
                            onClick={() => { close(); setIntroReopened(true) }}>
                            <HelpCircle size={16} aria-hidden="true" /> {t('tutorSession.meetBedeAgainTooltip')}
                          </button>
                        )}

                        {role === 'parent' && (
                          <button type="button" data-more-item="" className={MORE_ITEM_CLASS} disabled={isStreaming}
                            onClick={() => { close(); handleEndSession() }}>
                            <FileText size={16} aria-hidden="true" /> {t('tutorSession.endSessionTooltip')}
                          </button>
                        )}

                        {/* A child's feedback is offered beside the lesson; a grown-up's
                            is in Grown-ups below. */}
                        {role === 'child' && feedbackEnabled && (
                          <button type="button" data-more-item="" className={MORE_ITEM_CLASS}
                            onClick={() => { close(); setShowFeedback(true) }}>
                            <MessageSquare size={16} aria-hidden="true" /> {t('tutorSession.feedback')}
                          </button>
                        )}
                      </MoreGroup>
                    )}

                    {/* Look and sound: how the lesson looks and sounds to this
                        child. The theme is hidden when the parent has locked the
                        look; the speed only while Bede's voice can speak. */}
                    {((role === 'parent' || !sessionConfig.appearance_locked) || (voiceCanSpeak && sessionConfig.voice_narration_enabled !== false)) && (
                      <MoreGroup title={t('moreMenu.lookAndSound')}>
                        {/* Appearance lock: when the parent has locked this student's
                            chat appearance, the picker simply isn't rendered in a
                            child session — the device keeps whatever look it already
                            has. A parent-role session still gets it, so the parent
                            can set the look on the child's own device and then leave
                            it locked. */}
                        {(role === 'parent' || !sessionConfig.appearance_locked) && (
                          <ThemePicker
                            theme={theme} onSelect={setThemeId} bubble={bubble} onSelectBubble={setBubbleId}
                            label={t('themePicker.backgroundTheme')}
                          />
                        )}

                        {/* How fast Bede talks: the child's own per-device choice
                            (useVoiceSpeed). Only while Bede's voice can speak and
                            is not muted, so it never offers a speed for silence. */}
                        {voiceCanSpeak && sessionConfig.voice_narration_enabled !== false && (
                          <VoiceSpeedControl />
                        )}
                      </MoreGroup>
                    )}

                    {/* Grown-ups: for the parent or educator, not the child. */}
                    {role !== 'child' && feedbackEnabled && (
                      <MoreGroup title={t('moreMenu.grownUps')}>
                        <button type="button" data-more-item="" className={MORE_ITEM_CLASS}
                          onClick={() => { close(); setShowFeedback(true) }}>
                          <MessageSquare size={16} aria-hidden="true" /> {t('tutorSession.feedback')}
                        </button>
                      </MoreGroup>
                    )}

                    {/* Log out is the last ordinary row, after a divider, for
                        everyone; the debug panel sits beneath it, muted. */}
                    <div className="mt-1 border-t border-sage-100 pt-1">
                      <button type="button" data-more-item="" className={MORE_ITEM_CLASS}
                        onClick={() => { flushLessonSaving([currentSubject]); logout({ forgetPlace: true }); navigate('/') }}>
                        <LogOut size={16} aria-hidden="true" /> {t('tutorSession.logoutTooltip')}
                      </button>
                    </div>

                    {/* Voice-flow debug panel — a developer/tester tool, not
                        something an ordinary parent or child ever needs, so it
                        sits last, behind a divider, in muted text, apart from
                        the real session controls above it. */}
                    <div className="mt-1 border-t border-gray-200 pt-1">
                      <button type="button" data-more-item=""
                        onClick={() => { close(); setShowDebug((v) => !v) }}
                        className={`${MORE_ITEM_CLASS} !text-xs !text-gray-400 hover:!text-gray-600`}>
                        <Bug size={14} aria-hidden="true" /> {showDebug ? t('chat.debugHide') : t('chat.debugShow')}
                      </button>
                    </div>
                  </>
                )}
              </MoreMenu>
            </div>
          </div>
        </div>
      </header>

      {showFeedback && token && <FeedbackModal token={token} onClose={() => setShowFeedback(false)} />}

      {/* ── Full-height chat ── */}
      {/* The parent's reading-presentation settings ride on this one element.
          letter-spacing, word-spacing, line-height and font-size all inherit,
          so nothing downstream has to know they exist — and <main> already
          wraps both the lesson text and the break cards, which is the right
          scope: a child who needs larger text needs it when Bede offers them
          a break too. Deliberately NOT a display:contents wrapper (that has a
          history of dropping elements out of the accessibility tree) and
          deliberately not the page root, which would restyle the session
          chrome as well. readingStyle returns {} when every value is default,
          so a family who never touches this renders exactly as before.

          The value is the EFFECTIVE one — the parent's per-student setting,
          or the child's own per-device adjustment of it while the parent has
          not changed their mind since. See useReadingPresentation.ts. Note
          the demo applies the equivalent style at <html> instead, because its
          control is global and it has no chrome/lesson split worth keeping;
          what a user can see and do is the same either way. */}
      <main className="flex-1 overflow-hidden relative" style={readingStyle(readingPresentation)}>
        {showIntro ? (
          <MeetBede
            studentName={sessionConfig.student_name}
            gradeStage={sessionConfig.grade_stage}
            onDone={() => { markIntroSeen(); setIntroReopened(false) }}
          />
        ) : (
        <>
        {/* Session-concluded overlay — the session cap reached (every grade) */}
        {showConcludedMessage && (
          <div className="absolute inset-0 z-20 flex items-center justify-center bg-parchment-50/90 backdrop-blur-sm p-6">
            <div className="bg-white rounded-2xl border border-sage-200 shadow-xl p-8 max-w-sm w-full text-center">
              <div className="mx-auto mb-4 w-12 h-12 rounded-full bg-sage-100 flex items-center justify-center">
                <Check size={24} className="text-sage-600" />
              </div>
              <h2 className="text-xl font-display font-bold text-gray-800 mb-2">{t('tutorSession.greatWorkToday')}</h2>
              <p className="text-sm text-gray-600 mb-1">
                {t('tutorSession.finishedLearningTime', { name: sessionConfig.student_name })}
              </p>
              <p className="text-sm text-gray-500">{t('tutorSession.wrappingUp')}</p>
            </div>
          </div>
        )}
        {/* K-3's optional 20-minute break — SUGGESTED, never imposed. A
            banner rather than a full-screen overlay on purpose: it sits
            beside the lesson instead of interrupting it, so a child who is
            genuinely settled can wave it off in one tap and keep working
            toward the 40-minute mark. The mandatory hourly break below is
            unaffected and still has no dismiss button. */}
        {showBreakSuggestion && suggestedBreak && (
          <div className="absolute inset-x-0 top-0 z-10 p-3">
            <div className="mx-auto max-w-md rounded-2xl border border-sage-200 bg-white shadow-lg p-4">
              <div className="flex items-start gap-3">
                <Footprints size={20} className="mt-0.5 flex-shrink-0 text-sage-600" />
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium text-gray-800">
                    {t('tutorSession.breakSuggestionTitle', {
                      minutes: suggestedBreak.mark * suggestedBreakIntervalMinutes(sprintMinutes),
                    })}
                  </p>
                  <p className="mt-0.5 text-xs text-gray-500">{t('tutorSession.breakSuggestionBody')}</p>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <button
                      onClick={() => setAcceptedBreakKey(suggestedBreak.key)}
                      className="rounded-xl bg-sage-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sage-700"
                    >
                      {t('tutorSession.breakSuggestionTake')}
                    </button>
                    <button
                      onClick={() => setDismissedBreakKey(suggestedBreak.key)}
                      className="rounded-xl border border-gray-200 px-3 py-1.5 text-xs font-medium text-gray-600 hover:bg-gray-50"
                    >
                      {t('tutorSession.breakSuggestionKeepGoing')}
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        )}
        {/* A break the child chose. Same full-screen treatment as a
            mandatory one — the point is to be away from the device — but it
            ends when they say so rather than on a clock, and it cannot
            outlive the 20-minute mark it belongs to. */}
        {voluntaryBreakActive && suggestedBreak && (
          <div className="absolute inset-0 z-10 flex items-center justify-center bg-parchment-50/90 backdrop-blur-sm p-6">
            <div className="bg-white rounded-2xl border border-sage-200 shadow-xl p-8 max-w-sm w-full text-center">
              <Footprints size={36} className="mx-auto mb-4 text-sage-500" />
              <h2 className="text-xl font-display font-bold text-gray-800 mb-2">
                {t('tutorSession.voluntaryBreakTitle')}
              </h2>
              <p className="text-sm text-gray-600 mb-4">
                {t('tutorSession.voluntaryBreakBody', { name: sessionConfig.student_name })}
              </p>
              {breakActivity && (
                <div className="bg-sage-50 border border-sage-200 rounded-xl px-4 py-3 mb-4 text-sm text-sage-800">
                  {(t('breakActivities', { returnObjects: true }) as string[])[breakActivity.index]}
                </div>
              )}
              <button
                onClick={() => {
                  setAcceptedBreakKey(null)
                  setDismissedBreakKey(suggestedBreak.key)
                }}
                className="rounded-xl bg-sage-600 px-4 py-2 text-sm font-medium text-white hover:bg-sage-700"
              >
                {t('tutorSession.voluntaryBreakResume')}
              </button>
            </div>
          </div>
        )}
        {/* Break overlay */}
        {!showConcludedMessage && isOnBreak && (
          <div className="absolute inset-0 z-10 flex items-center justify-center bg-parchment-50/90 backdrop-blur-sm p-6">
            <div className="bg-white rounded-2xl border border-amber-200 shadow-xl p-8 max-w-sm w-full text-center">
              {isEyeRestBreak ? (
                <>
                  <Eye size={36} className="mx-auto mb-4 text-amber-500" />
                  <h2 className="text-xl font-display font-bold text-gray-800 mb-2">{t('tutorSession.eyeRestBreakTitle')}</h2>
                  <p className="text-sm text-gray-600 mb-1">{t('tutorSession.eyeRestBreakBody', { name: sessionConfig.student_name })}</p>
                  <p className="text-sm text-gray-500 mb-4">{t('tutorSession.eyeRestBreakDuration', { minutes: eyeRestMin })}</p>
                  {breakActivity && (
                    <div className="bg-amber-50 border border-amber-200 rounded-xl px-4 py-3 mb-4 text-sm text-amber-800">
                      {(t('breakActivities', { returnObjects: true }) as string[])[breakActivity.index]}
                    </div>
                  )}
                  <div className="text-3xl font-mono font-bold text-amber-600 mb-1">{fmtTime(breakRemainingSecs)}</div>
                  <p className="text-xs text-gray-400">{t('tutorSession.untilYouCanContinue')}</p>
                </>
              ) : (
                <>
                  <Coffee size={36} className="mx-auto mb-4 text-amber-500" />
                  <h2 className="text-xl font-display font-bold text-gray-800 mb-2">{t('tutorSession.breakTimeTitle')}</h2>
                  <p className="text-sm text-gray-600 mb-1">{t('tutorSession.breakTimeBody', { name: sessionConfig.student_name })}</p>
                  <p className="text-sm text-gray-500 mb-4">{t('tutorSession.breakTimeInstructions')}</p>
                  {breakActivity && (
                    <div className="bg-amber-50 border border-amber-200 rounded-xl px-4 py-3 mb-4 text-sm text-amber-800">
                      {(t('breakActivities', { returnObjects: true }) as string[])[breakActivity.index]}
                    </div>
                  )}
                  <div className="text-3xl font-mono font-bold text-amber-600 mb-1">{fmtTime(breakRemainingSecs)}</div>
                  <p className="text-xs text-gray-400">{t('tutorSession.untilNextBlock')}</p>
                </>
              )}
            </div>
          </div>
        )}
        {!sessionStartedAt ? (
          <div role="status" className="h-full flex flex-col items-center justify-center gap-4">
            <Loader2 size={28} className="text-navy-500 animate-spin" />
            <p className="text-sm text-gray-500">{t('tutorSession.loadingSession')}</p>
          </div>
        ) : (
        <SocraticChat
          breakActive={isPaused || showConcludedMessage}
          gradeStage={sessionConfig.grade_stage}
          /* Null while paused or concluded: the chat is not taking turns, so
             there is no task to budget and a stale countdown would only make
             Bede wind down a thread nobody is on. */
          remainingSecs={isPaused || showConcludedMessage ? null : taskBudgetSecs}
          makeRoom={showMoveOn}
        />
        )}
        </>
        )}
      </main>

      {/* Today's time for this subject is up. A row under the chat, so it
          takes height from the conversation and has to stay small: on a phone
          it is one row of buttons, and at very large text they get shorter
          words (SocraticChat also makes room then). The sentences are still
          read out. Measured in a real browser, not by the tests. */}
      {showMoveOn && (
        <div data-testid="move-on" className={MOVE_ON_BAR}>
          <div className="mx-auto flex max-w-md flex-wrap items-center justify-center gap-[8px]">
            <div role="status" className={MOVE_ON_WORDS}>
              <p className="text-sm font-medium text-gray-800">{t('today.moveOnTitle')}</p>
              <p className="text-xs text-gray-500">{t('today.moveOnBody')}</p>
              {nextOnList?.kind === 'activity' && (
                <p className="text-sm text-gray-700 break-words">
                  {t('today.moveOnNextActivity', { title: nextOnList.title, interpolation: { escapeValue: false } })}
                </p>
              )}
            </div>
            <button type="button" aria-label={t(anotherOpen ? 'today.moveOnNext' : 'today.moveOnFinish')} onClick={() => {
                nextSubject()
                // Finishing with an activity still on the list: show it.
                if (!anotherOpen && planList?.some((i) => i.kind === 'activity')) setDrawerOpen(true)
              }}
              className={`${MOVE_ON_BUTTON} bg-sage-600 text-white hover:bg-sage-700`}>
              <span className={MOVE_ON_LONG}>{t(anotherOpen ? 'today.moveOnNext' : 'today.moveOnFinish')}</span>
              <span className={MOVE_ON_SHORT} aria-hidden="true">
                {t(anotherOpen ? 'today.moveOnNextShort' : 'today.moveOnFinishShort')}
              </span>
            </button>
            <button type="button" onClick={() => setKeptSubjects((kept) => new Set(kept).add(currentSubject))}
              className={`${MOVE_ON_BUTTON} border border-gray-200 text-gray-700 hover:bg-gray-50`}>
              {t('today.moveOnStay')}
            </button>
            {nextOnList?.kind === 'activity' && (
              // Hidden at very large text; the subject button opens the same list.
              <button type="button" onClick={() => setDrawerOpen(true)} aria-label={t('today.moveOnShowList')}
                className={`${MOVE_ON_BUTTON} ${MOVE_ON_LIST} border border-gray-200 text-gray-700 hover:bg-gray-50`}>
                <ListChecks size={18} aria-hidden="true" />
                <span className={MOVE_ON_LIST_WORDS}>{t('today.moveOnShowList')}</span>
              </button>
            )}
          </div>
        </div>
      )}

      {/* ── Subject drawer ── */}
      <SubjectDrawer
        open={drawerOpen}
        subjects={sessionConfig.subjects}
        currentSubject={currentSubject}
        completed={subjectsCompleted}
        config={sessionConfig}
        onNext={nextSubject}
        onClose={() => setDrawerOpen(false)}
        disabled={isStreaming}
      />
    </div>
  )
}

function SessionSummaryView({
  summary, loading, onDone, onEmail,
}: {
  summary: string
  loading: boolean
  onDone: () => void
  /** Absent when this installation does not email session notes; the form is then not shown. */
  onEmail?: (email: string) => Promise<void>
}) {
  const { t } = useTranslation()
  const [email, setEmail] = useState('')
  const [emailStatus, setEmailStatus] = useState<'idle' | 'sending' | 'sent' | 'error'>('idle')
  const [emailError, setEmailError] = useState('')

  const handleSendEmail = async (e: React.FormEvent) => {
    e.preventDefault()
    setEmailStatus('sending')
    setEmailError('')
    if (!onEmail) return
    try {
      await onEmail(email)
      setEmailStatus('sent')
    } catch (err) {
      setEmailStatus('error')
      setEmailError(err instanceof Error ? err.message : t('tutorSession.couldNotSendEmail'))
    }
  }

  return (
    <div className="min-h-screen bg-parchment-50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl shadow-lg border border-navy-100 w-full max-w-xl p-8">
        <div className="text-center mb-6">
          <FileText size={36} className="mx-auto mb-3 text-navy-500" />
          <h1 className="text-xl font-display font-bold text-gray-800">{t('tutorSession.summaryTitle')}</h1>
          <p className="text-sm text-gray-500 mt-1">{t('tutorSession.summarySubtitle')}</p>
        </div>
        {loading ? (
          <div className="text-center py-12 text-navy-500 animate-pulse-soft">
            <PenLine size={28} className="mx-auto mb-3" />
            <p className="text-sm">{t('tutorSession.writingSummary')}</p>
          </div>
        ) : (
          <>
            <div className="prose prose-sm max-w-none text-gray-700 leading-relaxed whitespace-pre-wrap bg-parchment-50 rounded-xl p-5 border border-parchment-200 font-serif text-sm">
              {renderEmphasis(summary)}
            </div>

            {onEmail && <div className="mt-6 pt-6 border-t border-navy-100">
              {emailStatus === 'sent' ? (
                <div className="flex items-center gap-2 text-sm text-green-700 bg-green-50 border border-green-200 rounded-xl px-4 py-3">
                  <Check size={18} className="shrink-0" />
                  {t('tutorSession.sentTo', { email })}
                </div>
              ) : (
                <form onSubmit={handleSendEmail}>
                  <label htmlFor="summary-email" className="flex items-center gap-1.5 text-sm font-semibold text-navy-700 mb-1.5">
                    <Mail size={15} />
                    {t('tutorSession.emailLabel')}
                  </label>
                  <p className="text-xs text-gray-500 mb-2.5">
                    {t('tutorSession.emailDisclaimer')}
                  </p>
                  <div className="flex gap-2">
                    <input
                      id="summary-email"
                      type="email"
                      required
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder={t('tutorSession.emailPlaceholder')}
                      className="flex-1 min-w-0 px-3 py-2.5 rounded-xl border border-gray-300 text-sm focus:outline-none focus:ring-2 focus:ring-navy-400"
                    />
                    <button
                      type="submit"
                      disabled={emailStatus === 'sending'}
                      className="px-4 py-2.5 bg-navy-100 text-navy-700 rounded-xl font-semibold text-sm hover:bg-navy-200 transition-colors disabled:opacity-50 shrink-0"
                    >
                      {emailStatus === 'sending' ? <Loader2 size={16} className="animate-spin" /> : t('tutorSession.send')}
                    </button>
                  </div>
                  {emailStatus === 'error' && (
                    <p className="text-xs text-red-600 mt-2">{emailError}</p>
                  )}
                </form>
              )}
            </div>}
          </>
        )}
        <button
          onClick={onDone}
          className="mt-6 w-full py-3 bg-navy-500 text-white rounded-xl font-semibold hover:bg-navy-600 transition-colors"
        >
          {t('tutorSession.doneReturnHome')}
        </button>
      </div>
    </div>
  )
}
