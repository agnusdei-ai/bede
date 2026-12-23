import { useState, useRef, useCallback, useEffect, useMemo, lazy, Suspense } from 'react'
import { MIC_GETTING_READY, micStatusClass, micStatusFor } from './micStatus'
import { useTranslation, Trans } from 'react-i18next'
import type { TFunction } from 'i18next'
import { BookOpenCheck, Calculator, AudioLines, Map as MapIcon, Send, Loader2, Mic, Volume2, VolumeX, PenLine, FileUp, X, ShieldAlert, Lock, Sparkles, KeyRound, Mail, Check, FlaskConical, ArrowLeft, ChevronDown, ChevronUp, AlertCircle, MessageSquare, Star, GraduationCap, Coffee, Globe, LogOut, CheckCircle2, Radio, Footprints, Pause, Play } from 'lucide-react'
import {
  streamTutorChat, deriveTimeOfDay, logout, getDemoConfig,
  generateDemoCode, loginWithCode, emailTrialSummary, streamSandboxDemoChat,
  isFeedbackEnabled, submitFeedback, extractNarrationText,
  fetchDiagnosticSummary, streamDiagnosticChat, fetchAvailableLocales, fetchDemoActivity,
  TrialSessionEndedError, TrialEmailCappedError, DiagnosticPreviewQuotaExceededError, DEMO_GRADES,
  SUBJECT_LABELS, MASTERY_SUBJECTS, type Subject, type ChatMessage, type VisualAidData, type StreamChunk, type SessionConfig,
  type DemoParentConfig,
  type FeedbackCategory, type MasteryProfileSummary, type AvailableLocale,
  type DemoWorkLedger,
  type DemoPracticeDeliveryItem,
  type QuizQuestion,
} from './api'
import i18n from './i18n'
import { usePublicDemoClosed } from './publicDemoBeta'
import { useHybridVoiceInput } from './useHybridVoiceInput'
import { useTranscriptWords } from './useTranscriptWords'
import { useTextToSpeech, unlockSpeechForSession, type SpeechStream } from './useTextToSpeech'
import { clearSpeechCache } from './speechCache'
import { renderEmphasis } from './renderEmphasis'
import DebugOverlay from './DebugOverlay'
import { logDebug } from './debugBus'
import { readerFacingError } from './networkFailure'
import { useVoiceModePreference } from './useVoiceModePreference'
import { createHoldHandlers } from './holdGesture'
// Lazily loaded: the drawing canvas is a heavyweight component most demo
// visits never open, and keeping it out of the entry bundle makes first
// paint lighter for everyone. It loads the moment the pencil is tapped
// (or Bede invites handwriting); the Suspense fallback below stays null
// because the wait is a one-time few-hundred-millisecond fetch at most.
const HandwritingCanvas = lazy(() => import('./HandwritingCanvas'))
import ThemePicker from './ThemePicker'
import { useChatTheme } from './useChatTheme'
import ParentControlsMenu, { readDemoParentControls, type DemoParentControls } from './ParentControls'
import MoreMenu, { MORE_ITEM_CLASS, MoreGroup } from './MoreMenu'
import {
  ACTIONS_CLASS, BRAND_CLASS, ESSAY_SLOT_CLASS, HEADER_CLASS, HEADER_ROW_CLASS, LESSON_CLASS, MORE_SLOT_CLASS,
  ORATOR_MENU_SLOT_CLASS, ORATOR_SLOT_CLASS, SUBJECT_BUTTON_CLASS,
} from './lessonHeaderLayout'
import DemoParentSetup from './DemoParentSetup'
import EssayStudio from './EssayStudio'
import EssayStudioEntry from './EssayStudioEntry'
import OratorsStudio from './OratorsStudio'
import OratorsStudioEntry from './OratorsStudioEntry'
import {
  getPhase, effectiveSessionCap, fmtTime, SESSION_STUDY_MINUTES, SESSION_BREAK_MINUTES,
  getTimerConfig, getSuggestedBreak, SUGGESTED_BREAK_INTERVAL_MINUTES,
} from './gradeTimer'
import { clearPage as clearCanvasPage } from './canvasPersistence'
import { pickBreakActivity, BREAK_ACTIVITIES } from './breakActivities'
import { isDuplicateUtterance } from './dedupe'
import { PAUSE_CHUNK_TYPE, pausedNoticeClass, pauseToggleClass } from './lessonPause'
import { IDLE_CHECK_INTERVAL_MS, idleStatus } from './idleTimeout'
import VisualAidCard from './VisualAidCard'
import { AgnusDeiLogo, AgnusDeiMark, TrademarkNotice, TrademarkSup } from './BedeMark'
import { Fleuron, IlluminatedInitial, IlluminatedPage } from './IlluminatedPage'
import { useConsent } from './useConsent'
import ConsentModal from './ConsentModal'
import { dismissKeyboard } from './dismissKeyboard'
import DemoPracticeCoach from './DemoPracticeCoach'
import DemoPracticeDelivery from './DemoPracticeDelivery'
import QuizRunner from './QuizRunner'
import { useCanvasAfterSpeech } from './useCanvasAfterSpeech'
import K2MathPractice from './K2MathPractice'
import K2PhonicsPractice from './K2PhonicsPractice'
import MapPractice from './MapPractice'
import LogicPractice from './LogicPractice'
import MusicPractice from './MusicPractice'
import InstrumentPractice from './InstrumentPractice'
import EarTraining from './EarTraining'
import { stopAllTones } from './toneEngine'
import ClassicalPractice from './ClassicalPractice'
import type { ClassicalLanguage } from './classicalPracticeTypes'
import { demoClassicalTransport, demoLogicTransport, demoMapTransport, demoEarTransport, demoMusicTransport, demoInstrumentTransport, demoMathTransport, demoOratorTransport, demoPhonicsTransport, fetchVoiceAvailable } from './api'
import VoiceSpeedControl from './VoiceSpeedControl'
import FaithTraditionSelect from './FaithTraditionSelect'

interface DisplayMessage {
  id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  tool?: string
  visualAid?: VisualAidData
  /** The subject this message belongs to. Only the current subject's
   *  messages go back to Bede, as in the app, so a new subject's opening
   *  turn starts fresh rather than continuing the last subject's talk. */
  subject?: Subject
}

// Real bug this fixes: history sent back to Claude on every subsequent turn
// used to drop tool-card and visual-aid messages entirely (`!m.tool &&
// !m.visualAid`) — so from Bede's own perspective, a turn where it only
// called show_visual_aid (no other text) looked like it said NOTHING at
// all. In Art & Music, this meant a child saying "I see the picture" after
// Bede showed one looked to Bede like an unprompted remark following its
// own silence — and the most natural read of that is "my last attempt must
// not have worked," so it would show the same image again ("Here it is
// properly"). The same blank-turn gap applied to every other tool
// (hints, narration prompts, celebrations, faith connections), just less
// visibly than a repeated picture. Tool-card content is already real
// natural-language text Bede said to the child, so folding it back in as
// ordinary assistant text — plus a synthesized description for visual aids,
// which have no natural text of their own — gives Bede real continuity
// instead of a blank spot for everything it did outside of typed prose.
/** The history sent with a turn: this subject's messages only. The demo
 * shows one running conversation across subjects, but Bede sees each
 * subject on its own, as the app does (owner report 2026-11-29: Living
 * Books opened by carrying on the Morning Time prayer). A message with no
 * subject, saved before this rule, belongs to none and is left out. */
export function historyFor(messages: DisplayMessage[], subject: Subject): ChatMessage[] {
  return messages
    .filter((m) => m.subject === subject)
    .map(toApiMessage)
    .filter((m): m is ChatMessage => m !== null)
}

function toApiMessage(m: DisplayMessage): ChatMessage | null {
  if (m.role === 'system') return null
  if (m.visualAid) {
    return {
      role: m.role,
      content: `[Showed a picture: "${m.visualAid.title}" by ${m.visualAid.creator} (${m.visualAid.year})]`,
    }
  }
  if (!m.content.trim()) return null
  return { role: m.role, content: m.content }
}

// A fetch() that fails at the network/connection level (DNS, connection
// refused, TLS, offline) rejects with a bare TypeError, not an HTTP error —
// browsers word it differently ("Failed to fetch" in Chrome, "Load failed"
// in Safari) and neither is meaningful to a visitor. Render's free tier
// spins the backend down after 15 minutes idle and refuses connections
// outright while it cold-starts back up, which is exactly this case, so
// point at that rather than surfacing the raw browser wording.
// t is optional — most call sites in this file don't yet have translated
// fallback copy (see docs/LOCALIZATION.md's disclosed scope boundary: this
// pass covers CodeScreen, not every error path in the app), so this keeps
// working with the English default for those, while CodeScreen's own call
// site passes t to translate both the network-error message and its fallback.
function friendlyErrorMessage(err: unknown, fallback: string, t?: TFunction): string {
  // Record the real error BEFORE substituting a friendly one. This function
  // deliberately replaces a precise signal with a reassuring guess, which is
  // right for a child on a tablet and actively harmful for whoever has to
  // diagnose it: on 2026-08-04 a CSP misconfiguration surfaced here as "it
  // may be waking up after being idle", the original TypeError was dropped
  // on the floor, and the resulting hunt cost hours. The friendly text
  // below is unchanged — this only stops the truth being discarded on the
  // way to it. See diagnostics.ts.
  const e = err as Error
  logDebug(`error→friendly ${e?.name ?? typeof err}: ${e?.message ?? String(err)}`)
  if (err instanceof TypeError) {
    // A bare TypeError from fetch means no response was received at all —
    // CSP block, CORS rejection, DNS failure, or genuinely offline. The
    // wording below guesses "idle backend" because that was the common
    // case on Render's free tier; it is a guess, not a diagnosis, and the
    // CSP/fetch lines in the debug panel are what distinguish them.
    return t ? t('common.networkError') : "Could not reach the server. It may be waking up after being idle. Wait a few seconds and try again."
  }
  return err instanceof Error ? err.message : fallback
}

// ── Session persistence (survives an app-switch / backgrounded-tab reload) ───
//
// Real bug this fixes: every piece of demo session state — token, code,
// mode, the whole conversation — lived only in React's in-memory state,
// with no sessionStorage backing at all. iOS Safari (and other mobile
// browsers under memory pressure) reclaims memory from a backgrounded tab
// and reloads it from scratch the next time it's foregrounded — wiping
// every bit of that state instantly. A child switching to another app
// mid-lesson (to look something up, say) and coming back saw the whole
// demo reset to "Generate my code," conversation and all, with zero
// warning. sessionStorage (not localStorage) matches this session's own
// existing lifetime convention — gone once the tab actually closes, same
// as NAME_STORAGE_KEY/GRADE_STORAGE_KEY above — a reload is not a close.
const AUTH_STORAGE_KEY = 'bede-demo-auth'
const CHAT_STORAGE_PREFIX = 'bede-demo-chat-'

interface StoredAuth {
  token: string
  code: string
}

function loadStoredAuth(): StoredAuth | null {
  try {
    const raw = sessionStorage.getItem(AUTH_STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw)
    if (typeof parsed?.token !== 'string' || typeof parsed?.code !== 'string') return null
    return parsed
  } catch {
    return null
  }
}

function saveStoredAuth(token: string, code: string): void {
  try {
    sessionStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify({ token, code }))
  } catch {
    // best-effort — a failed save just means a reload can't resume this session, same as before this fix
  }
}

function clearStoredAuth(): void {
  try {
    sessionStorage.removeItem(AUTH_STORAGE_KEY)
  } catch {
    // best-effort
  }
}

interface PersistedChatState {
  subject: Subject
  subjectsCompleted: Subject[]
  messages: DisplayMessage[]
}

function loadChatState(code: string): PersistedChatState | null {
  try {
    const raw = sessionStorage.getItem(CHAT_STORAGE_PREFIX + code)
    if (!raw) return null
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed?.messages) || typeof parsed?.subject !== 'string') return null
    return parsed
  } catch {
    return null
  }
}

function saveChatState(code: string, state: PersistedChatState): void {
  try {
    sessionStorage.setItem(CHAT_STORAGE_PREFIX + code, JSON.stringify(state))
  } catch {
    // best-effort
  }
}

function clearChatState(code: string): void {
  // Spoken lines kept in memory for the session go with it (speechCache.ts).
  clearSpeechCache()
  try {
    sessionStorage.removeItem(CHAT_STORAGE_PREFIX + code)
    // Essay Studio's safety copies of writing not yet saved (EssayStudio.tsx):
    // gone with the demo session, like the chat.
    for (const key of Object.keys(sessionStorage)) {
      if (key.startsWith('bede-essay-unsaved:')) sessionStorage.removeItem(key)
    }
  } catch {
    // best-effort
  }
}

// ── Self-service code login — the sole way into the demo ─────────────────────
//
// One click mints a fresh, one-time 6-digit code (POST /auth/demo-code) and
// immediately exchanges it for a session (POST /auth/login) — no key to
// paste, no PIN to remember, no separate "enter your code" step. The
// operator's real Anthropic key stays obscured server-side the whole time
// (see api.ts). Each code is independent, so concurrent visitors never
// collide with each other — unlike the shared-PIN trial this once had,
// which is why that tier was removed.

// Survives a session-ended retry, an explicit logout, or a page reload
// within the same tab — none of those should force the visitor to re-type
// their child's name or re-pick a grade and land back on a "Guest" session
// they never asked for. Session-only (not localStorage): cleared when the
// tab closes, same lifetime as every other piece of demo session state.
const NAME_STORAGE_KEY = 'bede-demo-student-name'
const GRADE_STORAGE_KEY = 'bede-demo-grade'
// The optional "what are we already covering at home" note behind the
// Continuing Mastery card (see ChatScreen's continuingMastery section below
// and CLAUDE.md's "Continuing Mastery (demo)") — same session-only
// persistence lifetime as name/grade above.
const UNIT_STORAGE_KEY = 'bede-demo-current-unit'
// Optional label for the visiting family's own church tradition (e.g.
// "Baptist", "Catholic", "Non-denominational") — threaded to
// SessionConfig.faith_tradition (routers/tutor.py's _demo_session_config)
// so Bede can frame Scripture & Bible Study / Saints & Catechism content
// consistently with it, since the demo shows both modules to every
// visitor regardless of background. Same session-only persistence
// lifetime as the fields above.
const FAITH_STORAGE_KEY = 'bede-demo-faith-tradition'
// Chosen at CodeScreen's own language toggle, per visit — mirrors
// homeschool-tutor's per-login model (docs/LOCALIZATION.md) but the demo has
// no persisted auth store to restore from, so sessionStorage fills that role
// here, same lifetime as the name/grade keys above.
const LOCALE_STORAGE_KEY = 'bede-demo-locale'

// The stage envelopes the backend's demo_grade_to_stage() uses, mirrored here so the
// handwriting canvas can scale its composition ruling to the child. The
// demo default (no grade picked) is grade 4, hence the '3-5' fallback.
// Upper-school practice uses the older-learner ruling, not a lower-grade learning target.
function demoGradeStage(grade: string): string {
  if (grade === 'K' || grade === '1' || grade === '2') return 'K-2'
  if (['6', '7', '8', '9', '10', '11', '12'].includes(grade)) return '6-8'
  return '3-5'
}

// Whether this visitor is in the K-3 band that gets the optional 20-minute
// break rhythm offered by default. Uses the live grade already on the current
// session config, not a second sessionStorage read during render, so the timer
// stays keyed to the same source of truth the rest of the session does. The
// demo default (no grade picked) is grade 4, i.e. false.
function demoIsYounger(grade: string): boolean {
  return getTimerConfig(grade).isYounger
}

export function CodeScreen({ onLoggedIn, notice }: {
  onLoggedIn: (token: string, code: string) => void
  /** Why the last session ended, when the demo ended it on its own. */
  notice?: 'paused-idle'
}) {
  const { t } = useTranslation()
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [studentName, setStudentName] = useState(() => sessionStorage.getItem(NAME_STORAGE_KEY) ?? '')
  const [grade, setGrade] = useState(() => sessionStorage.getItem(GRADE_STORAGE_KEY) ?? '')
  const [currentUnit, setCurrentUnit] = useState(() => sessionStorage.getItem(UNIT_STORAGE_KEY) ?? '')
  const [faithTradition, setFaithTradition] = useState(() => sessionStorage.getItem(FAITH_STORAGE_KEY) ?? '')
  // Shown when code generation runs long — almost always the demo backend
  // waking from its idle sleep, not a failure. Naming what's happening
  // keeps a visitor from abandoning a spinner that WILL finish.
  const [slowHint, setSlowHint] = useState(false)
  const { hasConsented, giveConsent } = useConsent()
  const formContainerRef = useRef<HTMLDivElement>(null)
  // Real reported gap: the "Privacy Notice" link in the amber box below
  // just opened the static privacy.html page in a new tab — for a
  // returning visitor (hasConsented already true, so ConsentModal never
  // auto-shows), clicking it did nothing "for acceptance" at all. This
  // lets that same click re-surface ConsentModal on demand, same as a
  // first-time visitor sees it, with the static page still reachable from
  // inside the modal for the full text.
  const [reviewConsent, setReviewConsent] = useState(false)

  // Language toggle — only rendered when the backend actually offers a
  // non-English locale (GET /auth/locales). Restored from sessionStorage so
  // a reload within the same tab doesn't silently revert to English, same
  // persistence lifetime as the name/grade fields above.
  const [availableLocales, setAvailableLocales] = useState<AvailableLocale[]>([])
  const [selectedLocale, setSelectedLocale] = useState(() => sessionStorage.getItem(LOCALE_STORAGE_KEY) ?? 'en')

  useEffect(() => {
    fetchAvailableLocales().then(setAvailableLocales)
  }, [])

  useEffect(() => {
    if (selectedLocale !== 'en') i18n.changeLanguage(selectedLocale)
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const chooseLocale = (code: string) => {
    setSelectedLocale(code)
    sessionStorage.setItem(LOCALE_STORAGE_KEY, code)
    i18n.changeLanguage(code)
  }

  // React 18's JSX doesn't recognize the `inert` DOM attribute (it's a
  // recent-ish addition — React only started passing it through in 19), so
  // it's set imperatively as the real IDL property instead. This is what
  // actually makes the dimmed form behind the modal unreachable — by tab
  // order, screen readers, and clicks alike — not just visually obscured.
  useEffect(() => {
    if (formContainerRef.current) formContainerRef.current.inert = !hasConsented || reviewConsent
  }, [hasConsented, reviewConsent])

  // The learner's name and grade are required on this screen (owner
  // direction 2026-11-29). The API keeps both optional, because the survey
  // pages mint demo codes with neither, so the requirement lives here.
  const missingName = !studentName.trim()
  const missingGrade = !grade
  const [triedStart, setTriedStart] = useState(false)

  const handleClick = async () => {
    unlockSpeechForSession() // must happen synchronously in this gesture — see useTextToSpeech.ts
    if (missingName || missingGrade) {
      setTriedStart(true)
      setError(t('codeScreen.requiredFields'))
      document.getElementById(missingName ? 'student-name' : 'student-grade')?.focus()
      return
    }
    setLoading(true)
    setError('')
    const slowTimer = setTimeout(() => setSlowHint(true), 2500)
    try {
      const code = await generateDemoCode(studentName, grade, currentUnit, faithTradition)
      const { token } = await loginWithCode(code, selectedLocale)
      if (studentName.trim()) sessionStorage.setItem(NAME_STORAGE_KEY, studentName.trim())
      if (grade) sessionStorage.setItem(GRADE_STORAGE_KEY, grade)
      if (currentUnit.trim()) sessionStorage.setItem(UNIT_STORAGE_KEY, currentUnit.trim())
      if (faithTradition.trim()) sessionStorage.setItem(FAITH_STORAGE_KEY, faithTradition.trim())
      onLoggedIn(token, code)
    } catch (err) {
      setError(friendlyErrorMessage(err, t('codeScreen.couldNotStartSession'), t))
      setLoading(false)
    } finally {
      clearTimeout(slowTimer)
      setSlowHint(false)
    }
  }

  return (
    <>
    {/* The entry form renders underneath the consent modal from the start,
        rather than being swapped out for it — a visitor sees the real UI
        (dimmed) with the notice popped up on top, not a blank screen
        wearing a dialog. `inert` (set imperatively above) keeps it
        correctly unreachable (tab order, screen readers, clicks) until
        consent is given — the same guarantee the old "gate before the form
        even exists" approach had, just visually softer. See useConsent.ts
        for the localStorage flag this checks/sets. */}
    <div
      ref={formContainerRef}
      className="min-h-screen bg-gradient-to-br from-parchment-100 via-parchment-50 to-gold-100 flex flex-col items-center justify-center gap-6 p-4"
    >
      {notice === 'paused-idle' && (
        <p role="status" className="w-full max-w-sm rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 text-center">
          {t('codeScreen.signedOutPausedIdle')}
        </p>
      )}
      {/* Public beta banner. Deliberately ABOVE the demo card and outside
          it: this screen's job is "try Bede now", and the launch offer is
          a separate errand. No pricing here — the full table lives on
          launch.html so the learner form stays the only thing to fill in.

          Relative href, not "/launch.html": demo/vite.config.ts uses
          `base: './'` and scripts/build_pages_site.sh nests demo/dist under
          publish/bede/, so the deployed page is /bede/launch.html. A
          root-relative link would 404 in production.

          Stateless by design — no dismiss flag, so it adds no browser
          storage key and nothing to declare in site/privacy/index.html's
          inventory (see demo/src/privacyInventory.test.ts). */}
      <a
        href="./launch.html"
        className="w-full max-w-sm block rounded-xl border border-gold-300 bg-white/80 px-4 py-3 text-center shadow-sm transition-colors hover:bg-white focus:outline-none focus:ring-2 focus:ring-navy-400"
      >
        <span className="block text-xs font-semibold uppercase tracking-wide text-navy-500">
          Demo beta ends December 31, 2026
        </span>
        <span className="block text-xs text-navy-700">Access closes automatically at midnight Central Time.</span>
        <span className="mt-0.5 block text-xs text-navy-700">
          Onboarding requests are open now.{' '}
          {/* Arrow outside the underlined span — an underlined arrow reads
              as a typo, not an affordance. */}
          <span className="font-medium text-navy-600 underline">Learn more</span>
          <span className="font-medium text-navy-600"> →</span>
        </span>
      </a>

      <div className={`w-full max-w-sm transition-opacity ${!hasConsented ? 'opacity-40' : ''}`}>
      <IlluminatedPage width="max-w-sm">
        {/* Language toggle — only rendered when this deployment offers one */}
        {availableLocales.length > 0 && (
          <div className="flex items-center justify-center gap-2 mb-5">
            <Globe size={13} className="text-gray-400" />
            <div className="flex rounded-lg border border-navy-200 overflow-hidden">
              <button
                type="button"
                onClick={() => chooseLocale('en')}
                className={`px-2.5 py-1 text-xs font-medium transition-colors ${
                  selectedLocale === 'en' ? 'bg-navy-500 text-white' : 'bg-white text-gray-600 hover:bg-navy-50'
                }`}
              >
                English
              </button>
              {availableLocales.map((l) => (
                <button
                  key={l.code}
                  type="button"
                  onClick={() => chooseLocale(l.code)}
                  className={`px-2.5 py-1 text-xs font-medium transition-colors border-l border-navy-200 ${
                    selectedLocale === l.code ? 'bg-navy-500 text-white' : 'bg-white text-gray-600 hover:bg-navy-50'
                  }`}
                >
                  {/* The backend's display name is "Spanish (Español)" — show
                      just the endonym, same reasoning as homeschool-tutor's
                      Login.tsx toggle. */}
                  {l.name.match(/\(([^)]+)\)/)?.[1] ?? l.name}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* The illuminated page (owner choice 2026-11-29): portrait in an
            oval frame, the illuminated title, one line, a fleuron. */}
        <div className="text-center">
          <div className="relative mx-auto mb-4 w-[96px]">
            <img src={`${import.meta.env.BASE_URL}bede-portrait.webp`} alt="Bede" className="h-[120px] w-[96px] rounded-[50%] border-2 border-sage-400 object-cover object-top shadow-md ring-2 ring-gold-300 ring-offset-4 ring-offset-parchment-50" />
            <AgnusDeiMark className="absolute -bottom-1 -right-3 h-[36px] w-[36px] drop-shadow-md" />
          </div>
          <h1 className="font-display text-4xl font-bold tracking-wide text-sage-800">
            <IlluminatedInitial word="Bede" /><TrademarkSup />
          </h1>
          <p className="mt-2 font-display text-base italic text-sage-700">{t('codeScreen.tagline')}</p>
        </div>
        <Fleuron />

        {/* Both required (owner direction 2026-11-29): Bede addresses the
            learner by name and adapts tone, narration pacing and vocabulary
            to the grade via GradeStage. */}
        <div className="space-y-3 mb-5">
          <div>
            <label htmlFor="student-name" className="block text-sm font-semibold text-sage-700 mb-1">
              {t('codeScreen.learnerName')}
            </label>
            <input
              id="student-name"
              type="text"
              aria-describedby="demo-name-help"
              required
              aria-required="true"
              aria-invalid={triedStart && missingName ? true : undefined}
              value={studentName}
              onChange={(e) => setStudentName(e.target.value)}
              maxLength={50}
              placeholder={t('codeScreen.namePlaceholder')}
              className="w-full text-sm border border-navy-200 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-navy-400"
            />
            <p id="demo-name-help" className="text-xs text-gray-500 mt-1">{t('codeScreen.nameHelp')}</p>
          </div>
          <div>
            <label htmlFor="student-grade" className="block text-sm font-semibold text-sage-700 mb-1">
              {t('codeScreen.grade')}
            </label>
            <select
              id="student-grade"
              required
              aria-required="true"
              aria-invalid={triedStart && missingGrade ? true : undefined}
              value={grade}
              onChange={(e) => setGrade(e.target.value)}
              className="w-full text-sm border border-navy-200 rounded-lg px-3 py-2 bg-white cursor-pointer focus:outline-none focus:ring-2 focus:ring-navy-400"
            >
              <option value="" disabled>{t('codeScreen.gradeChoose')}</option>
              {DEMO_GRADES.map((g) => (
                <option key={g} value={g}>{g === 'K' ? t('codeScreen.kindergarten') : t('codeScreen.gradeN', { n: g })}</option>
              ))}
            </select>
          </div>
          {/* Optional — the "outside the built-in curriculum" note behind
              the Continuing Mastery card (ChatScreen below): a book or unit
              the family is already covering at home, so Bede can anchor its
              questions on that instead of only ever demonstrating its own
              bundled curriculum. Threaded straight through to
              SessionConfig.current_unit (see routers/tutor.py's
              _demo_session_config), exactly like a real parent's own field. */}
          <div>
            <label htmlFor="student-unit" className="block text-sm font-semibold text-sage-700 mb-1">
              {t('codeScreen.currentUnit')} <span className="font-normal normal-case text-gray-400">{t('codeScreen.optional')}</span>
            </label>
            <input
              id="student-unit"
              type="text"
              value={currentUnit}
              onChange={(e) => setCurrentUnit(e.target.value)}
              maxLength={200}
              placeholder={t('codeScreen.currentUnitPlaceholder')}
              className="w-full text-sm border border-navy-200 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-navy-400"
            />
          </div>
          {/* Optional — the visiting family's own church tradition, so Bede
              can frame Scripture & Bible Study / Saints & Catechism content
              consistently with it rather than assuming one. The demo shows
              both modules to every visitor regardless of background (unlike
              a real family, who simply enables whichever module fits their
              own church) — see DemoCodeRequest.faith_tradition. */}
          <div>
            <label htmlFor="student-faith-tradition" className="block text-sm font-semibold text-sage-700 mb-1">
              {t('codeScreen.faithTradition')} <span className="font-normal normal-case text-gray-400">{t('codeScreen.optional')}</span>
            </label>
            <FaithTraditionSelect
              id="student-faith-tradition"
              value={faithTradition}
              onChange={setFaithTradition}
              describedBy="student-faith-tradition-help"
              className="w-full text-sm border border-navy-200 rounded-lg bg-white px-3 py-2 focus:outline-none focus:ring-2 focus:ring-navy-400"
            />
            {/* Stated at the field itself, not only on the consent screen
                before it. This is the one intake field touching religious
                belief, and the moment a visitor is deciding whether to type
                into it is the moment the purpose and the "skipping costs
                you nothing" both need to be visible. */}
            <p id="student-faith-tradition-help" className="mt-1 text-xs text-gray-400">
              {t('codeScreen.faithTraditionHelp')}
            </p>
          </div>
        </div>

        <div className="flex items-start gap-2.5 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2.5 mb-5 text-xs text-amber-800">
          <ShieldAlert size={16} className="flex-shrink-0 mt-0.5" />
          <p>
            <Trans
              i18nKey="codeScreen.privacyNotice"
              components={{
                // Named privacyLink, deliberately NOT "link" — that's a
                // real, void HTML element name (<link rel="stylesheet">),
                // and Trans's underlying string parser treats any tag name
                // matching a known HTML void element as self-closing
                // regardless of the custom component it's mapped to. That
                // silently orphaned "Privacy Notice" as plain sibling text
                // AFTER an empty, invisible <a>/<button> instead of as its
                // children — the text was visible but never actually
                // inside the clickable element, so nothing happened when
                // pressed. Confirmed via a real DOM inspection (not just
                // reasoning about it): a fresh render's innerHTML showed
                // `<button ...></button>Privacy Notice`, text and element
                // as unrelated siblings.
                privacyLink: (
                  <button
                    type="button"
                    onClick={() => setReviewConsent(true)}
                    className="underline hover:text-amber-900 bg-transparent border-0 p-0 cursor-pointer"
                  />
                ),
              }}
            />
          </p>
        </div>

        {error && <p className="text-sm text-red-600 text-center mb-3">{error}</p>}
        {slowHint && (
          <p className="text-sm text-amber-700 text-center mb-3" aria-live="polite">
            {t('codeScreen.wakingUp')}
          </p>
        )}

        <button
          onClick={handleClick}
          disabled={loading}
          className="w-full py-3 bg-sage-600 text-white rounded-lg font-medium hover:bg-sage-700 disabled:opacity-40 transition-colors flex items-center justify-center gap-2"
        >
          {loading ? <Loader2 size={18} className="animate-spin" /> : t('codeScreen.generateCode')}
        </button>

        <div className="flex flex-col items-center gap-1.5 mt-5">
          <AgnusDeiLogo className="h-8 opacity-80" />
          <TrademarkNotice className="text-center" />
        </div>
      </IlluminatedPage>
      </div>

      {/* A compact, non-interactive echo of the marketing site's "Bede
          Difference" section (see site/index.html) — just enough to orient
          a first-time visitor before they click Generate, without turning
          this one-click entry point into a scrolling landing page. */}
      <div className={`w-full max-w-sm transition-opacity ${!hasConsented ? 'opacity-40' : ''}`}>
        <p className="text-center text-xs font-semibold uppercase tracking-wide text-navy-400 mb-3">
          {t('codeScreen.whyBedeHeading')}
        </p>
        <div className="space-y-2.5">
          <div className="bg-white/80 rounded-xl border border-navy-100 shadow-sm px-4 py-3 flex items-start gap-3">
            <Sparkles size={18} className="text-gold-500 shrink-0 mt-0.5" />
            <div>
              <p className="text-sm font-semibold text-gray-800">{t('codeScreen.whyBedeCopilotTitle')}</p>
              <p className="text-xs text-gray-500 mt-0.5">{t('codeScreen.whyBedeCopilotDesc')}</p>
            </div>
          </div>
          <div className="bg-white/80 rounded-xl border border-navy-100 shadow-sm px-4 py-3 flex items-start gap-3">
            <GraduationCap size={18} className="text-navy-500 shrink-0 mt-0.5" />
            <div>
              <p className="text-sm font-semibold text-gray-800">{t('codeScreen.whyBedeSocraticTitle')}</p>
              <p className="text-xs text-gray-500 mt-0.5">{t('codeScreen.whyBedeSocraticDesc')}</p>
            </div>
          </div>
          <div className="bg-white/80 rounded-xl border border-navy-100 shadow-sm px-4 py-3 flex items-start gap-3">
            <Lock size={18} className="text-sage-600 shrink-0 mt-0.5" />
            <div>
              <p className="text-sm font-semibold text-gray-800">{t('codeScreen.whyBedeFamilyTitle')}</p>
              <p className="text-xs text-gray-500 mt-0.5">{t('codeScreen.whyBedeFamilyDesc')}</p>
            </div>
          </div>
        </div>
      </div>
    </div>
    {(!hasConsented || reviewConsent) && (
      <ConsentModal onAgree={() => { giveConsent(); setReviewConsent(false) }} />
    )}
    </>
  )
}

// ── Shared chat screen ────────────────────────────────────────────────────────

// A silent sentinel (never shown as a user bubble), matching '[START]''s
// existing pattern — see ai_service.py's Sacred Rule 9 for [START] and the
// matching rule for this one. Sent automatically when the child goes quiet
// after Bede's turn ends, so a demo session never just sits frozen waiting:
// Bede offers a fresh angle, an easier rephrasing, or a natural pivot,
// exactly as a patient human tutor would after a pause, never mentioning
// the silence itself. Capped at MAX_CONSECUTIVE_AUTO_CONTINUES in a row so
// this can't loop forever talking to itself if a visitor has actually
// walked away — it resets the moment the child sends a real message.
const IDLE_CONTINUE_SENTINEL = '[CONTINUE]'
const IDLE_CONTINUE_MS = 60_000
const MAX_CONSECUTIVE_AUTO_CONTINUES = 2

// Mirrors homeschool-tutor/src/pages/TutorSession.tsx's identical constant
// and rationale: a break/concluded overlay tells the visitor there's
// nothing to do here right now — if nobody touches the page for this long
// while it's showing, the trial session is almost certainly just sitting
// abandoned rather than genuinely paused.
const BREAK_INACTIVITY_LOGOUT_MS = 5 * 60 * 1000

interface ChatScreenProps {
  displayName: string
  grade: string
  subjects: readonly Subject[]
  // The optional "what are we already covering at home" note set at
  // CodeScreen (see UNIT_STORAGE_KEY above) — server-resolved onto
  // SessionConfig.current_unit (routers/tutor.py's _demo_session_config)
  // and surfaced here for the Continuing Mastery card's own framing line,
  // so a visitor sees Bede is actually aware of the material they typed in.
  currentUnit?: string | null
  initialParentConfig?: DemoParentConfig
  runChat: (subject: Subject, history: ChatMessage[], childMessage: string, drawingImage: string | null, signal: AbortSignal, previousSubject: Subject | null) => AsyncGenerator<StreamChunk>
  // Only used for POST /tutor/extract-narration (see handleNarrationFile
  // below) — runChat already has its own token baked in via closure.
  token: string
  // Persistence key for the sessionStorage restore/save below (see
  // "Session persistence" at the top of this file) — the same code
  // DemoFlow already threads through as this session's one stable
  // identifier, reused here rather than inventing a second one.
  code: string
  speakToken?: string | null // lets voice output use the backend's TTS instead of just the browser's
  header: React.ReactNode
  // Icon button rendered in the icon row, immediately beside the Debug
  // toggle — see that button's own comment for why. Used to live inside
  // `header` as a bare text link forced onto its own flex-wrap line (a
  // workaround for a WebKit wrap bug); this prop moves it out of that row
  // entirely instead of just restyling it in place.
  onFinishDemo: () => void
  onSessionInvalid?: () => void // route to the "session ended" screen instead of an inline error
  // A paused lesson left untouched for the idle time: sign out the normal way.
  onPausedIdle?: () => void
  // Kept up to date with the conversation so far so the end-of-demo email
  // screen can send it, without lifting message state itself out of this
  // component.
  sessionStateRef?: React.MutableRefObject<{ history: ChatMessage[]; subjectsCompleted: Subject[] }>
  // When this session started (epoch ms) — drives the session-level hard
  // stop and mandatory hourly breaks, same rules as the full app.
  sessionStartedAt: number
}

// The demo's work ledger — what this visitor has actually finished in this
// sitting. The REAL card (homeschool-tutor's WorkLedger.tsx) is a full
// Progress-page panel; this is its compact sibling, because a demo is a
// chat screen and not a dashboard. Same data, same refusals, same words.
//
// WHY THE DEMO GETS THIS WHEN IT GETS NO MASTERY HISTORY. The ledger
// records events, not an estimate, so its first entry is as true as its
// two-hundredth — nothing about a fifteen-minute session makes showing it
// dishonest, which is exactly the property that makes it the honest thing
// to show a visitor. Reads from the demo code's own TTL'd blob
// (homeschool-api's DemoCodeActivityLog), deleted on logout and gone
// within 6 hours regardless.
//
// A DISCLOSURE, NOT AN INLINE LIST, for the same reason the old Continuing Mastery card
// was one — and this card had the worse version of that problem. Its
// list grows with every distinct skill worked, which is unbounded and
// climbs for as long as the visitor keeps going; an inline version would
// eat the chat exactly the way thirteen subject rows did on a 390x844
// phone. The closed state is one constant-height row that advertises the
// count; the open state floats over the chat and scrolls, so there is no
// row cap and nothing is hidden.
//
// Every rule the real card follows holds here: no bars, no percentages,
// nothing averaged; only the notable end of each scale earns a note, and a
// note that would read zero is not rendered at all, because the floors are
// real outcomes rather than deficiencies.
function DemoWorkLedgerCard({ ledger }: { ledger: DemoWorkLedger | null }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const triggerRef = useRef<HTMLButtonElement>(null)

  // Same Escape-closes-and-restores-focus contract as the sibling card, so
  // a keyboard user is never stranded inside either panel.
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false)
        triggerRef.current?.focus()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])

  const empty = !ledger || ledger.total === 0
  useEffect(() => {
    if (empty) setOpen(false)
  }, [empty])

  if (!ledger || ledger.total === 0) return null

  const s = ledger.initiative
  const initiative = s.exemplary + s.beyond_the_task + s.brisk

  return (
    <div className="mt-2 relative">
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-controls="demo-work-ledger-panel"
        className="w-full flex items-center gap-1.5 border-l-[3px] border-sage-400 bg-sage-50/70 hover:bg-sage-100/70 rounded-r-xl px-3 py-2 text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage-400"
      >
        <CheckCircle2 size={13} className="text-sage-600 flex-shrink-0" aria-hidden="true" />
        <span className="font-display font-bold text-gray-800">{t('workLedger.heading')}</span>
        <span className="text-gray-600 truncate">{t('workLedger.totalFinished', { count: ledger.total })}</span>
        {open
          ? <ChevronUp size={14} className="text-sage-600 flex-shrink-0 ml-auto" aria-hidden="true" />
          : <ChevronDown size={14} className="text-sage-600 flex-shrink-0 ml-auto" aria-hidden="true" />}
      </button>

      {open && (
        <>
          {/* Dismiss-on-tap-outside, same plain fixed sibling the other
              card uses — no capture-phase ordering to reason about, and it
              cannot fire on the tap that opened the panel. */}
          <div className="fixed inset-0 z-10" onClick={() => setOpen(false)} aria-hidden="true" />
          <div
            id="demo-work-ledger-panel"
            className="absolute left-0 right-0 top-full mt-1 z-20 bg-white border border-sage-200 rounded-xl shadow-xl px-3 py-2.5 max-h-[50vh] overflow-y-auto animate-fade-in"
          >
            <ul className="flex flex-col gap-2">
              {ledger.skills.map((skill) => {
                const notes = [
                  skill.quality.exemplary > 0 && t('workLedger.oneToShow', { count: skill.quality.exemplary }),
                  skill.distinction.noteworthy > 0 && t('workLedger.wentFurther', { count: skill.distinction.noteworthy }),
                  skill.distinction.original > 0 && t('workLedger.theirOwnIdea', { count: skill.distinction.original }),
                  skill.speed.brisk > 0 && t('workLedger.cameEasily', { count: skill.speed.brisk }),
                ].filter(Boolean) as string[]
                return (
                  <li key={skill.skill_id} className="text-xs leading-snug">
                    <div className="flex items-baseline gap-2">
                      {/* min-w-0 for the same reason as the sibling card:
                          a flex child won't shrink below its longest word
                          otherwise, and these labels are full sentences. */}
                      <span className="font-semibold text-gray-700 flex-1 min-w-0">{skill.label}</span>
                      <span className="text-gray-500 tabular-nums flex-shrink-0">
                        {t('workLedger.times', { count: skill.completed })}
                      </span>
                    </div>
                    <div className="text-gray-500">
                      {[
                        skill.unaided > 0 && t('workLedger.onTheirOwn', { count: skill.unaided }),
                        skill.with_a_hint > 0 && t('workLedger.afterANudge', { count: skill.with_a_hint }),
                        skill.with_help > 0 && t('workLedger.together', { count: skill.with_help }),
                      ].filter(Boolean).join(' · ')}
                      {notes.length > 0 && <span className="text-sage-700"> · {notes.join(' · ')}</span>}
                    </div>
                  </li>
                )
              })}
            </ul>
            {/* Only ever reports a presence. A row of zeros under a heading
                about initiative would be a verdict on the child, which a
                caveat underneath does not undo — see WorkLedger.tsx. */}
            {initiative > 0 && (
              <p className="mt-2 text-xs text-sage-800 leading-snug">
                {t('workLedger.initiative', {
                  notes: [
                    s.exemplary > 0 && t('workLedger.oneToShow', { count: s.exemplary }),
                    s.beyond_the_task > 0 && t('workLedger.tookItFurther', { count: s.beyond_the_task }),
                    s.brisk > 0 && t('workLedger.cameEasily', { count: s.brisk }),
                  ].filter(Boolean).join(' · '),
                })}
              </p>
            )}
            <p className="mt-2 text-xs text-gray-500 leading-snug">{t('workLedger.caveat')}</p>
          </div>
        </>
      )}
    </div>
  )
}


export type SubjectExchanges = Partial<Record<Subject, {
  childText?: string
  bedeText: string
  updatedAt: number
  /** The child has said something in this subject at least once. */
  childSpoke?: boolean
}>>

/** The last exchange in a subject, after one more turn. Bede's own opener
 * ([START]) and the idle nudge are not the child speaking, and a later one
 * never erases that the child already spoke there. */
export function recordExchange(prev: SubjectExchanges, subject: Subject, childMessage: string,
  bedeText: string, now: number): SubjectExchanges {
  const silent = childMessage === '[START]' || childMessage === IDLE_CONTINUE_SENTINEL
  return {
    ...prev,
    [subject]: {
      childText: silent ? undefined : childMessage,
      bedeText,
      updatedAt: now,
      childSpoke: Boolean(prev[subject]?.childSpoke) || !silent,
    },
  }
}

/** The subjects to mark "in progress" in the subject picker: one of the
 * five with a tracked mastery outcome (MASTERY_SUBJECTS, owner direction
 * 2026-11-29: Morning Time does not constitute mastery, and the faith
 * subjects are never scored) in which the child has actually said
 * something. Opening a subject and hearing Bede's greeting is not work in
 * progress. This replaced the Continuing Mastery card, which floated over
 * the conversation (owner choice 2026-11-29: mark it in the picker). */
/**
 * Where Bede's subject_complete moves the lesson. A subject Bede named (the
 * visitor asked for it) wins when it is one of the session's subjects and not
 * the current one; otherwise the next subject in order, as before.
 */
export function subjectAfter(subjects: readonly Subject[], current: Subject, target?: Subject): Subject | undefined {
  if (target && target !== current && subjects.includes(target)) return target
  const idx = subjects.indexOf(current)
  return idx >= 0 ? subjects[idx + 1] : undefined
}

export function inProgressSubjects(subjects: readonly Subject[], exchanges: SubjectExchanges): Subject[] {
  return subjects.filter((s) => (MASTERY_SUBJECTS as readonly string[]).includes(s) && Boolean(exchanges[s]?.childSpoke))
}

/** A subject's name in the picker, with "in progress" when there is
 * mastery work to pick up again. */
export function subjectOptionLabel(t: TFunction, s: Subject, inProgress: boolean): string {
  const name = t(`subjects.${s}`, SUBJECT_LABELS[s])
  return inProgress ? `${name} · ${t('continuingMastery.inProgressTag')}` : name
}

// Continuous "Voice on" mode's circuit breaker — falls back to hold-to-talk
// after this many consecutive mic failures rather than looping silently.
const MAX_CONSECUTIVE_VOICE_FAILURES = 3
// Defense-in-depth against a rapid restart loop (the exact failure class the
// earlier "voice mode" bred by restarting on a bare timer) — even though the
// auto-start effect is driven by state transitions, not a timer, this floor
// guarantees consecutive auto-starts are never closer together than this.
const MIN_MS_BETWEEN_AUTO_STARTS = 800
// How many turns in a row may end with nobody speaking before continuous mode
// stands down to hold-to-talk.
//
// Necessary because the endpoint is what makes silence CHEAP to detect: the
// mic now gives up after 12s instead of 120s, so without a stop condition an
// empty room would re-arm the mic, open a streaming session and tear it down
// again five times a minute, indefinitely. Three is enough to be sure the
// visitor has actually gone rather than paused between thoughts, and standing
// down is the honest response — hold-to-talk still works the instant they
// come back and press it.
const MAX_CONSECUTIVE_SILENT_TURNS = 3

// Exported for ChatScreen.unmount.test.tsx only.
export function ChatScreen({ displayName, grade, subjects, currentUnit, initialParentConfig, runChat, token, code, speakToken, header, onFinishDemo, onSessionInvalid, onPausedIdle, sessionStateRef, sessionStartedAt }: ChatScreenProps) {
  const { t, i18n } = useTranslation()
  const [showPracticeCoach, setShowPracticeCoach] = useState(false)
  const [showNumberTime, setShowNumberTime] = useState(false)
  const [showSoundTime, setShowSoundTime] = useState(false)
  const [showMapPractice, setShowMapPractice] = useState(false)
  // Reasoning Practice (Logic, grades 3-12), opened by Bede's card.
  const [showLogic, setShowLogic] = useState(false)
  // Music Practice (grades 3-8 in the demo), opened by Bede's card in Art & Music.
  const [showMusic, setShowMusic] = useState(false)
  // Instrument Practice (kindergarten to grade 8 in the demo), opened by Bede's card in Art & Music.
  const [showInstrument, setShowInstrument] = useState(false)
  const [showEar, setShowEar] = useState(false)
  // Latin or Greek practice, opened by Bede's card in that lesson.
  const [classicalLanguage, setClassicalLanguage] = useState<ClassicalLanguage | null>(null)
  // Any K-2 round open: chat, auto-continue and chat speech wait until it closes.
  // A running quiz counts too: Bede waits while the visitor takes it.
  const [runningQuiz, setRunningQuiz] = useState<{ title: string; questions: QuizQuestion[] } | null>(null)
  // Essay Studio (owner direction 2026-11-29): the visitor's own draft, open
  // on its own sheet. Session only: it lives in the server's memory for this
  // demo session and is never kept.
  const [essayDraftId, setEssayDraftId] = useState<string | null>(null)
  const [essayRefresh, setEssayRefresh] = useState(0)
  // Orator's Studio (owner direction 2026-12-03): the household app's
  // rehearsal screen on its own sheet. The demo's routes compare an attempt
  // in memory and record nothing.
  const [showOratorsStudio, setShowOratorsStudio] = useState(false)
  const practiceOpen = showNumberTime || showSoundTime || showMapPractice || showLogic || showMusic || showInstrument || showEar || classicalLanguage !== null || runningQuiz !== null || essayDraftId !== null
    || showOratorsStudio
  const [approvedPractice, setApprovedPractice] = useState<DemoPracticeDeliveryItem[]>([])
  const [practiceRun, setPracticeRun] = useState(0)
  // A drafted quiz the adult started (runningQuiz, declared above): taken on
  // its own full-screen sheet, answers shown only after each question is
  // answered (QuizRunner).
  // Read once, on mount, before any state below initializes from it — a
  // reload mid-conversation (see "Session persistence" above) should pick
  // right back up where it left off, not silently drop back to a blank
  // subject opener as if nothing had happened yet.
  const restored = useMemo(() => loadChatState(code), []) // eslint-disable-line react-hooks/exhaustive-deps
  const { theme, setThemeId, bubble, setBubbleId } = useChatTheme()

  // Parent controls (gear menu, header upper right) — the demo's stand-in
  // for the full app's password-protected Parent Setup, so the experience
  // matches: a session hard stop with mandatory hourly breaks, and the
  // appearance lock.
  const [parentControls, setParentControls] = useState<DemoParentControls>(() => readDemoParentControls())
  // The full Parent Setup panel (DemoParentSetup.tsx). `parentSetup` keeps
  // what was saved so reopening the panel shows the plan in force rather
  // than resetting to defaults. Seed the course selection from the freshly
  // fetched server config after a reload; do not save an empty course over it.
  // The subject list the picker offers. Seeded from the prop and replaced
  // when a plan is saved, so the chat cannot keep offering subjects the
  // server has just been told this session does not include.
  const [activeSubjects, setActiveSubjects] = useState<readonly Subject[]>(subjects)
  const [showParentSetup, setShowParentSetup] = useState(false)
  const [parentSetup, setParentSetup] = useState<DemoParentConfig | undefined>(initialParentConfig)
  // Re-render every 15s so break/conclude transitions are noticed promptly
  // even when nothing else is happening (same trick as the full app).
  const [, setPhaseTick] = useState(0)
  useEffect(() => {
    const id = setInterval(() => setPhaseTick((n) => n + 1), 15000)
    return () => clearInterval(id)
  }, [])
  const sessionPhase = getPhase(
    new Date(sessionStartedAt), SESSION_STUDY_MINUTES, SESSION_BREAK_MINUTES,
    effectiveSessionCap(parentControls.sessionCapMinutes),
  )
  const isSessionBreak = sessionPhase.phase === 'break'
  const isConcluded = sessionPhase.phase === 'concluded'
  const isYounger = useMemo(() => demoIsYounger(grade), [grade])
  const gradeStage = useMemo(() => demoGradeStage(grade), [grade])

  // The optional 20/40-minute rhythm, mirroring TutorSession.tsx in the app.
  // SUGGESTED, never imposed: a banner beside the lesson rather than the
  // full-screen overlay a mandatory break gets, so a child who is genuinely
  // settled waves it off in one tap. Nothing here can shorten, skip, delay or
  // extend past the mandatory hourly break — getSuggestedBreak returns null
  // during one, and outside a study phase entirely.
  const [dismissedBreakKey, setDismissedBreakKey] = useState<string | null>(null)
  const [acceptedBreakKey, setAcceptedBreakKey] = useState<string | null>(null)
  const suggestedBreak = getSuggestedBreak(
    sessionPhase, isYounger, parentControls.frequentBreakOffers,
  )
  // Both flags key off the SUGGESTION rather than being bare booleans, which
  // makes them self-clearing: a voluntary break cannot outlive its own mark,
  // survive a mandatory break, or leak into the next hour, so no cleanup
  // effect is needed.
  const voluntaryBreakActive =
    !!suggestedBreak && acceptedBreakKey === suggestedBreak.key && !isSessionBreak && !isConcluded
  const showBreakSuggestion =
    !!suggestedBreak &&
    !isSessionBreak &&
    !isConcluded &&
    !voluntaryBreakActive &&
    suggestedBreak.key !== dismissedBreakKey &&
    suggestedBreak.key !== acceptedBreakKey

  // A voluntary break is a real break in every safety sense: the chat pauses
  // and the break-inactivity logout below applies, exactly as for a mandatory
  // one. It just ends when the child says so rather than on a clock.
  const sessionPaused = isSessionBreak || isConcluded || voluntaryBreakActive
  // A break closes Essay Studio, as in the product; the draft saves itself on close.
  useEffect(() => { if (sessionPaused && essayDraftId) { setEssayDraftId(null); setEssayRefresh((n) => n + 1) } }, [sessionPaused, essayDraftId])
  useEffect(() => { if (sessionPaused && showOratorsStudio) setShowOratorsStudio(false) }, [sessionPaused, showOratorsStudio])
  // Offset by the mark so the 20- and 40-minute breaks in one hour don't
  // suggest the identical activity twice. Unlike the app's BreakActivity,
  // the demo's carries no index field, so the rotation position is derived
  // here once instead of being recomputed at each call site.
  const breakActivityCycle =
    voluntaryBreakActive && suggestedBreak
      ? sessionPhase.cycleIndex + suggestedBreak.mark
      : sessionPhase.cycleIndex
  const breakActivityIndex = breakActivityCycle % BREAK_ACTIVITIES.length
  const breakActivity =
    isSessionBreak || voluntaryBreakActive ? pickBreakActivity(breakActivityCycle) : null

  // Break/concluded-inactivity auto-logout — see BREAK_INACTIVITY_LOGOUT_MS
  // above. Only active while sessionPaused (unlike ChatScreen's other
  // effects, this one doesn't need a ref-bridging trick: there's no
  // conditional early return before it, so it's safe to gate the whole
  // effect on sessionPaused directly).
  const lastBreakActivityRef = useRef(Date.now())
  useEffect(() => {
    if (!sessionPaused) return
    lastBreakActivityRef.current = Date.now()
    const resetBreakActivity = () => { lastBreakActivityRef.current = Date.now() }
    const events = ['pointerdown', 'keydown', 'touchstart']
    events.forEach((e) => window.addEventListener(e, resetBreakActivity, { passive: true }))
    const id = setInterval(() => {
      if (Date.now() - lastBreakActivityRef.current > BREAK_INACTIVITY_LOGOUT_MS) {
        onSessionInvalid?.()
      }
    }, 15000)
    return () => {
      events.forEach((e) => window.removeEventListener(e, resetBreakActivity))
      clearInterval(id)
    }
  }, [sessionPaused, onSessionInvalid])

  const [subject, setSubject] = useState<Subject>(() =>
    restored && subjects.includes(restored.subject) ? restored.subject : (subjects[0] ?? 'living_books')
  )
  const [subjectsCompleted, setSubjectsCompleted] = useState<Subject[]>(() => restored?.subjectsCompleted ?? [])
  // The subject the visitor was on before this one, sent as previous_subject
  // so Bede marks the change instead of greeting them again on every subject
  // (the backend's _subject_transition_note). Updated during render rather
  // than in an effect so it is already correct when the new subject's opener
  // fires; the comparison makes a repeated render a no-op.
  const lastSeenSubjectRef = useRef<Subject>(subject)
  const previousSubjectRef = useRef<Subject | null>(null)
  if (lastSeenSubjectRef.current !== subject) {
    previousSubjectRef.current = lastSeenSubjectRef.current
    lastSeenSubjectRef.current = subject
  }
  const [messages, setMessages] = useState<DisplayMessage[]>(() => restored?.messages ?? [])
  // Continuing Mastery card's data source (see the JSX below, right after
  // the subject picker): the real last exchange in each subject the visitor
  // has already touched THIS sitting, not a synthesized summary — there's
  // no per-subject LLM bookmark call available client-side the way the real
  // app's LessonBookmark has server-side (services/ai_service.py's
  // generate_session_summary), so "the actual last thing Bede asked" is the
  // honest, real-content substitute. In-memory only (not persisted to
  // sessionStorage, unlike `messages` above) — a reload losing this is an
  // acceptable gap, matching openerFired's own not-fully-restored posture
  // just above; messages here also aren't tagged with which subject they
  // belong to, so there'd be nothing reliable to rebuild it from anyway.
  // The demo's own work ledger, refreshed after each completed turn — the
  // silent recording tools emit no SSE chunk (deliberately: a child must
  // not see them fire), so there is nothing to react to in the stream and
  // a re-read afterwards is the only way to know one landed.
  const [workLedger, setWorkLedger] = useState<DemoWorkLedger | null>(null)
  const [subjectLastExchange, setSubjectLastExchange] = useState<SubjectExchanges>({})
  const inProgress = inProgressSubjects(activeSubjects, subjectLastExchange)
  const [input, setInput] = useState('')
  const [isStreaming, setIsStreaming] = useState(false)
  const [showCanvas, setShowCanvas] = useState(false)
  const [pendingDrawing, setPendingDrawing] = useState<string | null>(null)
  // A finished voice recording sits here for review — Send or Cancel —
  // instead of going straight to Bede the instant the mic is released.
  const [pendingVoiceTranscript, setPendingVoiceTranscript] = useState<string | null>(null)
  // Off by default — see DebugOverlay.tsx. Session-only, not persisted.
  const [showDebug, setShowDebug] = useState(false)
  const [ttsEnabled, setTtsEnabled] = useState(true)
  // Whether Bede's voice can speak in this session (GET /tutor/voice), as the
  // app's lesson screen asks. The voice speed row in More shows only when it
  // can and Bede is not muted, so it never offers a speed for silence.
  const [voiceCanSpeak, setVoiceCanSpeak] = useState(false)
  useEffect(() => {
    if (!token) { setVoiceCanSpeak(false); return }
    let live = true
    fetchVoiceAvailable(token).then((ok) => { if (live) setVoiceCanSpeak(ok) })
    return () => { live = false }
  }, [token])
  const [uploadingNarration, setUploadingNarration] = useState(false)
  const narrationFileInputRef = useRef<HTMLInputElement>(null)
  const bottomRef = useRef<HTMLDivElement>(null)
  const abortRef = useRef<AbortController | null>(null)
  // A turn still in flight ends with the chat. Without this, a turn (and its
  // retry loop in api.ts) kept running after the visitor logged out or left
  // this screen. Deferred one tick and dropped on a remount, because React's
  // development StrictMode unmounts and remounts once straight away, and
  // aborting there would cancel the opening message for good. Mirrors
  // homeschool-tutor's SocraticChat.
  const unmountAbortRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  useEffect(() => {
    if (unmountAbortRef.current) clearTimeout(unmountAbortRef.current)
    return () => { unmountAbortRef.current = setTimeout(() => abortRef.current?.abort(), 0) }
  }, [])
  const advanceSubjectRef = useRef(false)  // set when Bede signals mastery/frustration mid-stream
  const advanceTargetRef = useRef<Subject | undefined>(undefined)  // the subject Bede named, if any
  // Only the restored subject is pre-marked as fired, not every subject
  // that may have been visited before an earlier reload — messages here
  // aren't tagged with which subject they belong to, so there's no
  // reliable way to reconstruct the full fired-set from history alone.
  // Worst case, switching to an earlier subject after a restore re-fires
  // its opener once more — a minor re-greeting, not a lost conversation.
  const openerFired = useRef<Set<Subject>>(new Set(restored ? [restored.subject] : []))
  const inputRef = useRef(input)  // mirrors `input` for the idle-continue timer's closure below
  const consecutiveAutoContinues = useRef(0)
  // The visitor asked Bede to pause (the Pause button, or the server's
  // `pause` chunk after "wait", "give me a minute"…; see lessonPause.ts).
  // While paused nothing is Bede-initiated: no idle [CONTINUE], no Voice-on
  // auto-start, no mic prewarm. The pause ends on the visitor's own action:
  // the same button (now labelled Resume), sending a message, or a press on
  // the mic. Mirrors the app's SocraticChat.
  const [chatPaused, setChatPausedState] = useState(false)
  const chatPausedRef = useRef(false)
  // Set by a pause and NOT cleared by Resume: after Resume, Bede still does
  // nothing on its own (no prewarmed or Voice-on mic, no [CONTINUE]) until
  // the visitor sends something or presses the mic (owner ruling
  // 2026-12-02: Resume never makes Bede speak or listen by itself).
  const [waitingForChild, setWaitingForChildState] = useState(false)
  const waitingForChildRef = useRef(false)
  const setChatPaused = useCallback((paused: boolean) => {
    chatPausedRef.current = paused
    setChatPausedState(paused)
    if (paused) { waitingForChildRef.current = true; setWaitingForChildState(true) }
  }, [])
  // The paused notice takes room above the chat box; keep Bede's last
  // words in view.
  useEffect(() => {
    if (chatPaused) bottomRef.current?.scrollIntoView({ block: 'end' })
  }, [chatPaused])
  const childIsBack = useCallback(() => {
    setChatPaused(false)
    waitingForChildRef.current = false
    setWaitingForChildState(false)
  }, [setChatPaused])

  const { speak, openSpeechStream, stop: stopSpeech, isSpeaking } = useTextToSpeech(speakToken ?? null)
  // The writing pad Bede invites the visitor to opens once Bede has finished
  // saying what to draw, never under his voice (useCanvasAfterSpeech.ts).
  const invitedCanvas = useCanvasAfterSpeech(isSpeaking, () => setShowCanvas(true))
  // Number Time speaks in Bede's own voice, the same voice as the chat (owner
  // direction 2026-11-18), with no other voice as a default. Each line
  // replaces the one before it, so a tapped answer's reply is heard at once.
  const speakNumberTime = useCallback((text: string) => { stopSpeech(); speak(text) }, [stopSpeech, speak])
  const stopNumberTimeSpeech = stopSpeech
  // Bede's voice as the tone engine sees it (shared by Ear Training and
  // Instrument Practice): a tone stops it and never plays over it.
  const isSpeakingRef = useRef(false)
  isSpeakingRef.current = isSpeaking
  const toneVoice = useMemo(() => ({ stop: stopSpeech, isSpeaking: () => isSpeakingRef.current }), [stopSpeech])
  // A break ends any tone and closes both tone rounds.
  useEffect(() => { if (isSessionBreak) { stopAllTones(); setShowEar(false); setShowInstrument(false) } }, [isSessionBreak])

  // ── Voice input: tap to speak ─────────────────────────────────────────────
  // One tap starts listening for a single utterance; a finished transcript
  // sends itself and the mic returns to idle — no hands-free restart loop.
  // Mirrors homeschool-tutor's SocraticChat mic (see its comment for why:
  // a continuous restart loop made every one of the heuristics below re-run
  // on every turn, and any hiccup on any restart surfaced as a recurring,
  // hard-to-pin-down audio bug).

  // Voice input records raw PCM locally and streams it to the server for
  // chunked Whisper transcription over SSE (see useHybridVoiceInput.ts) —
  // no browser-native SpeechRecognition involved, so there's no dependency
  // on a given browser/OS shipping a working (or any) speech engine.
  //
  // language must follow the session's own locale (i18n.language), not the
  // 'en-US' default — a Spanish session transcribed as English produces
  // garbled transcripts regardless of how well the rest of the UI is
  // translated. Propagates through to the server's Whisper language hint.
  // Continuous "Voice on" — opt-in, OFF by default for every visitor, and
  // per-device rather than per-session (see useVoiceModePreference.ts). The
  // restart is driven by an explicit state transition (Bede's turn actually
  // finishing), never a bare timer — the specific difference from the
  // earlier "voice mode" that bred recurring audio bugs.
  const { setMode: setVoiceMode, isContinuous } = useVoiceModePreference()
  const consecutiveVoiceFailuresRef = useRef(0)
  const consecutiveSilentTurnsRef = useRef(0)
  const lastAutoStartRef = useRef(0)
  // send() is defined further down (after useHybridVoiceInput, which needs
  // onFinal above it) — this ref lets continuous mode's onFinal call the
  // CURRENT send() without a forward-reference error. Same pattern
  // useHybridVoiceInput.ts itself uses for releaseRef.
  const sendRef = useRef<(overrideMsg?: string) => void>(() => {})

  const { isListening, isMicLive, isTranscribing, interim, isSupported: sttSupported, start, startHold, release, stop: stopListening, micError, clearMicError, prewarm, cancelPrewarm } =
    useHybridVoiceInput({
      token,
      language: i18n.language === 'es' ? 'es-MX' : 'en-US',
      // Continuous mode has no explicit release — this is what ends its
      // turns. Deliberately tied to isContinuous rather than always on: in
      // hold-to-talk the visitor's own finger is the endpoint, and silence
      // detection there would cut them off mid-hold. See endpointing.ts.
      endpointOnSilence: isContinuous,
      // Silence is not a failure — see the hook's own comment on why it must
      // not route through micError. It is only worth acting on when it
      // REPEATS, which means they have gone rather than paused.
      onSilentTimeout: () => {
        consecutiveSilentTurnsRef.current += 1
        logDebug(`continuous voice: silent turn ${consecutiveSilentTurnsRef.current}/${MAX_CONSECUTIVE_SILENT_TURNS}`)
        if (consecutiveSilentTurnsRef.current < MAX_CONSECUTIVE_SILENT_TURNS) return
        consecutiveSilentTurnsRef.current = 0
        setVoiceMode('hold')
        setMessages((prev) => [...prev, {
          id: `err-${Date.now()}`, role: 'system', content: `⚠️ ${t('chatScreen.voiceModeStoodDown')}`,
        }])
      },
      // A walkie-talkie release used to send the moment a transcript was
      // final — now it's held for review instead (see pendingVoiceTranscript
      // above): the child can see exactly what was heard and Send or Cancel
      // rather than it going to Bede sight-unseen. Continuous "Voice on"
      // mode is the one exception — the whole point is hands-free, so it
      // sends straight through (via sendRef) instead of waiting for a review
      // tap that would defeat the purpose.
      onFinal: (transcript) => {
        if (isContinuous) {
          logDebug(`continuous voice onFinal — auto-sending chars=${transcript.length}`)
          consecutiveVoiceFailuresRef.current = 0
          // They are demonstrably here — a run of silent turns before this
          // was pauses, not absence.
          consecutiveSilentTurnsRef.current = 0
          sendRef.current(transcript)
        } else {
          setPendingVoiceTranscript(transcript)
        }
      },
    })

  // Surface the one mic failure that used to be completely silent: a denied
  // or unavailable microphone left the press-and-hold button just... doing
  // nothing, with no error anywhere. Reuses the same system-message error
  // pattern as the stream/file-read errors below.
  useEffect(() => {
    if (!micError) return
    const micErrorKey =
      micError === 'permission-denied' ? 'chatScreen.micPermissionDenied'
      : micError === 'no-speech-heard' ? 'chatScreen.micNoSpeechHeard'
      : micError === 'network' ? 'chatScreen.micNetworkUnavailable'
      : micError === 'mic-not-ready' ? 'chatScreen.micNotReady'
      : 'chatScreen.micUnavailable'
    const content = `⚠️ ${t(micErrorKey)}`
    setMessages((prev) => {
      // Whatever is wrong with the mic is usually still wrong on the next
      // press, so an unguarded append stacks the same warning again and
      // again — a real trace had a dropped connection produce one identical
      // bubble per attempt, burying the conversation under its own error
      // message. Only suppress an immediate repeat: once Bede or the child
      // has said anything since, the same warning is new information again
      // rather than a duplicate.
      if (prev[prev.length - 1]?.content === content) return prev
      return [...prev, { id: `err-${Date.now()}`, role: 'system', content }]
    })
    clearMicError()
    // In continuous mode this also feeds the circuit breaker: a denied
    // permission falls back to hold-to-talk immediately (no amount of
    // retrying will fix a blocked permission), and
    // MAX_CONSECUTIVE_VOICE_FAILURES other failures in a row does the same,
    // rather than auto-restarting into the same failure indefinitely.
    if (!isContinuous) return
    consecutiveVoiceFailuresRef.current += 1
    if (micError === 'permission-denied' || consecutiveVoiceFailuresRef.current >= MAX_CONSECUTIVE_VOICE_FAILURES) {
      consecutiveVoiceFailuresRef.current = 0
      setVoiceMode('hold')
      setMessages((prev) => [...prev, {
        id: `err-${Date.now()}`, role: 'system', content: `⚠️ ${t('chatScreen.voiceModeFallbackMessage')}`,
      }])
    }
  }, [micError, clearMicError, t, isContinuous, setVoiceMode])

  // Word-level diff of the live interim transcript, called unconditionally
  // (rules of hooks) even though it's only rendered while isListening &&
  // interim below — lets the transcript bubble fade in just the newly-heard
  // tail on each tick instead of replacing the whole line, matching how
  // Claude/Gemini's voice UIs settle words in progressively.
  const transcriptWords = useTranscriptWords(interim)

  // ── Press-and-hold (walkie-talkie) mic — the ONE control for voice input ──
  // A single button: press and hold to talk, release to send. No mode
  // toggle, no tap-to-speak alternative — one button, one gesture, one
  // mental model (same pattern as WhatsApp voice messages and Claude's
  // mobile push-to-talk). A single native recognition session stays open for
  // the whole hold (see useHybridVoiceInput.startHold/release), so natural
  // pauses don't end the turn. Crucially, the mic is NEVER restarted by a
  // timer or effect: only an explicit press starts it and only an explicit
  // release (or the inverse guard below, when Bede starts a turn) stops it.
  // That's the whole point — the earlier "voice mode" auto-restarted the mic
  // on a timer after every turn, which re-ran the timing-fragile listen
  // heuristics endlessly and bred recurring audio bugs.
  const holdingRef = useRef(false)

  const holdStart = (e: React.PointerEvent) => {
    if (isStreaming || sessionPaused || isTranscribing) {
      logDebug(`holdStart type=${e.type} BLOCKED isStreaming=${isStreaming} sessionPaused=${sessionPaused} isTranscribing=${isTranscribing}`)
      return
    }
    if ((chatPaused || waitingForChild) && isContinuous) {
      // Paused (or just resumed) in Voice-on mode, a press on the mic is the
      // visitor coming back: listening starts on its own (the auto-start
      // effect below), the same as a tap on the app's mic.
      e.preventDefault()
      childIsBack()
      return
    }
    // A press is the visitor coming back.
    childIsBack()
    logDebug(`holdStart type=${e.type} isSpeaking=${isSpeaking}`)
    e.preventDefault()
    // Interrupt Bede the instant the child presses the mic — deliberately
    // BEFORE anything else below. Pressing to talk while Bede is still
    // speaking is the whole point of a press-and-hold control (a real
    // walkie-talkie cuts the other party off the moment you key up); Bede
    // isn't owed the last word. Synchronous, not awaited, so isSpeaking
    // flips false in the same render pass startHold()'s isListening=true
    // lands in — see the (now-removed) guard effect this replaces, which
    // used to stopListening() a press-triggered session a tick later
    // because isSpeaking briefly overlapped isListening.
    stopSpeech()
    // Pressing again while a previous recording is still awaiting review
    // discards it and starts fresh — the natural "never mind, let me
    // re-record" gesture, no separate Cancel tap required first.
    setPendingVoiceTranscript(null)
    // Dismiss any open on-screen keyboard before starting to listen. If the
    // child tapped into the text box earlier and then switches to voice
    // without tapping away first, the keyboard on iOS Safari stays open for
    // the whole hold: it eats a large slice of the viewport, so Bede's next
    // reply renders partly underneath the input bar (reads as "cut off"),
    // and its own close/reopen animation can shift the mic button's layout
    // mid-gesture. Voice input never needs the keyboard, so clear focus from
    // whatever's currently focused (if anything) up front.
    dismissKeyboard()
    holdingRef.current = true
    startHold()
  }

  const holdEnd = (e: React.PointerEvent) => {
    if (!holdingRef.current) return
    logDebug(`holdEnd type=${e.type}`)
    holdingRef.current = false
    release()
  }

  // Pointer wiring with capture — see holdGesture.ts. Without it, a finger
  // drifting off this small button fired pointerleave -> holdEnd and ended
  // the recording mid-sentence. State and callbacks live in refs so one
  // gesture survives the re-renders startHold() itself triggers.
  const holdGestureStateRef = useRef({ active: false, captured: false })
  const holdStartRef = useRef(holdStart)
  const holdEndRef = useRef(holdEnd)
  holdStartRef.current = holdStart
  holdEndRef.current = holdEnd
  const holdHandlersRef = useRef<ReturnType<typeof createHoldHandlers> | null>(null)
  if (holdHandlersRef.current === null) {
    holdHandlersRef.current = createHoldHandlers(
      {
        onStart: (e) => holdStartRef.current(e),
        onEnd: (e) => holdEndRef.current(e),
      },
      holdGestureStateRef.current,
    )
  }
  const holdHandlers = holdHandlersRef.current

  const micStatus = micStatusFor(isListening, isMicLive)
  const awaitingChildTurn =
    !isStreaming && !isSpeaking && !sessionPaused && !isListening && !isTranscribing && !practiceOpen

  // Open the microphone BEFORE the child presses, not at the press — see
  // useVoiceRecorder.ts's own prewarm() comment for why a cold getUserMedia()
  // call issued synchronously at press-time (holdStart -> startHold ->
  // recorder.startRecording()) already fires as early as a press-time call
  // can, and so cannot by itself close the gap between "the child starts
  // talking" and "the mic is actually capturing." A real debug trace showed
  // transcripts missing their first few words for exactly this reason.
  //
  // awaitingChildTurn is the existing "it is genuinely their turn to speak"
  // signal, so prewarming as soon as it becomes true buys back however long
  // getUserMedia() itself takes (anywhere from ~0ms to several hundred ms)
  // before the child ever touches the button. prewarm()/cancelPrewarm() are
  // read via refs rather than the effect's own dependency array: both are
  // recreated on every render of useHybridVoiceInput (their own getStream
  // dependency isn't referentially stable), so depending on them directly
  // would re-run this effect — and reopen the mic — on every render while
  // still mid-turn.
  const prewarmRef = useRef(prewarm)
  const cancelPrewarmRef = useRef(cancelPrewarm)
  useEffect(() => {
    prewarmRef.current = prewarm
    cancelPrewarmRef.current = cancelPrewarm
  })
  useEffect(() => {
    if (!sttSupported || !awaitingChildTurn) return
    // No open microphone through a pause, however long, nor after Resume
    // until the visitor acts.
    if (chatPaused || waitingForChild) return
    prewarmRef.current()
    // Cleanup fires the instant awaitingChildTurn goes false again — either
    // the child pressed (recorder.startRecording() has already, synchronously,
    // claimed the prewarmed stream by the time this runs, so cancelPrewarm()
    // here is a safe no-op) or Bede started speaking/streaming again without
    // the child ever pressing (a real prewarmed stream that genuinely needs
    // releasing).
    return () => cancelPrewarmRef.current()
  }, [sttSupported, awaitingChildTurn, chatPaused, waitingForChild])

  // Continuous "Voice on": once it is genuinely the visitor's turn (the same
  // awaitingChildTurn signal the hold-to-talk mic's own idle styling uses),
  // start listening on its own — no press required. Driven entirely by
  // awaitingChildTurn's own state transitions (which already require
  // isStreaming/isSpeaking/isListening/isTranscribing/sessionPaused to all be
  // settled), never a bare timer — the specific difference from the earlier
  // "voice mode" that auto-restarted on an interval and bred recurring audio
  // bugs. MIN_MS_BETWEEN_AUTO_STARTS is defense-in-depth against a
  // rapid-restart loop even so, and the two circuit breakers above stand the
  // mode down rather than looping into the same failure forever.
  //
  // The turn ends on trailing silence (endpointOnSilence, passed above), so
  // unlike the app before utils/endpointing.ts landed, nothing here holds the
  // mic open to the 300s ceiling waiting for a release that never comes.
  const startRef = useRef(start)
  useEffect(() => { startRef.current = start })
  useEffect(() => {
    if (!isContinuous || !sttSupported) return
    if (!awaitingChildTurn) return
    if (showCanvas || invitedCanvas.waiting || practiceOpen || uploadingNarration || pendingVoiceTranscript) return
    // Paused, or resumed but the visitor has not acted yet: the mic stays
    // off until they press it.
    if (chatPaused || waitingForChild) return
    const now = Date.now()
    if (now - lastAutoStartRef.current < MIN_MS_BETWEEN_AUTO_STARTS) return
    lastAutoStartRef.current = now
    logDebug('continuous voice mode — auto-starting listening for the visitor\'s turn')
    startRef.current()
  }, [isContinuous, sttSupported, awaitingChildTurn, showCanvas, invitedCanvas.waiting, practiceOpen, uploadingNarration, pendingVoiceTranscript, chatPaused, waitingForChild])

  // The live interim transcript, the "transcribing…" indicator, and the
  // voice-review confirm/cancel card (below) are all rendered inside the
  // scroll container but aren't part of `messages` — a real reported gap:
  // pressing and holding the mic could leave the transcript rendering below
  // the fold with nothing to bring it into view, since this effect
  // previously only reacted to new messages.
  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: 'smooth' }) }, [messages, isListening, interim, isTranscribing, pendingVoiceTranscript])
  useEffect(() => { inputRef.current = input }, [input])

  // Debounced (not on every streamed token — see the module docstring
  // above) — persists the live conversation so a reload from a
  // backgrounded-tab app-switch can pick back up mid-lesson instead of
  // starting over.
  const persistTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  useEffect(() => {
    if (persistTimerRef.current) clearTimeout(persistTimerRef.current)
    persistTimerRef.current = setTimeout(() => {
      saveChatState(code, { subject, subjectsCompleted, messages })
    }, 400)
    return () => { if (persistTimerRef.current) clearTimeout(persistTimerRef.current) }
  }, [code, subject, subjectsCompleted, messages])

  // Keep the caller's ref current so it can read a snapshot at "finish demo"
  // time, without lifting message state itself out of this component.
  useEffect(() => {
    if (!sessionStateRef) return
    sessionStateRef.current = {
      history: messages.map(toApiMessage).filter((m): m is ChatMessage => m !== null),
      subjectsCompleted,
    }
  }, [messages, subjectsCompleted, sessionStateRef])

  const historyForApi = useCallback((): ChatMessage[] => historyFor(messages, subject), [messages, subject])

  const runStream = useCallback(async (childMessage: string, drawingImage: string | null) => {
    // Cuts off any speech still playing from a PREVIOUS turn before this one
    // starts. abortRef.abort() below only cancels an in-flight fetch — it
    // does nothing for a previous turn whose stream already finished and is
    // now just playing back audio (e.g. the subject-opener effect firing
    // while the prior subject's response is still being spoken). Without
    // this, two turns' audio can play concurrently — "two Bedes talking at
    // once".
    stopSpeech()
    stopListening()
    invitedCanvas.cancel()
    setIsStreaming(true)
    abortRef.current?.abort()
    abortRef.current = new AbortController()
    const assistantId = `assistant-${Date.now()}`
    setMessages((prev) => [...prev, { id: assistantId, role: 'assistant', content: '', subject }])
    let fullText = ''
    // Bede speaks the turn WHILE it streams (useTextToSpeech's
    // openSpeechStream, owner direction 2026-11-30), exactly as the app does:
    // the text, then each card's words, in order, a clause or a sentence at
    // a time, so the first sound comes after the reply's first clause rather
    // than its last word. Opened after this turn's own stopSpeech() above,
    // so a barge-in, muting or the next turn ends it. With a practice round
    // open, the turn is not read aloud, as before.
    let voice: SpeechStream | null = ttsEnabled && !practiceOpen ? openSpeechStream() : null
    // Every segment the turn speaks, kept only to tell the canvas whether
    // this turn is being read aloud.
    const speechSegments: string[] = []
    let pendingSpeech = ''
    const flushPendingSpeech = () => {
      if (pendingSpeech.trim()) speechSegments.push(pendingSpeech)
      pendingSpeech = ''
    }
    // Everything this turn has already said — duplicate-suppression reference.
    let turnText = ''
    // Pictures this turn has already rendered. The server is the real fix
    // for repeated cards (see homeschool-api's shown_aid_ids), and this is
    // the same guarantee restated where the rendering actually happens —
    // `tool` chunks have had isDuplicateUtterance below since the beginning
    // and `visual_aid` chunks never had anything.
    //
    // Per TURN, exactly like the server's, and for the same reason: picture
    // study is look → put away → narrate, so re-showing a picture in a
    // LATER turn is the method working. A set that outlived the turn would
    // silently break that, which is worse than the bug it prevents.
    const shownAidIds = new Set<string>()
    try {
      for await (const chunk of runChat(subject, historyForApi(), childMessage, drawingImage, abortRef.current.signal, previousSubjectRef.current)) {
        if (chunk.type === 'text') {
          fullText += chunk.content
          pendingSpeech += chunk.content
          turnText += chunk.content
          voice?.push(chunk.content)
          setMessages((prev) => prev.map((m) => (m.id === assistantId ? { ...m, content: fullText } : m)))
        } else if (chunk.type === 'tool') {
          flushPendingSpeech()
          // Side effects still fire even for a suppressed duplicate card —
          // only the repeated words are dropped, not the action.
          if (chunk.tool === 'invite_handwriting') invitedCanvas.invite()
          if (chunk.tool === 'invite_logic_practice') setShowLogic(true)
          if (chunk.tool === 'invite_music_practice') setShowMusic(true)
          if (chunk.tool === 'invite_instrument_practice') setShowInstrument(true)
          if (chunk.tool === 'invite_ear_training') setShowEar(true)
          if (chunk.tool === 'invite_classical_practice' && (chunk.language === 'latin' || chunk.language === 'greek')) {
            setClassicalLanguage(chunk.language)
          }
          // Orator's Studio's card is how the visitor opens the studio, so it
          // is always shown, even when the turn already said the same words.
          if (chunk.tool !== 'invite_orators_studio' && isDuplicateUtterance(chunk.content, turnText)) {
            // The turn already said this — don't render or speak it twice
            // (see dedupe.ts; the deterministic CX backstop for the model
            // restating a tool card's content as plain text).
          } else {
            setMessages((prev) => [...prev, { id: `tool-${Date.now()}-${Math.random()}`, role: 'assistant', content: chunk.content, tool: chunk.tool, subject }])
            speechSegments.push(chunk.content)
            voice?.push(` ${chunk.content} `)
            turnText += ' ' + chunk.content
          }
        } else if (chunk.type === 'visual_aid' && chunk.visualAid) {
          // `&& chunk.visualAid` matches SocraticChat.tsx's own guard, and
          // is load-bearing now in a way it wasn't before: the previous
          // code only PASSED this object along, so a malformed chunk was
          // harmless, whereas the dedupe below reads `.id` off it and
          // would throw. These two files are meant to mirror each other.
          if (!shownAidIds.has(chunk.visualAid.id)) {
            shownAidIds.add(chunk.visualAid.id)
            setMessages((prev) => [...prev, { id: `aid-${Date.now()}-${Math.random()}`, role: 'assistant', content: '', visualAid: chunk.visualAid, subject }])
          }
        } else if (chunk.type === 'subject_complete') {
          flushPendingSpeech()
          setMessages((prev) => [...prev, { id: `tool-${Date.now()}-${Math.random()}`, role: 'assistant', content: chunk.content, tool: 'subject_complete', subject }])
          speechSegments.push(chunk.content)
          voice?.push(` ${chunk.content} `)
          setSubjectsCompleted((prev) => (prev.includes(subject) ? prev : [...prev, subject]))
          advanceSubjectRef.current = true
          advanceTargetRef.current = chunk.next_subject
        } else if (chunk.type === PAUSE_CHUNK_TYPE) {
          // The visitor asked to pause. Bede's one-line acknowledgment (the
          // text just before this) is still spoken; after that, nothing
          // Bede-initiated happens until the visitor comes back.
          setChatPaused(true)
        } else if (chunk.type === 'done') {
          break
        }
      }
      flushPendingSpeech()
      // Continuing Mastery card's data source — see subjectLastExchange's
      // own declaration above. Recorded for every completed turn in this
      // subject, including the silent [START]/[CONTINUE] sentinels (in
      // which case childText stays unset and the card just shows Bede's
      // side) — a real turn always has SOME reply text once we reach here.
      // Best-effort and deliberately unawaited-for-correctness: a ledger
      // that lags one turn is fine, a turn that fails because the ledger
      // did is not.
      fetchDemoActivity(token).then(setWorkLedger).catch(() => {})
      const bedeReply = (fullText || turnText).trim()
      if (bedeReply) {
        setSubjectLastExchange((prev) => recordExchange(prev, subject, childMessage, bedeReply, Date.now()))
      }
      // Speech is never awaited here: isSpeaking (tracked by useTextToSpeech
      // itself) gates the mic/turn-coordination effects below on its own, so
      // the send button, mic and text input never wait on the voice.
      const willSpeak = ttsEnabled && !practiceOpen && speechSegments.length > 0
      // The rest of the last sentence: everything else is already queued.
      voice?.end()
      voice = null
      invitedCanvas.turnEnded(willSpeak)
    } catch (err) {
      setMessages((prev) => prev.filter((m) => m.id !== assistantId || m.content))
      if (err instanceof TrialSessionEndedError) {
        onSessionInvalid?.()
      } else if (err instanceof Error && err.name !== 'AbortError') {
        // A dropped connection reaches here as Safari's "Load failed" or
        // Chrome's "Failed to fetch" — browser-internal wording a visitor
        // cannot act on, and which reads as though Bede itself broke. By
        // this point api.ts has already retried it (see TUTOR_MAX_ATTEMPTS),
        // so this is a connection that stayed down. friendlyErrorMessage is
        // deliberately NOT reused here: its wording guesses at a backend
        // waking from idle, which is right at the code screen and wrong
        // mid-lesson, where the session is demonstrably already awake.
        const content = readerFacingError(err, t('chatScreen.turnNetworkFailed'))
        setMessages((prev) => [...prev, { id: `err-${Date.now()}`, role: 'system', content: `⚠️ ${content}` }])
      }
    } finally {
      // A turn that failed or was cut short speaks what it already showed.
      voice?.end()
      // A turn that failed or was cut short still opens the pad it invited.
      invitedCanvas.turnEnded(false)
      setIsStreaming(false)
      // Subject-advance itself now happens in the turnJustEnded effect
      // below, once isSpeaking (not just isStreaming) has also settled —
      // advancing while Bede's own transition line is still playing would
      // cut it off mid-sentence.
    }
  }, [runChat, subject, activeSubjects, historyForApi, ttsEnabled, practiceOpen, openSpeechStream, stopSpeech, stopListening, onSessionInvalid, t, invitedCanvas, setChatPaused])

  // Fires once when a turn's text AND speech have both genuinely finished
  // (not just the text) — see the fire-and-forget speak() comment above for
  // why these can no longer be assumed to finish together. Currently only
  // used for the deferred subject-advance that used to live in send()'s own
  // finally block; the mic-restart/keepalive effects further below already
  // watch isStreaming and isSpeaking independently and don't need this.
  const turnActiveRef = useRef(false)
  useEffect(() => {
    const turnActiveNow = isStreaming || isSpeaking
    if (turnActiveNow) {
      turnActiveRef.current = true
      return
    }
    if (turnActiveRef.current) {
      turnActiveRef.current = false
      if (advanceSubjectRef.current && !chatPausedRef.current) {
        advanceSubjectRef.current = false
        const target = advanceTargetRef.current
        advanceTargetRef.current = undefined
        // Brief pause so the child can read (and hear, if TTS is on)
        // Bede's transition line first.
        setTimeout(() => {
          const next = subjectAfter(activeSubjects, subject, target)
          if (next) setSubject(next)
        }, 2500)
      }
    }
  }, [isStreaming, isSpeaking, subject, activeSubjects])

  useEffect(() => {
    if (openerFired.current.has(subject)) return
    openerFired.current.add(subject)
    consecutiveAutoContinues.current = 0  // fresh subject, fresh idle-continue budget
    // A new subject opens only by the visitor's choice or Bede's own
    // suggestion, and a pause blocks the second: the pause ends.
    setChatPaused(false)
    runStream('[START]', null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [subject])

  // Idle re-engagement — a demo session should never just sit frozen once
  // Bede's turn ends. Waits IDLE_CONTINUE_MS after a turn genuinely finishes
  // (streaming done AND any spoken audio has finished — never talk over
  // Bede's own voice) and, if the child still hasn't responded, sends the
  // silent [CONTINUE] sentinel. Checks inputRef/showCanvas at fire time
  // (not as effect dependencies) so a child mid-typing or mid-drawing is
  // never interrupted — those are exactly the moments this must stay quiet.
  useEffect(() => {
    if (isStreaming || isSpeaking || sessionPaused || practiceOpen || chatPaused || waitingForChild) return
    if (consecutiveAutoContinues.current >= MAX_CONSECUTIVE_AUTO_CONTINUES) return
    const id = setTimeout(() => {
      if (inputRef.current.trim() || showCanvas || invitedCanvas.waiting || practiceOpen) return  // actively composing, drawing or practicing — leave them be
      if (chatPausedRef.current || waitingForChildRef.current) return  // the visitor asked to pause: Bede waits, however long
      consecutiveAutoContinues.current += 1
      runStream(IDLE_CONTINUE_SENTINEL, null)
    }, IDLE_CONTINUE_MS)
    return () => clearTimeout(id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isStreaming, isSpeaking, showCanvas, invitedCanvas.waiting, messages, sessionPaused, practiceOpen, chatPaused, waitingForChild])

  // The Pause button: Bede stops at once, with no words needed: his voice
  // (the shared audio element is paused and every queued or still-loading
  // piece is dropped, so nothing stale plays later; useTextToSpeech's
  // stop()), any reply still arriving, and a mic that is listening or
  // getting ready. Everything Bede-initiated stays off until the visitor acts.
  const pauseLesson = () => {
    logDebug('lesson paused by the Pause button')
    setChatPaused(true)
    advanceSubjectRef.current = false
    advanceTargetRef.current = undefined
    stopSpeech()
    stopListening()
    cancelPrewarmRef.current()
    if (isStreaming) abortRef.current?.abort()
  }

  // A paused lesson nobody touches for the idle time (the app's own 30
  // minutes, idleTimeout.ts) signs the visitor out the normal way, with the
  // app's 90-second "still there?" warning first. Only while paused and not
  // on a break (the break has its own 5-minute rule above); a lesson that is
  // not paused keeps the demo's old behaviour, which has no idle logout.
  const [pausedIdleWarning, setPausedIdleWarning] = useState(false)
  const busyRef = useRef(false)
  busyRef.current = isStreaming || isSpeaking
  const onPausedIdleRef = useRef(onPausedIdle)
  onPausedIdleRef.current = onPausedIdle
  useEffect(() => {
    if (!chatPaused || sessionPaused) { setPausedIdleWarning(false); return }
    let lastActive = Date.now()
    const reset = () => { lastActive = Date.now(); setPausedIdleWarning(false) }
    const events = ['pointerdown', 'keydown', 'touchstart', 'scroll']
    events.forEach((e) => window.addEventListener(e, reset, { passive: true }))
    const id = setInterval(() => {
      if (busyRef.current) { reset(); return }
      const status = idleStatus({ lastActiveAt: lastActive, now: Date.now() })
      if (status === 'expired') {
        clearInterval(id)
        logDebug('paused lesson idle: signing out')
        onPausedIdleRef.current?.()
      } else setPausedIdleWarning(status === 'warning')
    }, IDLE_CHECK_INTERVAL_MS)
    return () => {
      events.forEach((e) => window.removeEventListener(e, reset))
      clearInterval(id)
    }
  }, [chatPaused, sessionPaused])

  // Resume, the same button: the lesson is there again exactly as it was,
  // and nothing is sent, spoken or listened for. The next turn starts when
  // the visitor talks, types or presses the mic. Interrupted audio is not
  // replayed, and the idle [CONTINUE] waits for that next turn too.
  const resumeLesson = () => {
    logDebug('lesson resumed by the Resume button')
    setChatPaused(false)
    consecutiveAutoContinues.current = 0
  }

  const send = (overrideMsg?: string) => {
    // overrideMsg lets dictation mode send a transcript directly, without a
    // setInput()-then-read round trip through React state.
    const msg = (overrideMsg ?? input).trim()
    if ((!msg && !pendingDrawing) || isStreaming || sessionPaused || practiceOpen) return
    stopSpeech()
    stopListening()
    setInput('')
    consecutiveAutoContinues.current = 0  // a real response — the idle-continue cap starts fresh
    // Sending anything ends a pause. If the message is itself a request to
    // pause, the server's `pause` chunk sets it again.
    childIsBack()
    const fullMsg = pendingDrawing ? msg + (msg ? ' ' : '') + '[✏️ Drawing]' : msg
    const drawing = pendingDrawing
    setPendingDrawing(null)
    setMessages((prev) => [...prev, { id: `user-${Date.now()}`, role: 'user', content: fullMsg, subject }])
    runStream(fullMsg, drawing ? drawing.slice(drawing.indexOf(',') + 1) : null)
  }

  // Keep continuous mode's onFinal pointing at the CURRENT send().
  sendRef.current = send

  // A finished quiz's result goes to Bede as soon as the chat is back, so
  // Bede picks the lesson up from it rather than the visitor having to.
  const [quizResultMessage, setQuizResultMessage] = useState<string | null>(null)
  useEffect(() => {
    if (!quizResultMessage || practiceOpen || isStreaming) return
    setQuizResultMessage(null)
    sendRef.current(quizResultMessage)
  }, [quizResultMessage, practiceOpen, isStreaming])

  // Voice review: the child presses Send on the transcript they were just
  // shown, or Cancel to discard it — nothing reaches Bede without one of
  // these (see pendingVoiceTranscript / the useHybridVoiceInput onFinal above).
  const confirmVoiceTranscript = () => {
    if (!pendingVoiceTranscript?.trim()) return
    logDebug(`voice review CONFIRMED chars=${pendingVoiceTranscript.length}`)
    const text = pendingVoiceTranscript
    setPendingVoiceTranscript(null)
    send(text)
  }

  const cancelVoiceTranscript = () => {
    logDebug(`voice review CANCELLED chars=${pendingVoiceTranscript?.length ?? 0}`)
    setPendingVoiceTranscript(null)
  }

  // Lets a child bring narration written offline with a smart pen/notebook
  // (e.g. inq — its own AI already transcribed the handwriting to a
  // .txt/.pdf) straight into the chat input, same as anything typed or
  // spoken — reads the file client-side, sends it to the backend for text
  // extraction only (nothing is stored), then drops the result into the
  // input box so the child can review or edit it before sending normally.
  const handleNarrationFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''  // allow re-selecting the same file next time
    if (!file) return
    setUploadingNarration(true)
    try {
      const dataUrl = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(reader.result as string)
        reader.onerror = () => reject(new Error('Could not read that file'))
        reader.readAsDataURL(file)
      })
      const text = await extractNarrationText(token, file.name, dataUrl.slice(dataUrl.indexOf(',') + 1))
      setInput((prev) => (prev.trim() ? prev + '\n' + text : text))
    } catch (err) {
      if (err instanceof TrialSessionEndedError) {
        onSessionInvalid?.()
      } else {
        setMessages((prev) => [...prev, { id: `err-${Date.now()}`, role: 'system', content: `⚠️ ${err instanceof Error ? err.message : 'Could not read that file'}` }])
      }
    } finally {
      setUploadingNarration(false)
    }
  }

  return (
    // Chat mode leaves the plain white behind for a nature palette — the
    // default is warm parchment tan flowing into light sage, with leaf-green
    // accents on the speaking surfaces (user bubbles, send button), and the
    // visitor can pick a different nature-drawn background from the header's
    // ThemePicker (persisted per device via useChatTheme).
    // h-dvh (dynamic viewport height), not h-screen (100vh) — on mobile
    // Safari/Chrome, 100vh is computed as if the address-bar chrome were
    // always collapsed, so it's routinely TALLER than what's actually
    // visible. That extra height pushed this fixed header (shrink-0) into
    // the page's own overflow, so scrolling the chat dragged the whole
    // page — header included — off-screen, needing several scroll-back-up
    // attempts to reach the subject switcher again. dvh tracks the real
    // visible viewport as the chrome shows/hides, so this container's
    // height always matches what's actually on screen.
    <div className={`flex flex-col h-dvh ${theme.bgClass}`}>
      {showDebug && <DebugOverlay onClose={() => setShowDebug(false)} />}
      {/* pr-14 reserves clearance for TextSizeControl (main.tsx, fixed
          top-3 right-3, 36px) so this header's own trailing content never
          renders underneath it — the collapsed icon-only button still
          covers a real corner of the viewport, not just page content. */}
      {/* relative z-30: the Continuing Mastery panel is absolutely
          positioned inside this header and floats DOWN over the chat body
          below. The chat wrapper is itself `relative` and carries a z-10
          break overlay, so without a stacking context above it here, a
          panel painted from earlier markup would render underneath the
          conversation it is supposed to cover. */}
      {/* [container-type:inline-size]: Essay Studio's button (the app's,
          mirrored) sizes its label by this bar's width in rem, so the text
          size counts; see lessonHeaderLayout.ts. */}
      {/* The app's rem-based top bar (lessonHeaderLayout.ts, a byte-for-byte
          copy): every row's size is decided by the bar's own width in rem, so
          200% text on a phone wraps instead of running off the screen. Bede,
          the subject, Essay Studio and a labelled More menu. The identity and
          the two links moved into More (owner direction 2026-12-01). */}
      <header className={`relative z-30 ${HEADER_CLASS}`} data-testid="lesson-header">
        <div className={HEADER_ROW_CLASS}>
          <div className={BRAND_CLASS}>
            <img
              src={`${import.meta.env.BASE_URL}bede-icon.webp`}
              alt="Bede"
              className={`w-8 h-8 rounded-full object-cover shrink-0 transition-transform duration-150 ${
                isSpeaking ? 'animate-bede-talk ring-2 ring-amber-300 shadow-[0_0_10px_rgba(217,180,90,0.6)]' : ''
              }`}
            />
          </div>
          <div className={LESSON_CLASS}>
            {/* Subjects the child has started read "in progress" here; picking
                one carries on where it stopped (owner choice 2026-11-29: the
                Continuing Mastery card floated over the conversation). */}
            <select
              id="subject-select"
              value={subject}
              onChange={(e) => setSubject(e.target.value as Subject)}
              aria-label={t('chatScreen.learningSubject')}
              title={t('chatScreen.learningSubject')}
              className={`${SUBJECT_BUTTON_CLASS} min-h-[44px] rounded-lg border border-sage-300 bg-white pl-3 pr-2 py-2 short:py-1 short:leading-none text-sm font-medium text-sage-800 hover:border-sage-400 cursor-pointer transition-colors`}
            >
              {activeSubjects.map((s) => (
                <option key={s} value={s}>
                  {subjectOptionLabel(t, s, inProgress.includes(s) && s !== subject)}
                </option>
              ))}
            </select>
          </div>
          <div className={ACTIONS_CLASS}>
            {/* Essay Studio, on every subject (owner direction 2026-11-29). */}
            <div className={ESSAY_SLOT_CLASS}>
              <EssayStudioEntry
                token={token} studentName={displayName} subject={subject} plan={activeSubjects}
                disabled={isStreaming || sessionPaused} refreshKey={essayRefresh} onOpen={setEssayDraftId}
                onOpenSetup={() => setShowParentSetup(true)}
              />
            </div>
            {/* Orator's Studio, beside Essay Studio, on every subject. Its
                panel says why when the studio is not open (it opens in grade
                3). On a phone at large text it is a row in More instead. */}
            <div className={ORATOR_SLOT_CLASS}>
              <OratorsStudioEntry
                token={token} studentName={displayName} disabled={isStreaming || sessionPaused}
                onOpen={() => { stopSpeech(); stopListening(); setShowOratorsStudio(true) }}
              />
            </div>
            <div className={MORE_SLOT_CLASS}>
              <MoreMenu label={t('header.more')}>
                {(close) => (
                  <>
                    {/* Session identity: the name and the code on one plain line. */}
                    <p className="px-3 pb-1 pt-1 text-sm text-navy-800">
                      <span className="font-semibold">{displayName}</span>{' '}
                      <span className="font-mono text-xs tabular-nums text-gray-500">{code}</span>
                    </p>
                    {currentUnit && (
                      <p className="px-3 pb-2 text-xs text-gray-600">{t('continuingMastery.followingOwnLesson', { unit: currentUnit })}</p>
                    )}

                    <MoreGroup title={t('moreMenu.thisLesson')}>
                      {/* Orator's Studio as a row, only where the bar has no room
                          for its button (ORATOR_MENU_SLOT_CLASS). */}
                      <div className={ORATOR_MENU_SLOT_CLASS}>
                        <OratorsStudioEntry
                          variant="menu" token={token} studentName={displayName} disabled={isStreaming || sessionPaused}
                          onOpen={() => { close(); stopSpeech(); stopListening(); setShowOratorsStudio(true) }}
                        />
                      </div>
                      <button type="button" data-more-item="" className={MORE_ITEM_CLASS}
                        onClick={() => { close(); setShowPracticeCoach(true) }}>
                        <BookOpenCheck size={16} aria-hidden="true" /> {t('demoPractice.title')}
                      </button>
                      {['K', '1', '2'].includes(grade) && ([
                        ['number', Calculator, t('k2Math.open'), () => setShowNumberTime(true)],
                        ['sound', AudioLines, t('demoK2Practice.soundTime'), () => setShowSoundTime(true)],
                        ['map', MapIcon, t('demoK2Practice.mapPractice'), () => setShowMapPractice(true)],
                      ] as const).map(([key, Icon, label, open]) => (
                        <button key={key} type="button" data-more-item="" disabled={isStreaming} className={MORE_ITEM_CLASS}
                          onClick={() => { close(); stopSpeech(); stopListening(); stopNumberTimeSpeech(); open() }}>
                          <Icon size={16} aria-hidden="true" /> {label}
                        </button>
                      ))}
                    </MoreGroup>

                    {(!parentControls.appearanceLocked || (voiceCanSpeak && ttsEnabled)) && (
                      <MoreGroup title={t('moreMenu.lookAndSound')}>
                        {!parentControls.appearanceLocked && (
                          <ThemePicker theme={theme} onSelect={setThemeId} bubble={bubble} onSelectBubble={setBubbleId}
                            label={t('themePicker.backgroundTheme')} />
                        )}
                        {/* How fast Bede talks: the visitor's own per-device choice
                            (useVoiceSpeed). Only while Bede's voice can speak and is
                            not muted. */}
                        {voiceCanSpeak && ttsEnabled && <VoiceSpeedControl />}
                      </MoreGroup>
                    )}

                    <MoreGroup title={t('moreMenu.grownUps')}>
                      {/* Parent controls first. They stay reachable when the
                          appearance lock hides the picker: it's how you unlock. */}
                      <ParentControlsMenu
                        controls={parentControls}
                        onChange={setParentControls}
                        onOpenSetup={() => { close(); setShowParentSetup(true) }}
                        debugOn={showDebug}
                        onToggleDebug={() => setShowDebug((v) => !v)}
                        label={t('parentControls.tooltip')}
                      />
                      {/* Ask Bede, Mastery preview and Feedback: rows, each closing the menu. */}
                      <div onClick={close} className="flex flex-col">
                        {header}
                      </div>
                    </MoreGroup>

                    <div className="mt-1 border-t border-sage-100 pt-1">
                      <button type="button" data-more-item="" className={MORE_ITEM_CLASS} onClick={() => { close(); onFinishDemo() }}>
                        <LogOut size={16} aria-hidden="true" /> {t('header.finishDemo')}
                      </button>
                    </div>
                  </>
                )}
              </MoreMenu>
            </div>
          </div>
        </div>
        <DemoWorkLedgerCard ledger={workLedger} />
      </header>
      {showPracticeCoach && (
        <DemoPracticeCoach
          token={token}
          onClose={() => setShowPracticeCoach(false)}
          onApproved={(items) => {
            setApprovedPractice(items)
            setPracticeRun((run) => run + 1)
          }}
          onStartQuiz={(title, questions) => {
            // Bede stops talking and listening: the quiz has the screen now.
            stopSpeech()
            stopListening()
            invitedCanvas.cancel()
            setRunningQuiz({ title, questions })
            setPracticeRun((run) => run + 1)
          }}
        />
      )}
      {runningQuiz && (
        // Its own full-screen sheet, like the K-2 rounds: the quiz used to be
        // added above the whole conversation, out of sight, so starting it
        // looked like going straight back to the chat. Finishing hands the
        // result to Bede, which is the way back; the X leaves without one.
        <div
          role="dialog" aria-modal="true" aria-label={runningQuiz.title}
          className="fixed inset-0 z-40 flex flex-col bg-parchment-50"
        >
          <header className="flex items-center gap-2 pl-3 pr-16 sm:pl-4 py-2 border-b border-sage-200 bg-white">
            <h2 className="min-w-0 flex-1 truncate text-base font-semibold text-navy-700">{runningQuiz.title}</h2>
            <button
              type="button" onClick={() => setRunningQuiz(null)}
              aria-label={t('routine.back')} title={t('routine.back')}
              className="min-h-14 min-w-14 flex items-center justify-center rounded-lg text-gray-500 hover:bg-gray-100"
            >
              <X size={20} />
            </button>
          </header>
          <div className="flex-1 overflow-y-auto p-4">
            <div className="mx-auto max-w-xl">
              <QuizRunner
                key={`quiz-${practiceRun}`}
                title={runningQuiz.title}
                questions={runningQuiz.questions}
                onFinish={(summary) => {
                  // Sent once the sheet has closed (the effect below): while
                  // the quiz is open, the chat is waiting and would refuse it.
                  setQuizResultMessage(t('quizRunner.chatSummary', { title: runningQuiz.title, right: summary.right, total: summary.total }))
                  setRunningQuiz(null)
                }}
              />
            </div>
          </div>
        </div>
      )}
      {/* Orator's Studio: Bede reads the other parts of a scene in Bede's own
          voice, and only when that voice can speak; otherwise the other parts
          are on screen. Only the passage's own lines are spoken, never what
          the visitor says or types. Nothing in it is recorded. */}
      {showOratorsStudio && (
        <OratorsStudio
          token={token} transport={demoOratorTransport(token)}
          onClose={() => { stopNumberTimeSpeech(); setShowOratorsStudio(false) }}
          onSpeak={voiceCanSpeak && ttsEnabled ? speakNumberTime : undefined}
        />
      )}
      {showNumberTime && (
        <K2MathPractice
          transport={demoMathTransport(token)}
          showTopicPicker
          onClose={() => {
            stopNumberTimeSpeech()
            setShowNumberTime(false)
          }}
          onSpeak={ttsEnabled ? speakNumberTime : undefined}
          canSpeak={ttsEnabled}
        />
      )}
      {/* Sound Time and Map Practice: the household app's rounds, built and
          checked by the server, held only for this demo session and never
          recorded. Spoken in Bede's own voice only, like Number Time. */}
      {showSoundTime && (
        <K2PhonicsPractice
          transport={demoPhonicsTransport(token)}
          onClose={() => {
            stopNumberTimeSpeech()
            setShowSoundTime(false)
          }}
          onSpeak={ttsEnabled ? speakNumberTime : undefined}
          canSpeak={ttsEnabled}
        />
      )}
      {/* Reasoning Practice: the household round, built and checked by the
          server; right "Your turn" answers go to this demo session's work
          record only. Spoken in Bede's own voice only, like Number Time. */}
      {showLogic && (
        <LogicPractice
          transport={demoLogicTransport(token)}
          onClose={() => {
            stopNumberTimeSpeech()
            setShowLogic(false)
          }}
          onSpeak={ttsEnabled ? speakNumberTime : undefined}
        />
      )}
      {/* Music Practice: the household round, built from the server's fixed
          music tables and checked by the server; no sound is played. Right
          "Your turn" answers go to this demo session's work record only.
          Spoken in Bede's own voice only, like Number Time. */}
      {showMusic && (
        <MusicPractice
          transport={demoMusicTransport(token)}
          onClose={() => {
            stopNumberTimeSpeech()
            setShowMusic(false)
          }}
          onSpeak={ttsEnabled ? speakNumberTime : undefined}
        />
      )}
      {/* Instrument Practice: the household round, built from the server's
          fixed tables and checked by the server. The keys sound tones the
          browser makes itself, started inside the tap; right "Your turn"
          phrases go to this demo session's work record only. Spoken in
          Bede's own voice only, like Number Time. */}
      {showInstrument && (
        <InstrumentPractice
          transport={demoInstrumentTransport(token)}
          onClose={() => {
            stopAllTones()
            stopNumberTimeSpeech()
            setShowInstrument(false)
          }}
          onSpeak={ttsEnabled ? speakNumberTime : undefined}
          voice={toneVoice}
        />
      )}
      {/* Ear Training: the household round. The tones are made by this browser
          from the visitor's own tap (toneEngine.ts), never Bede's voice; right
          "Your turn" answers are never recorded, and a finished round writes one
          line to this demo session's work record only. */}
      {showEar && (
        <EarTraining
          transport={demoEarTransport(token)}
          voice={toneVoice}
          onClose={() => {
            stopAllTones()
            stopNumberTimeSpeech()
            setShowEar(false)
          }}
          onSpeak={ttsEnabled ? speakNumberTime : undefined}
        />
      )}
      {/* Latin or Greek practice: the household round, built from the fixed
          texts and checked by the server; right "Your turn" answers go to this
          demo session's work record only. Spoken in Bede's own voice only,
          never Greek letters. */}
      {classicalLanguage && (
        <ClassicalPractice
          language={classicalLanguage}
          transport={demoClassicalTransport(token, classicalLanguage)}
          onClose={() => {
            stopNumberTimeSpeech()
            setClassicalLanguage(null)
          }}
          onSpeak={ttsEnabled ? speakNumberTime : undefined}
        />
      )}
      {showMapPractice && (
        <MapPractice
          transport={demoMapTransport(token)}
          onClose={() => {
            stopNumberTimeSpeech()
            setShowMapPractice(false)
          }}
          onSpeak={ttsEnabled ? speakNumberTime : undefined}
        />
      )}

      {/* Chat body + input share one relative wrapper so the mandatory
          break / session-over overlay can cover both while leaving the
          header (parent controls, Finish) reachable — a demo visitor is
          never locked away from ending or adjusting the session. */}
      <div className="flex-1 flex flex-col min-h-0 relative">
      {/* The optional break, OFFERED. A banner rather than an overlay on
          purpose: it sits beside the lesson instead of interrupting it. The
          mandatory break below is unaffected and still has no dismiss
          button. */}
      {showBreakSuggestion && suggestedBreak && (
        <div className="absolute inset-x-0 top-0 z-10 p-3">
          <div className="mx-auto max-w-md rounded-2xl border border-sage-200 bg-white shadow-lg p-4">
            <div className="flex items-start gap-3">
              <Footprints size={20} className="mt-0.5 flex-shrink-0 text-sage-600" />
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium text-gray-800">
                  {t('sessionPaused.breakSuggestionTitle', {
                    minutes: suggestedBreak.mark * SUGGESTED_BREAK_INTERVAL_MINUTES,
                  })}
                </p>
                <p className="mt-0.5 text-xs text-gray-500">{t('sessionPaused.breakSuggestionBody')}</p>
                <div className="mt-3 flex flex-wrap gap-2">
                  <button
                    onClick={() => setAcceptedBreakKey(suggestedBreak.key)}
                    className="rounded-xl bg-sage-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sage-700"
                  >
                    {t('sessionPaused.breakSuggestionTake')}
                  </button>
                  <button
                    onClick={() => setDismissedBreakKey(suggestedBreak.key)}
                    className="rounded-xl border border-gray-200 px-3 py-1.5 text-xs font-medium text-gray-600 hover:bg-gray-50"
                  >
                    {t('sessionPaused.breakSuggestionKeepGoing')}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
      {/* A break the child chose. Same full-screen treatment as a mandatory
          one — the point is to be away from the device — but it ends when
          they say so rather than on a clock, and it cannot outlive the mark
          it belongs to. */}
      {voluntaryBreakActive && suggestedBreak && (
        <div className="absolute inset-0 z-10 flex items-center justify-center bg-parchment-50/90 backdrop-blur-sm p-6">
          <div className="bg-white rounded-2xl border border-sage-200 shadow-xl p-8 max-w-sm w-full text-center">
            <Footprints size={36} className="mx-auto mb-4 text-sage-500" />
            <h2 className="text-xl font-display font-bold text-gray-800 mb-2">
              {t('sessionPaused.voluntaryBreakTitle')}
            </h2>
            <p className="text-sm text-gray-600 mb-4">
              {t('sessionPaused.voluntaryBreakBody', { name: displayName })}
            </p>
            {breakActivity && (
              <div className="bg-sage-50 border border-sage-200 rounded-xl px-4 py-3 mb-4 text-sm text-sage-800">
                {t(`breakActivities.${breakActivityIndex}`, breakActivity.prompt)}
              </div>
            )}
            <button
              onClick={() => {
                setAcceptedBreakKey(null)
                setDismissedBreakKey(suggestedBreak.key)
              }}
              className="rounded-xl bg-sage-600 px-4 py-2 text-sm font-medium text-white hover:bg-sage-700"
            >
              {t('sessionPaused.voluntaryBreakResume')}
            </button>
          </div>
        </div>
      )}
      {(isSessionBreak || isConcluded) && (
        <div className="absolute inset-0 z-10 flex items-center justify-center bg-parchment-50/90 backdrop-blur-sm p-6">
          <div className={`bg-white rounded-2xl border shadow-xl p-8 max-w-sm w-full text-center ${isConcluded ? 'border-sage-200' : 'border-amber-200'}`}>
            {isConcluded ? (
              <>
                <div className="mx-auto mb-4 w-12 h-12 rounded-full bg-sage-100 flex items-center justify-center">
                  <Check size={24} className="text-sage-600" />
                </div>
                <h2 className="text-xl font-display font-bold text-gray-800 mb-2">{t('sessionPaused.greatWorkToday')}</h2>
                <p className="text-sm text-gray-600 mb-1">
                  {t('sessionPaused.finishedLearningTime', { name: displayName })}
                </p>
                <p className="text-sm text-gray-500">{t('sessionPaused.useFinishAbove')}</p>
              </>
            ) : (
              <>
                <Coffee size={36} className="mx-auto mb-4 text-amber-500" />
                <h2 className="text-xl font-display font-bold text-gray-800 mb-2">{t('sessionPaused.breakTime')}</h2>
                <p className="text-sm text-gray-600 mb-1">{t('sessionPaused.workedHard', { name: displayName })}</p>
                <p className="text-sm text-gray-500 mb-4">{t('sessionPaused.stepAway')}</p>
                {breakActivity && (
                  <div className="bg-amber-50 border border-amber-200 rounded-xl px-4 py-3 mb-4 text-sm text-amber-800">
                    {t(`breakActivities.${breakActivityIndex}`, breakActivity.prompt)}
                  </div>
                )}
                <div className="text-3xl font-mono font-bold text-amber-600 mb-1">{fmtTime(sessionPhase.remainingSecs)}</div>
                <p className="text-xs text-gray-400">{t('sessionPaused.untilNextBlock')}</p>
              </>
            )}
          </div>
        </div>
      )}
      <div className="flex-1 overflow-y-auto px-4 py-4 space-y-3">
        {approvedPractice.length > 0 && (
          <DemoPracticeDelivery
            key={practiceRun}
            items={approvedPractice}
            busy={isStreaming || sessionPaused}
            onAnswer={(prompt, response) => send(t('demoPractice.turnContext', { prompt, response }))}
          />
        )}
        {messages.map((msg) => (
          <MessageBubble
            key={msg.id} msg={msg} studentName={displayName} bubbleClass={bubble.className}
            onOpenOrator={isStreaming || sessionPaused ? undefined : () => { stopSpeech(); stopListening(); setShowOratorsStudio(true) }}
            onOpenLogic={isStreaming || sessionPaused ? undefined : () => { stopSpeech(); stopListening(); setShowLogic(true) }}
            onOpenMusic={isStreaming || sessionPaused ? undefined : () => { stopSpeech(); stopListening(); setShowMusic(true) }}
            onOpenInstrument={isStreaming || sessionPaused ? undefined : () => { stopSpeech(); stopListening(); setShowInstrument(true) }}
            onOpenEar={isStreaming || sessionPaused ? undefined : () => { stopSpeech(); stopListening(); setShowEar(true) }}
            onOpenClassical={isStreaming || sessionPaused ? undefined : (language) => { stopSpeech(); stopListening(); setClassicalLanguage(language) }}
          />
        ))}
        {isStreaming && messages.at(-1)?.content === '' && !messages.at(-1)?.visualAid && (
          <div className="flex items-center gap-2 text-sage-700 text-sm">
            <Loader2 size={14} className="animate-spin" /> <span>{t('chatScreen.bedeThinking')}</span>
          </div>
        )}
        {isListening && interim && (
          <div className="flex justify-end">
            <div className="max-w-[80%] rounded-2xl px-4 py-3 text-sm leading-[var(--bede-line-height,1.4375rem)] bg-sage-200/60 border border-sage-200">
              {transcriptWords.map(({ text, key, isNew }) => (
                <span
                  key={key}
                  className={isNew ? 'text-gray-400 italic animate-slide-up inline-block mr-1' : 'text-sage-900 font-semibold inline-block mr-1'}
                >
                  {text}
                </span>
              ))}
              <span className="text-sage-400">…</span>
            </div>
          </div>
        )}
        {isTranscribing && (
          <div className="flex justify-end">
            <div className="max-w-[80%] rounded-2xl px-4 py-3 text-sm leading-[var(--bede-line-height,1.4375rem)] bg-sage-200/60 text-sage-800 italic border border-sage-200 flex items-center gap-2">
              <Loader2 size={12} className="animate-spin" /> {t('chatScreen.transcribing')}
            </div>
          </div>
        )}
        {/* Voice review — nothing recorded reaches Bede until this is
            confirmed. Pressing the mic again discards it and re-records
            (see holdStart); Cancel just discards. */}
        {pendingVoiceTranscript !== null && (
          <div className="flex justify-end">
            <div className="max-w-[80%] rounded-2xl px-4 py-3 text-sm leading-[var(--bede-line-height,1.4375rem)] bg-sage-200/60 border-2 border-sage-400 flex flex-col gap-2">
              <span className="text-sage-900">{pendingVoiceTranscript}</span>
              <div className="flex gap-2 justify-end">
                <button
                  onClick={cancelVoiceTranscript}
                  className="px-3 py-1.5 rounded-lg text-xs font-medium text-sage-700 bg-white border border-sage-300 hover:bg-sage-50 transition-colors"
                >
                  {t('chatScreen.voiceReviewCancel')}
                </button>
                <button
                  onClick={confirmVoiceTranscript}
                  className="px-3 py-1.5 rounded-lg text-xs font-medium text-white bg-navy-500 hover:bg-navy-600 transition-colors"
                >
                  {t('chatScreen.voiceReviewSend')}
                </button>
              </div>
            </div>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      {pendingDrawing && (
        <div className="px-4 pb-2 flex items-center gap-2 bg-parchment-50 border-t border-sage-200 pt-2">
          <img src={pendingDrawing} alt="Your drawing" className="h-16 w-auto rounded-lg border border-sage-200 shadow-sm" />
          <div className="flex-1 text-xs text-sage-800">{t('chatScreen.drawingReady')}</div>
          <button onClick={() => setPendingDrawing(null)} title={t('chatScreen.removeDrawing')} className="text-gray-500 hover:text-gray-700 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage-400 rounded"><X size={14} /></button>
        </div>
      )}

      {/* Paused: Bede waits for the visitor. One large control to come back,
          sized in rem so it grows with the text-size setting. */}
      {pausedIdleWarning && (
        // Mirrors the app's idle warning: a notice, not a modal. Any touch
        // clears it and restarts the clock.
        <div role="status" aria-live="polite"
          className="fixed bottom-4 left-1/2 -translate-x-1/2 z-50 max-w-md px-4 py-3 rounded-2xl bg-amber-50 text-amber-900 border border-amber-200 shadow-lg text-sm text-center">
          {t('chatScreen.pausedIdleWarning')}
        </div>
      )}
      {/* On a short screen (a landscape phone) the strip is kept tight: the
          tool buttons and the field take the least height the 44px floor allows,
          and the field is 2.5rem tall, not two lines (see lessonHeaderLayout.ts). */}
      <div className="px-4 py-3 short:py-2 bg-parchment-50 border-t border-sage-200">
        {/* Paused: Bede waits for the visitor. Always mounted so a screen
            reader hears the change; empty and without height otherwise. */}
        <p aria-live="polite" data-testid="paused-notice" className={pausedNoticeClass(chatPaused && !sessionPaused)}>
          {chatPaused && !sessionPaused ? t('chatScreen.pausedNotice') : ''}
        </p>
        {/* What the mic is doing, in words a child can see at every width
            (micStatus.ts). Always mounted so a screen reader hears the change. */}
        {sttSupported && (
          <p aria-live="polite" data-testid="mic-status" className={micStatusClass(micStatus)}>
            {micStatus === 'getting-ready' && <><Loader2 size={14} className="inline animate-spin mr-1.5 align-[-2px]" aria-hidden="true" />{t('chatScreen.micGettingReady')}</>}
            {micStatus === 'live' && t(isContinuous ? 'chatScreen.micTalkNow' : 'chatScreen.micHoldListening')}
          </p>
        )}
        {/* On a phone the writing box and Send take a full row of their own
            under the tool buttons: squeezed beside five buttons the box was
            a sliver, and at large text it ran off the screen. */}
        <div className="flex flex-wrap gap-2 short:flex-nowrap short:gap-1 items-end sm:flex-nowrap">
          {/* Pause / Resume: one labelled button that stops Bede at once
              (voice, reply, mic) and, pressed again, brings the lesson back
              without Bede saying or hearing anything until the visitor does. */}
          <button
            type="button"
            data-testid="pause-toggle"
            onClick={chatPaused ? resumeLesson : pauseLesson}
            disabled={sessionPaused}
            title={chatPaused ? t('chatScreen.resumeLessonTitle') : t('chatScreen.pauseLessonTitle')}
            className={pauseToggleClass(chatPaused)}
          >
            {chatPaused ? <Play size={18} aria-hidden="true" /> : <Pause size={18} aria-hidden="true" />}
            <span>{chatPaused ? t('chatScreen.resumeLesson') : t('chatScreen.pauseLesson')}</span>
          </button>
          <button onClick={() => { invitedCanvas.cancel(); setShowCanvas(true) }} disabled={isStreaming || sessionPaused} title={t('chatScreen.drawOrWrite')} aria-label={t('chatScreen.drawOrWrite')} className="p-2.5 short:p-1.5 min-h-[44px] min-w-[44px] rounded-lg bg-sage-100 text-sage-700 hover:bg-sage-200 disabled:opacity-40 transition-all hover:scale-110 active:scale-95 flex-shrink-0">
            <PenLine size={18} />
          </button>
          <input
            ref={narrationFileInputRef}
            type="file"
            accept=".txt,.pdf"
            onChange={handleNarrationFile}
            className="hidden"
          />
          <button
            onClick={() => narrationFileInputRef.current?.click()}
            disabled={isStreaming || uploadingNarration}
            title={t('chatScreen.uploadNarration')}
            className="p-2.5 short:p-1.5 min-h-[44px] min-w-[44px] rounded-lg bg-sage-100 text-sage-700 hover:bg-sage-200 disabled:opacity-40 transition-all hover:scale-110 active:scale-95 flex-shrink-0"
          >
            {uploadingNarration ? <Loader2 size={18} className="animate-spin" /> : <FileUp size={18} />}
          </button>
          <button onClick={() => (ttsEnabled ? (setTtsEnabled(false), stopSpeech()) : setTtsEnabled(true))} title={ttsEnabled ? t('chatScreen.muteBede') : t('chatScreen.unmuteBede')} aria-label={ttsEnabled ? t('chatScreen.muteBede') : t('chatScreen.unmuteBede')} className={`p-2.5 short:p-1.5 min-h-[44px] min-w-[44px] rounded-lg transition-all hover:scale-110 active:scale-95 flex-shrink-0 ${ttsEnabled ? 'bg-sage-100 text-sage-700' : 'bg-gray-100 text-gray-400'}`}>
            {ttsEnabled ? (isSpeaking ? <Volume2 size={18} className="animate-pulse" /> : <Volume2 size={18} />) : <VolumeX size={18} />}
          </button>
          {/* Hold-to-talk vs. hands-free "Voice on" — the preference lives in
              useVoiceModePreference.ts. Defaults to hold-to-talk for every
              visitor; tapping this only switches the PREFERENCE, never
              starts/stops listening itself. */}
          {sttSupported && (
            <button
              onClick={() => setVoiceMode(isContinuous ? 'hold' : 'continuous')}
              title={t('chatScreen.voiceModeToggleTooltip')}
              aria-label={isContinuous ? t('chatScreen.voiceModeContinuous') : t('chatScreen.voiceModeHold')}
              className={`p-2.5 short:p-1.5 min-h-[44px] min-w-[44px] rounded-lg transition-all hover:scale-110 active:scale-95 flex-shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-navy-400 ${
                isContinuous ? 'bg-navy-500 text-white' : 'bg-sage-100 text-sage-700 hover:bg-sage-200'
              }`}
            >
              <Radio size={18} />
            </button>
          )}
          {sttSupported && (
            <button
              {...holdHandlers}
              disabled={isStreaming || sessionPaused || isTranscribing}
              title={isTranscribing ? t('chatScreen.transcribing') : (isListening ? t(isMicLive ? 'chatScreen.micHoldListening' : 'chatScreen.micGettingReady') : t('chatScreen.micHoldToTalk'))}
              className={`p-3 short:p-1.5 min-w-[44px] min-h-[44px] inline-flex items-center justify-center rounded-lg transition-all hover:scale-110 active:scale-95 flex-shrink-0 touch-none select-none ${isListening ? (isMicLive ? 'bg-gradient-to-br from-navy-400 to-sage-500 text-white ring-4 ring-sage-200/60 animate-pulse-soft' : MIC_GETTING_READY) : awaitingChildTurn && !chatPaused ? 'bg-sage-500 text-white animate-pulse-soft ring-2 ring-sage-300' : 'bg-sage-100 text-sage-700 hover:bg-sage-200 disabled:opacity-40'}`}
            >
              {isTranscribing || (isListening && !isMicLive) ? <Loader2 size={18} className="animate-spin" /> : <Mic size={18} />}
            </button>
          )}
          <div className="flex min-w-0 basis-full items-end gap-2 short:basis-auto short:flex-1 sm:basis-auto sm:flex-1">
            <textarea
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() } }}
              disabled={isStreaming || sessionPaused}
              placeholder={isListening ? t(isMicLive ? 'chatScreen.placeholderHoldListening' : 'chatScreen.micGettingReady') : awaitingChildTurn ? t('chatScreen.placeholderYourTurn') : t('chatScreen.placeholderTypeOrMic')}
              rows={2}
              className="min-w-0 flex-1 resize-none rounded-lg border border-sage-300 px-3 py-2 short:h-[2.5rem] short:py-1 short:leading-tight text-sm focus:outline-none focus:ring-2 focus:ring-sage-400 bg-white"
            />
            <button onClick={() => send()} disabled={isStreaming || sessionPaused || (!input.trim() && !pendingDrawing)} title={t('chatScreen.sendMessage')} className="p-2.5 short:p-1.5 min-h-[44px] min-w-[44px] rounded-lg bg-sage-500 text-white hover:bg-sage-600 disabled:opacity-40 transition-all hover:scale-110 active:scale-95 disabled:hover:scale-100 flex-shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage-400 focus-visible:ring-offset-1">
              {isStreaming ? <Loader2 size={18} className="animate-spin" /> : <Send size={18} />}
            </button>
          </div>
        </div>
      </div>
      </div>

      {essayDraftId && (
        <EssayStudio
          token={token} studentName={displayName} draftId={essayDraftId}
          onClose={() => { setEssayDraftId(null); setEssayRefresh((n) => n + 1) }}
        />
      )}

      {showParentSetup && (
        <DemoParentSetup
          token={token}
          grade={grade}
          initial={parentSetup}
          onSaved={(config) => {
            setParentSetup(config)
            if (config.subjects?.length) {
              setActiveSubjects(config.subjects)
              // The open subject may no longer be on the plan. Move to the
              // first one that is, rather than leaving the child on a
              // subject the server has been told this session does not have.
              if (!config.subjects.includes(subject)) setSubject(config.subjects[0])
            }
          }}
          onClose={() => { setShowParentSetup(false); setEssayRefresh((n) => n + 1) }}
        />
      )}

      {showCanvas && (
        <Suspense fallback={null}>
          <HandwritingCanvas
            onSubmit={(dataUrl) => { setPendingDrawing(dataUrl); setShowCanvas(false) }}
            onCancel={() => setShowCanvas(false)}
            subject={subject}
            gradeStage={gradeStage}
            // Whose page this is, for as long as this demo session lasts.
            // The canvas unmounts every time the visitor goes back to the
            // chat, so without this the drawing would go with it (see
            // canvasPersistence.ts). Same session code the chat history
            // above is already kept under, and like it, kept in this tab
            // only - nothing here reaches the server.
            persistKey={code}
          />
        </Suspense>
      )}
    </div>
  )
}

// bubbleClass: the reader's chosen bubble color (useChatTheme) — passed down
// from the one hook instance in ChatScreen rather than re-subscribing per bubble.
/** The Greek round's card prefix (an amphora); the Latin card's is a classical
 * building. Same in every locale, so a stored card reopens the right language. */
const GREEK_PRACTICE_CARD_PREFIX = '\u{1F3FA} '

function MessageBubble({ msg, studentName, bubbleClass, onOpenOrator, onOpenLogic, onOpenMusic, onOpenInstrument, onOpenEar, onOpenClassical }: {
  msg: DisplayMessage
  studentName: string
  bubbleClass: string
  /** Opens Orator's Studio from Bede's invitation card. */
  onOpenOrator?: () => void
  /** Reopens Reasoning Practice from its card. */
  onOpenLogic?: () => void
  /** Reopens Music Practice from its card. */
  onOpenMusic?: () => void
  /** Reopens Instrument Practice from its card. */
  onOpenInstrument?: () => void
  /** Reopens Ear Training from its card. */
  onOpenEar?: () => void
  /** Reopens Latin or Greek practice from its card. */
  onOpenClassical?: (language: ClassicalLanguage) => void
}) {
  const { t } = useTranslation()
  if (msg.role === 'system') {
    return <div className="flex justify-center"><div className="text-xs text-gray-400 bg-white border border-gray-100 rounded-full px-3 py-1 italic">{msg.content}</div></div>
  }
  if (msg.visualAid) {
    return <VisualAidCard aid={msg.visualAid} />
  }
  if (msg.tool) {
    const isCelebration = msg.tool === 'celebrate_discovery'
    const accent: Record<string, string> = {
      request_narration: 'border-l-[3px] border-amber-400 bg-amber-50/70',
      invite_handwriting: 'border-l-[3px] border-purple-400 bg-purple-50/70',
      offer_socratic_hint: 'border-l-[3px] border-navy-300 bg-navy-50/70',
      celebrate_discovery: 'border-l-[3px] border-emerald-400 bg-gradient-to-r from-emerald-50 to-emerald-50/40 shadow-sm shadow-emerald-100',
      connect_to_faith: 'border-l-[3px] border-gold-400 bg-gold-50/70',
      subject_complete: 'border-l-[3px] border-navy-400 bg-navy-50/70 font-medium',
      invite_orators_studio: 'border-l-[3px] border-navy-400 bg-parchment-100/80',
      invite_logic_practice: 'border-l-[3px] border-sage-400 bg-sage-50/70',
      invite_music_practice: 'border-l-[3px] border-sage-400 bg-sage-50/70',
      invite_instrument_practice: 'border-l-[3px] border-sage-400 bg-sage-50/70',
      invite_ear_training: 'border-l-[3px] border-sage-400 bg-sage-50/70',
      invite_classical_practice: 'border-l-[3px] border-sage-400 bg-sage-50/70',
    }
    return (
      <div className={`pl-3 pr-4 py-2.5 rounded-r-xl text-base leading-[var(--bede-line-height,1.625)] text-gray-700 ${isCelebration ? 'animate-celebrate' : 'animate-slide-up'} ${accent[msg.tool] ?? 'border-l-[3px] border-gray-300 bg-gray-50/70'}`}>
        {isCelebration && <Sparkles size={14} className="inline-block mr-1.5 mb-0.5 text-emerald-500" />}
        {renderEmphasis(msg.content)}
        {msg.tool === 'invite_orators_studio' && onOpenOrator && (
          <button
            type="button" onClick={onOpenOrator}
            className="mt-2 block min-h-[44px] rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600"
          >
            {t('oratorsStudio.open')}
          </button>
        )}
        {msg.tool === 'invite_logic_practice' && onOpenLogic && (
          <button
            type="button" onClick={onOpenLogic}
            className="mt-2 block min-h-[44px] rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600"
          >
            {t('logicPractice.open')}
          </button>
        )}
        {msg.tool === 'invite_music_practice' && onOpenMusic && (
          <button
            type="button" onClick={onOpenMusic}
            className="mt-2 block min-h-[44px] rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600"
          >
            {t('musicPractice.open')}
          </button>
        )}
        {msg.tool === 'invite_instrument_practice' && onOpenInstrument && (
          <button
            type="button" onClick={onOpenInstrument}
            className="mt-2 block min-h-[44px] rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600"
          >
            {t('instrumentPractice.open')}
          </button>
        )}
        {msg.tool === 'invite_ear_training' && onOpenEar && (
          <button
            type="button" onClick={onOpenEar}
            className="mt-2 block min-h-[44px] rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600"
          >
            {t('earTraining.open')}
          </button>
        )}
        {msg.tool === 'invite_classical_practice' && onOpenClassical && (
          <button
            type="button"
            onClick={() => onOpenClassical(msg.content.startsWith(GREEK_PRACTICE_CARD_PREFIX) ? 'greek' : 'latin')}
            className="mt-2 block min-h-[44px] rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600"
          >
            {t('classicalPractice.open')}
          </button>
        )}
      </div>
    )
  }
  const isUser = msg.role === 'user'
  return (
    <div className={`flex ${isUser ? 'justify-end' : 'justify-start'} animate-fade-in`}>
      <div className={`max-w-[80%] rounded-2xl px-4 py-3 text-base leading-[var(--bede-line-height,1.625)] ${isUser ? `${bubbleClass} text-white rounded-br-sm` : 'bg-parchment-50 border border-sage-200 text-gray-800 rounded-bl-sm shadow-sm'}`}>
        {!isUser && <div className="text-xs font-semibold text-sage-700 mb-1">Bede</div>}
        {/* white/85 (not a sage tint) so the name stays legible on every bubble color */}
        {isUser && <div className="text-xs font-semibold text-white/85 mb-1">{studentName}</div>}
        <div className="whitespace-pre-wrap">{renderEmphasis(msg.content)}</div>
      </div>
    </div>
  )
}

// A row of 5 clickable stars for the end-of-demo survey below.
function StarRating({ value, onChange, label }: { value: number; onChange: (n: number) => void; label: string }) {
  return (
    <div className="mb-3">
      <p className="text-xs font-semibold text-navy-500 uppercase tracking-wide mb-1">{label}</p>
      <div className="flex gap-1" role="radiogroup" aria-label={label}>
        {[1, 2, 3, 4, 5].map((n) => (
          <button
            key={n}
            type="button"
            role="radio"
            aria-checked={value === n}
            aria-label={`${n} star${n === 1 ? '' : 's'}`}
            onClick={() => onChange(n)}
            className="p-0.5"
          >
            <Star
              size={20}
              // Brand gold, matching FeedbackModal's own stars for the
              // identical rating widget — Tailwind's default amber read as
              // a different, off-brand yellow next to it.
              className={n <= value ? 'fill-gold-400 text-gold-500' : 'text-gray-500'}
            />
          </button>
        ))}
      </div>
    </div>
  )
}

// Values stay in English — sent server-side into the admin-facing feedback
// email body (buildSurveyMessage below), never shown to the child. Only the
// displayed <option> label is localized, via DEMO_FEATURE_KEYS below
// (index-aligned, same pattern as breakActivities.ts's category/index split).
const DEMO_FEATURE_OPTIONS = [
  'Socratic hints & questions',
  'Handwriting / drawing canvas',
  'Voice mode (talk instead of type)',
  'Switching between subjects',
  "Bede's tone & personality",
  'Session summary email',
]
const DEMO_FEATURE_KEYS = [
  'summary.featureSocratic', 'summary.featureHandwriting', 'summary.featureVoice',
  'summary.featureSubjects', 'summary.featureTone', 'summary.featureEmail',
]

// ── End-of-demo diagnostic notes + email capture ─────────────────────────────
//
// Lead-gen mechanic for the demo: at the end of a session, offer to email
// Bede's informal notes on today's demo to a parent-supplied address. The
// address is sent once to the backend and never stored — not here, not
// server-side (see homeschool-api/services/email_service.py) — and these
// notes are never shown to the student in this browser. Capped to one send
// per code (core/demo_code_session.py), which is what keeps this from being
// an open door to spam the operator's own Resend/Claude usage.
function DemoSummaryScreen({ token, config, sessionState, durationMinutes, feedbackEnabled, onDone }: {
  token: string
  config: SessionConfig
  sessionState: { history: ChatMessage[]; subjectsCompleted: Subject[] }
  durationMinutes: number
  feedbackEnabled: boolean
  onDone: () => void
}) {
  const { t } = useTranslation()
  const [email, setEmail] = useState('')
  const [status, setStatus] = useState<'idle' | 'sending' | 'sent' | 'error'>('idle')
  const [errorMsg, setErrorMsg] = useState('')

  // Separate from the "Bede's notes" capture above — this is optional
  // product feedback, not a session summary. contactEmail is deliberately
  // only ever sent if isParentGuardian is checked: a child using the demo
  // is never asked for their own email, only whether an adult wants a
  // follow-up (see ConsentModal.tsx's matching disclosure of this).
  //
  // A short survey rather than one open textarea — overallRating is the
  // only required field and maps straight to FeedbackRequest.rating; the
  // other four structured answers get folded into the free-text `message`
  // sent to the existing beta_close pipeline (see buildSurveyMessage
  // below) rather than growing the backend schema for what's still just
  // one outbound email with nothing persisted server-side.
  const [overallRating, setOverallRating] = useState(0)
  const [teachingRating, setTeachingRating] = useState(0)
  const [easeRating, setEaseRating] = useState(0)
  const [favoriteFeature, setFavoriteFeature] = useState('')
  const [recommendRating, setRecommendRating] = useState(0)
  const [improvementMessage, setImprovementMessage] = useState('')
  const [isParentGuardian, setIsParentGuardian] = useState(false)
  const [followupEmail, setFollowupEmail] = useState('')
  const [improvementStatus, setImprovementStatus] = useState<'idle' | 'sending' | 'sent' | 'error'>('idle')

  const buildSurveyMessage = () => {
    const lines = [
      teachingRating ? `Teaching style (Socratic approach): ${teachingRating}/5` : null,
      easeRating ? `Ease of use: ${easeRating}/5` : null,
      favoriteFeature ? `Most valuable feature: ${favoriteFeature}` : null,
      recommendRating ? `Likelihood to recommend to another family: ${recommendRating}/5` : null,
    ].filter((line): line is string => Boolean(line))
    if (improvementMessage.trim()) {
      lines.push(`\nAnything we should improve:\n${improvementMessage.trim()}`)
    }
    return lines.length ? lines.join('\n') : '(No additional written feedback — see star rating.)'
  }

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault()
    setStatus('sending')
    setErrorMsg('')
    try {
      await emailTrialSummary(token, email, config, sessionState.history, sessionState.subjectsCompleted, durationMinutes)
      setStatus('sent')
    } catch (err) {
      setStatus('error')
      setErrorMsg(
        err instanceof TrialEmailCappedError
          ? err.message
          : err instanceof TrialSessionEndedError
            ? t('summary.sessionEndedCantSend')
            : friendlyErrorMessage(err, t('summary.couldNotSendEmail'), t)
      )
    }
  }

  const handleImprovementSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!overallRating) return
    setImprovementStatus('sending')
    try {
      await submitFeedback(
        token,
        'beta_close',
        buildSurveyMessage(),
        overallRating,
        isParentGuardian ? followupEmail.trim() || undefined : undefined,
      )
      setImprovementStatus('sent')
    } catch {
      setImprovementStatus('error')
    }
  }

  return (
    // Gradient background matches CodeScreen/SessionEndedScreen — this used
    // to be the only end-state screen with a flat fill instead.
    <div className="min-h-screen bg-gradient-to-br from-parchment-100 via-parchment-50 to-gold-100 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl shadow-lg border border-navy-100 w-full max-w-md p-8 max-h-[90vh] overflow-y-auto">
        <div className="text-center mb-6">
          <Sparkles size={32} className="mx-auto mb-3 text-navy-500" />
          <h1 className="text-xl font-display font-bold text-gray-800">{t('summary.thatsAWrap')}</h1>
          <p className="text-sm text-gray-500 mt-1">
            {t('summary.thanksForTrying', { name: config.student_name })}
          </p>
        </div>

        {status === 'sent' ? (
          <div className="flex items-center gap-2 text-sm text-green-700 bg-green-50 border border-green-200 rounded-xl px-4 py-3 mb-6">
            <Check size={18} className="shrink-0" />
            {t('summary.sentTo', { email })}
          </div>
        ) : (
          <form onSubmit={handleSend} className="mb-6">
            <label htmlFor="demo-email" className="flex items-center gap-1.5 text-xs font-semibold text-navy-500 uppercase tracking-wide mb-1.5">
              <Mail size={14} />
              {t('summary.wantNotes')}
            </label>
            <p className="text-xs text-gray-500 mb-2.5">
              {t('summary.notesDisclaimer', { name: config.student_name })}
            </p>
            <div className="flex gap-2">
              <input
                id="demo-email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder={t('summary.emailPlaceholder')}
                className="flex-1 min-w-0 text-sm border border-navy-200 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-navy-400"
              />
              <button
                type="submit"
                disabled={status === 'sending'}
                className="px-4 py-2.5 bg-navy-500 text-white rounded-xl font-semibold text-sm hover:bg-navy-600 transition-colors disabled:opacity-50 shrink-0"
              >
                {status === 'sending' ? <Loader2 size={16} className="animate-spin" /> : t('summary.send')}
              </button>
            </div>
            {status === 'error' && <p className="text-xs text-red-600 mt-2">{errorMsg}</p>}
          </form>
        )}

        {feedbackEnabled && (
        // A gently tinted box, not just a border-top divider — the same
        // "distinct callout" pattern CodeScreen's own privacy notice uses,
        // reused here so two different concerns on one card (session notes
        // vs. the improve-Bede survey) read as two, not one long
        // undifferentiated scroll.
        <div className="bg-parchment-100/50 border border-navy-100 rounded-xl p-4 mb-6">
          {improvementStatus === 'sent' ? (
            <div className="flex items-center gap-2 text-sm text-green-700 bg-green-50 border border-green-200 rounded-xl px-4 py-3">
              <Check size={18} className="shrink-0" />
              {t('summary.thanksHelps')}
            </div>
          ) : (
            <form onSubmit={handleImprovementSubmit}>
              <p className="flex items-center gap-1.5 text-sm font-semibold text-navy-700 mb-3">
                <MessageSquare size={15} />
                {t('summary.helpUsImprove')}
              </p>

              <StarRating value={overallRating} onChange={setOverallRating} label={t('summary.overallRatingLabel')} />
              <StarRating value={teachingRating} onChange={setTeachingRating} label={t('summary.teachingRatingLabel')} />
              <StarRating value={easeRating} onChange={setEaseRating} label={t('summary.easeRatingLabel')} />

              <div className="mb-3">
                <label htmlFor="demo-feature" className="block text-xs font-semibold text-navy-500 uppercase tracking-wide mb-1">
                  {t('summary.whichFeature')} <span className="font-normal normal-case text-gray-400">{t('codeScreen.optional')}</span>
                </label>
                <select
                  id="demo-feature"
                  value={favoriteFeature}
                  onChange={(e) => setFavoriteFeature(e.target.value)}
                  className="w-full text-sm border border-navy-200 rounded-lg px-3 py-2 bg-white cursor-pointer focus:outline-none focus:ring-2 focus:ring-navy-400"
                >
                  <option value="">{t('summary.chooseOne')}</option>
                  {DEMO_FEATURE_OPTIONS.map((opt, i) => (
                    <option key={opt} value={opt}>{t(DEMO_FEATURE_KEYS[i])}</option>
                  ))}
                </select>
              </div>

              <StarRating
                value={recommendRating}
                onChange={setRecommendRating}
                label={t('summary.recommendRatingLabel')}
              />

              <label htmlFor="demo-improvement" className="block text-xs font-semibold text-navy-500 uppercase tracking-wide mb-1">
                {t('summary.anythingToImprove')} <span className="font-normal normal-case text-gray-400">{t('codeScreen.optional')}</span>
              </label>
              <textarea
                id="demo-improvement"
                value={improvementMessage}
                onChange={(e) => setImprovementMessage(e.target.value)}
                rows={2}
                maxLength={2000}
                placeholder={t('summary.improvementPlaceholder')}
                className="w-full text-sm border border-navy-200 rounded-lg px-3 py-2 mb-2.5 resize-none focus:outline-none focus:ring-2 focus:ring-navy-400"
              />
              <label className="flex items-start gap-2 text-xs text-gray-600 mb-2.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={isParentGuardian}
                  onChange={(e) => { setIsParentGuardian(e.target.checked); if (!e.target.checked) setFollowupEmail('') }}
                  className="mt-0.5"
                />
                <span>
                  {t('summary.parentGuardianCheckbox')}
                  <span className="text-gray-400"> {t('summary.neverAskChild')}</span>
                </span>
              </label>
              {isParentGuardian && (
                <input
                  type="email"
                  value={followupEmail}
                  onChange={(e) => setFollowupEmail(e.target.value)}
                  placeholder={t('summary.emailPlaceholder')}
                  className="w-full text-sm border border-navy-200 rounded-lg px-3 py-2 mb-2.5 focus:outline-none focus:ring-2 focus:ring-navy-400"
                />
              )}
              <button
                type="submit"
                disabled={improvementStatus === 'sending' || !overallRating}
                className="w-full py-2.5 bg-navy-500 text-white rounded-xl font-semibold text-sm hover:bg-navy-600 transition-colors disabled:opacity-50"
              >
                {improvementStatus === 'sending' ? <Loader2 size={16} className="animate-spin mx-auto" /> : t('summary.sendFeedback')}
              </button>
              {improvementStatus === 'error' && (
                <p className="text-xs text-red-600 mt-2">{t('summary.couldNotSendFeedback')}</p>
              )}
            </form>
          )}
        </div>
        )}

        <button
          onClick={onDone}
          className="w-full py-3 bg-navy-100 text-navy-700 rounded-xl font-semibold hover:bg-navy-200 transition-colors"
        >
          {t('summary.done')}
        </button>
      </div>
    </div>
  )
}

// ── Sandbox preview — "what a parent's private Ask Bede tool looks like" ────
//
// Reachable from the demo-code session, which already gates the regular
// demo chat the same way this endpoint needs — see
// homeschool-api/routers/sandbox.py's /demo-chat. Direct answers instead of
// Socratic, free topic-switching, and a "custom instructions" box just like
// the real parent-only sandbox — nothing typed here is saved server-side.
interface SandboxMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
}

function DemoSandboxScreen({ token, onBack, onSessionInvalid }: {
  token: string
  onBack: () => void
  onSessionInvalid: () => void
}) {
  const [customInstructions, setCustomInstructions] = useState('')
  const [settingsOpen, setSettingsOpen] = useState(true)
  const [messages, setMessages] = useState<SandboxMessage[]>([])
  const [input, setInput] = useState('')
  const [streaming, setStreaming] = useState(false)
  const [error, setError] = useState('')
  const abortRef = useRef<AbortController | null>(null)

  const handleSend = async () => {
    const text = input.trim()
    if (!text || streaming) return
    setError('')
    const history: ChatMessage[] = messages.map((m) => ({ role: m.role, content: m.content }))
    setMessages((prev) => [
      ...prev,
      { id: `user-${Date.now()}`, role: 'user', content: text },
      { id: `assistant-${Date.now()}`, role: 'assistant', content: '' },
    ])
    setInput('')
    setStreaming(true)
    abortRef.current?.abort()
    abortRef.current = new AbortController()

    try {
      let assembled = ''
      for await (const chunk of streamSandboxDemoChat(token, history, text, customInstructions, abortRef.current.signal)) {
        if (chunk.type === 'text' && chunk.content) {
          assembled += chunk.content
          setMessages((prev) => {
            const next = [...prev]
            next[next.length - 1] = { ...next[next.length - 1], content: assembled }
            return next
          })
        }
      }
    } catch (err) {
      if (err instanceof TrialSessionEndedError) {
        onSessionInvalid()
        return
      }
      setError(friendlyErrorMessage(err, 'Something went wrong'))
      setMessages((prev) => prev.slice(0, -1))
    } finally {
      setStreaming(false)
    }
  }

  return (
    // h-dvh, not h-screen — see ChatScreen's identical fix above for why
    // 100vh gets the mobile browser's collapsing address-bar chrome wrong,
    // pushing this fixed header into the page's own scroll.
    <div className="flex flex-col h-dvh bg-parchment-50">
      {/* pr-14 reserves clearance for TextSizeControl (main.tsx, fixed
          top-3 right-3, 36px) so this header's own trailing content never
          renders underneath it — the collapsed icon-only button still
          covers a real corner of the viewport, not just page content. */}
      <header className="bg-white border-b border-navy-100 shrink-0 pl-4 pr-14 py-3 flex items-center gap-3">
        <button onClick={onBack} className="p-2 rounded-lg text-gray-400 hover:text-gray-600 hover:bg-gray-50 transition-colors" aria-label="Back to the tutoring demo">
          <ArrowLeft size={18} />
        </button>
        <div className="w-8 h-8 rounded-full bg-sage-100 flex items-center justify-center flex-shrink-0">
          <FlaskConical size={16} className="text-sage-600" />
        </div>
        <div className="min-w-0">
          <h1 className="text-base font-display font-bold text-gray-800 leading-tight">Ask Bede: Sandbox Preview</h1>
          <p className="text-xs text-gray-500 leading-tight">
            What a parent sees on their own deployment. Direct answers, not Socratic questions.
          </p>
        </div>
      </header>

      <div className="shrink-0 bg-white border-b border-navy-100">
        <button
          onClick={() => setSettingsOpen((o) => !o)}
          className="w-full flex items-center justify-between px-4 py-2 text-xs font-semibold text-gray-500 hover:bg-gray-50 transition-colors"
        >
          <span>Preview settings</span>
          {settingsOpen ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
        </button>
        {settingsOpen && (
          <div className="px-4 pb-4 max-w-2xl">
            <label className="block text-xs font-medium text-gray-600 mb-1">
              Custom instructions <span className="font-normal text-gray-400">(your own test lesson content, never saved)</span>
            </label>
            <textarea
              value={customInstructions}
              onChange={(e) => setCustomInstructions(e.target.value)}
              placeholder="e.g. Try responding as if teaching a 3rd-grade fractions lesson on equivalent fractions..."
              rows={2}
              className="w-full px-3 py-2 text-sm border border-gray-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-sage-300 resize-none"
            />
          </div>
        )}
      </div>

      <main className="flex-1 overflow-y-auto px-4 py-4">
        <div className="max-w-2xl mx-auto space-y-3">
          {messages.length === 0 && (
            <p className="text-sm text-gray-400 text-center mt-12">
              Ask Bede anything. No need to guess through questions, and you can switch topics freely.
              A real parent gets this on their own private deployment, gated behind their own PIN.
            </p>
          )}
          {messages.map((m, i) => (
            <div key={m.id} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
              <div className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-sm whitespace-pre-wrap ${
                m.role === 'user' ? 'bg-navy-500 text-white' : 'bg-white border border-sage-100 text-gray-800'
              }`}>
                {m.content ? renderEmphasis(m.content) : (streaming && i === messages.length - 1 && (
                  <Loader2 size={14} className="animate-spin text-gray-400" />
                ))}
              </div>
            </div>
          ))}
          {error && (
            <p className="text-xs text-red-600 flex items-center gap-1 justify-center">
              <AlertCircle size={12} /> {error}
            </p>
          )}
        </div>
      </main>

      <div className="shrink-0 border-t border-navy-100 bg-white p-3">
        <div className="max-w-2xl mx-auto flex items-end gap-2">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); handleSend() } }}
            placeholder="Ask Bede anything…"
            rows={1}
            disabled={streaming}
            className="flex-1 px-3 py-2.5 text-sm border border-gray-200 rounded-xl resize-none focus:outline-none focus:ring-2 focus:ring-sage-300 disabled:opacity-50"
          />
          <button
            onClick={handleSend}
            disabled={streaming || !input.trim()}
            className="p-2.5 bg-navy-500 text-white rounded-xl hover:bg-navy-600 transition-colors disabled:opacity-40"
          >
            {streaming ? <Loader2 size={18} className="animate-spin" /> : <Send size={18} />}
          </button>
        </div>
      </div>
    </div>
  )
}

// ── Diagnostic preview (demo-scoped, no separate login) ───────────────────────
//
// Reachable straight from the "Mastery preview" link in the chat header,
// using the exact same demo_code token the session already has — same
// precedent as the "Ask Bede" sandbox link right next to it. Single-session
// only: nothing here survives past this demo code's own lifetime. See
// homeschool-api/routers/diagnostic.py.

export function DiagnosticViewScreen({ token, onBack, onSessionInvalid }: {
  token: string
  onBack: () => void
  onSessionInvalid: () => void
}) {
  const [summary, setSummary] = useState<MasteryProfileSummary | null>(null)
  const [loadError, setLoadError] = useState('')
  const [loading, setLoading] = useState(true)
  const [messages, setMessages] = useState<SandboxMessage[]>([])
  const [input, setInput] = useState('')
  const [streaming, setStreaming] = useState(false)
  const [chatError, setChatError] = useState('')
  // Set alongside loadError/chatError specifically for
  // DiagnosticPreviewQuotaExceededError — drives the "Get in touch" CTA
  // below, which opens FeedbackModal pre-set to the "plans" category so
  // the visitor can actually reach the operator, not just read a message
  // telling them to (see FeedbackModal's initialCategory prop).
  const [quotaExceeded, setQuotaExceeded] = useState(false)
  const [showContactModal, setShowContactModal] = useState(false)
  const abortRef = useRef<AbortController | null>(null)

  const loadSummary = useCallback(async () => {
    setLoading(true)
    setLoadError('')
    try {
      setSummary(await fetchDiagnosticSummary(token))
    } catch (err) {
      if (err instanceof TrialSessionEndedError) {
        onSessionInvalid()
        return
      }
      // Quota exceeded is NOT a session-ended condition — the demo chat
      // itself is still fine, only this preview specifically is capped
      // (see core/diagnostic_preview_quota.py), so this stays on-screen
      // as an inline message rather than routing to the "session ended"
      // screen like TrialSessionEndedError above.
      if (err instanceof DiagnosticPreviewQuotaExceededError) {
        setQuotaExceeded(true)
        setLoadError(err.message)
      } else {
        setLoadError(friendlyErrorMessage(err, 'Could not load the mastery summary'))
      }
    } finally {
      setLoading(false)
    }
  }, [token, onSessionInvalid])

  useEffect(() => { loadSummary() }, [loadSummary])

  const handleSend = async () => {
    const text = input.trim()
    if (!text || streaming) return
    setChatError('')
    const history: ChatMessage[] = messages.map((m) => ({ role: m.role, content: m.content }))
    setMessages((prev) => [
      ...prev,
      { id: `user-${Date.now()}`, role: 'user', content: text },
      { id: `assistant-${Date.now()}`, role: 'assistant', content: '' },
    ])
    setInput('')
    setStreaming(true)
    abortRef.current?.abort()
    abortRef.current = new AbortController()

    try {
      let assembled = ''
      for await (const chunk of streamDiagnosticChat(token, history, text, abortRef.current.signal)) {
        if (chunk.type === 'text' && chunk.content) {
          assembled += chunk.content
          setMessages((prev) => {
            const next = [...prev]
            next[next.length - 1] = { ...next[next.length - 1], content: assembled }
            return next
          })
        }
      }
    } catch (err) {
      if (err instanceof TrialSessionEndedError) {
        onSessionInvalid()
        return
      }
      if (err instanceof DiagnosticPreviewQuotaExceededError) {
        setQuotaExceeded(true)
        setChatError(err.message)
      } else {
        setChatError(friendlyErrorMessage(err, 'Something went wrong'))
      }
      setMessages((prev) => prev.slice(0, -1))
    } finally {
      setStreaming(false)
    }
  }

  return (
    // h-dvh, not h-screen — see ChatScreen's identical fix above for why
    // 100vh gets the mobile browser's collapsing address-bar chrome wrong,
    // pushing this fixed header into the page's own scroll.
    <div className="flex flex-col h-dvh bg-parchment-50">
      {/* pr-14 reserves clearance for TextSizeControl (main.tsx, fixed
          top-3 right-3, 36px) so this header's own trailing content never
          renders underneath it — the collapsed icon-only button still
          covers a real corner of the viewport, not just page content. */}
      <header className="bg-white border-b border-navy-100 shrink-0 pl-4 pr-14 py-3 flex items-center gap-3">
        <button onClick={onBack} className="p-2 rounded-lg text-gray-400 hover:text-gray-600 hover:bg-gray-50 transition-colors" aria-label="Back to the demo">
          <ArrowLeft size={18} />
        </button>
        <div className="w-8 h-8 rounded-full bg-sage-100 flex items-center justify-center flex-shrink-0">
          <GraduationCap size={16} className="text-sage-600" />
        </div>
        <div className="min-w-0 flex-1">
          <h1 className="text-base font-display font-bold text-gray-800 leading-tight">Diagnostic Preview</h1>
          <p className="text-xs text-gray-500 leading-tight">Single-session only. Nothing here is saved.</p>
        </div>
        <button
          onClick={loadSummary}
          disabled={loading}
          className="text-xs text-navy-500 hover:text-navy-700 underline disabled:opacity-40"
        >
          Refresh
        </button>
      </header>

      <main className="flex-1 overflow-y-auto px-4 py-4">
        <div className="max-w-2xl mx-auto space-y-4">
          {loading && (
            <div className="flex justify-center py-8"><Loader2 size={24} className="animate-spin text-navy-400" /></div>
          )}
          {!loading && loadError && (
            <div className="text-center">
              <p className="text-sm text-red-600">{loadError}</p>
              {quotaExceeded && (
                <button
                  onClick={() => setShowContactModal(true)}
                  className="mt-3 inline-flex items-center gap-1.5 px-4 py-2 bg-navy-500 text-white rounded-xl text-sm font-semibold hover:bg-navy-600 transition-colors"
                >
                  <Mail size={14} /> Get in touch
                </button>
              )}
            </div>
          )}
          {!loading && !loadError && !summary && (
            <p className="text-sm text-gray-400 text-center mt-8">
              No mastery data yet. This builds up once some math tutoring happens in this demo session.
              Try again with Refresh once the child has worked through a math question or two.
            </p>
          )}
          {!loading && summary && (
            <section aria-label="Diagnostic assessment" className="space-y-3">
              <div className="bg-white rounded-xl border border-navy-100 p-4 space-y-2">
                <p className="text-[11px] uppercase tracking-wider font-semibold text-amber-700">Assessment overview</p>
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <h2 className="text-base font-display font-bold text-navy-800 break-words">{summary.student_name} — {summary.subject_area}</h2>
                  <span className="text-xs text-gray-600 bg-parchment-100 rounded-lg px-2 py-1">{summary.evidence_count} observation{summary.evidence_count === 1 ? '' : 's'}</span>
                </div>
                <p className="text-sm text-gray-600 leading-relaxed">{summary.calibration || summary.evidence_count < 3
                  ? 'Early evidence only. Skills without direct evidence are not confirmed gaps.'
                  : 'These are estimated learning signals. Review the evidence before making teaching decisions.'}</p>
                <p className="text-xs text-gray-500">Session preview only. Progress across sessions is not recorded here.</p>
              </div>
              <div className="bg-white rounded-xl border border-navy-100 p-4">
                <h3 className="text-sm font-bold text-navy-800 mb-1">Mathematics domains</h3>
                <p className="text-xs text-gray-500 mb-3">Estimated signals, not test scores. Expand a domain to see its estimate.</p>
                <div className="space-y-2">
                  {summary.domains.map((d) => (
                    <details key={d.domain} className="border border-gray-200 rounded-lg px-3 py-2">
                      <summary className="cursor-pointer flex items-center justify-between gap-2 text-sm text-gray-800">
                        <span className="min-w-0">{d.domain}</span>
                        <span className="text-xs text-gray-500 shrink-0">{summary.calibration || summary.evidence_count < 3 ? 'Early signal' : d.level}</span>
                      </summary>
                      <div className="mt-3">
                        <div className="h-1.5 bg-gray-100 rounded-full overflow-hidden" role="img" aria-label={`Estimated domain signal: ${Math.round(d.average_probability * 100)} percent`}>
                          <div className="h-full bg-navy-400" style={{ width: `${Math.round(d.average_probability * 100)}%` }} />
                        </div>
                        <p className="mt-2 text-xs text-gray-500">Model estimate: {Math.round(d.average_probability * 100)}%. Not a verified mastery score.</p>
                      </div>
                    </details>
                  ))}
                </div>
              </div>
              <div className="bg-white rounded-xl border border-navy-100 p-4 space-y-3">
                <h3 className="text-sm font-bold text-navy-800">Instructional review</h3>
                <p className="text-xs text-gray-600">These lists are generated from the current diagnostic estimate. A teacher or parent should confirm them through instruction.</p>
                <details className="border border-gray-200 rounded-lg p-3">
                  <summary className="cursor-pointer text-sm font-semibold text-navy-800">Possible areas to investigate ({summary.gaps.length})</summary>
                  {summary.gaps.length ? (
                    <ul className="mt-3 space-y-2 list-disc pl-5 text-sm text-gray-700">
                      {summary.gaps.map((s, i) => <li key={i}>{s.label}</li>)}
                    </ul>
                  ) : <p className="mt-2 text-sm text-gray-500">No areas suggested yet.</p>}
                </details>
                <details className="border border-gray-200 rounded-lg p-3" open>
                  <summary className="cursor-pointer text-sm font-semibold text-navy-800">Suggested teaching checks ({summary.next_steps.length})</summary>
                  {summary.next_steps.length ? (
                    <ol className="mt-3 space-y-2 list-decimal pl-5 text-sm text-gray-700">
                      {summary.next_steps.slice(0, 5).map((s, i) => <li key={i}>{s.label}</li>)}
                    </ol>
                  ) : <p className="mt-2 text-sm text-gray-500">Continue a short lesson to gather evidence.</p>}
                  {summary.next_steps.length > 5 && <details className="mt-3"><summary className="cursor-pointer text-xs text-navy-600">Show {summary.next_steps.length - 5} more suggestions</summary><ol start={6} className="mt-2 space-y-2 list-decimal pl-5 text-sm text-gray-700">{summary.next_steps.slice(5).map((s, i) => <li key={i}>{s.label}</li>)}</ol></details>}
                </details>
                <p className="text-xs text-gray-500">Suggestions are not assigned automatically. The educator decides what to teach next.</p>
              </div>
            </section>
          )}

          <div className="space-y-3">
            {messages.map((m, i) => (
              <div key={m.id} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                <div className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-sm whitespace-pre-wrap ${
                  m.role === 'user' ? 'bg-navy-500 text-white' : 'bg-white border border-sage-100 text-gray-800'
                }`}>
                  {m.content ? renderEmphasis(m.content) : (streaming && i === messages.length - 1 && (
                    <Loader2 size={14} className="animate-spin text-gray-400" />
                  ))}
                </div>
              </div>
            ))}
            {chatError && (
              <div className="text-center">
                <p className="text-xs text-red-600 flex items-center gap-1 justify-center">
                  <AlertCircle size={12} /> {chatError}
                </p>
                {quotaExceeded && (
                  <button
                    onClick={() => setShowContactModal(true)}
                    className="mt-2 inline-flex items-center gap-1.5 px-4 py-2 bg-navy-500 text-white rounded-xl text-sm font-semibold hover:bg-navy-600 transition-colors"
                  >
                    <Mail size={14} /> Get in touch
                  </button>
                )}
              </div>
            )}
          </div>
        </div>
      </main>

      <div className="shrink-0 border-t border-navy-100 bg-white p-3">
        <div className="max-w-2xl mx-auto flex items-end gap-2">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); handleSend() } }}
            placeholder="Ask about this child's math understanding, or homeschooling in general…"
            rows={1}
            disabled={streaming}
            className="flex-1 px-3 py-2.5 text-sm border border-gray-200 rounded-xl resize-none focus:outline-none focus:ring-2 focus:ring-sage-300 disabled:opacity-50"
          />
          <button
            onClick={handleSend}
            disabled={streaming || !input.trim()}
            className="p-2.5 bg-navy-500 text-white rounded-xl hover:bg-navy-600 transition-colors disabled:opacity-40"
          >
            {streaming ? <Loader2 size={18} className="animate-spin" /> : <Send size={18} />}
          </button>
        </div>
      </div>

      {showContactModal && (
        <FeedbackModal token={token} initialCategory="plans" onClose={() => setShowContactModal(false)} />
      )}
    </div>
  )
}

// ── Demo flow wrapper ─────────────────────────────────────────────────────────
//
// No message cap and no wall-clock timer — a code lasts for its own TTL
// (see core/demo_code_session.py), and there's no single-active-session
// lock, since each code is already unique to whoever generated it.
const FEEDBACK_CATEGORIES: { value: FeedbackCategory; label: string }[] = [
  { value: 'cx', label: 'Overall experience' },
  { value: 'ux', label: 'Usability / interface' },
  { value: 'content_quality', label: "Bede's teaching quality" },
  { value: 'plans', label: 'Interested in plans' },
  { value: 'other', label: 'Something else' },
]

/** Reachable mid-session (not just at the end) since a rough edge is easiest
 *  to describe the moment it happens, not after backtracking through memory
 *  at "Finish demo" time. Routes to the operator's own inbox — see
 *  homeschool-api/routers/feedback.py — never persisted server-side.
 *
 *  initialCategory lets a caller open this pre-set to "plans" (see
 *  DiagnosticViewScreen's "Get in touch" button, shown once the
 *  diagnostic-preview quota is exceeded) — same form, same pipeline, just
 *  a different starting category and tailored copy/required fields so it
 *  reads as a real contact form rather than a beta-feedback survey. */
function FeedbackModal({ token, onClose, initialCategory = 'cx' }: {
  token: string
  onClose: () => void
  initialCategory?: FeedbackCategory
}) {
  const [category, setCategory] = useState<FeedbackCategory>(initialCategory)
  const [rating, setRating] = useState(0)
  const [message, setMessage] = useState('')
  const [contactEmail, setContactEmail] = useState('')
  const [status, setStatus] = useState<'idle' | 'sending' | 'sent' | 'error'>('idle')
  const [errorMsg, setErrorMsg] = useState('')
  const isPlans = category === 'plans'

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setStatus('sending')
    setErrorMsg('')
    try {
      await submitFeedback(token, category, message.trim(), rating || undefined, contactEmail || undefined)
      setStatus('sent')
    } catch (err) {
      setStatus('error')
      setErrorMsg(friendlyErrorMessage(err, 'Could not send this right now.'))
    }
  }

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl shadow-lg border border-navy-100 w-full max-w-sm p-6 relative">
        <button onClick={onClose} className="absolute top-3 right-3 text-gray-400 hover:text-gray-600" aria-label="Close">
          <X size={18} />
        </button>

        {status === 'sent' ? (
          <div className="text-center py-4">
            <Check size={28} className="mx-auto mb-3 text-green-600" />
            <p className="text-sm font-semibold text-gray-800 mb-1">
              {isPlans ? "You're on our radar!" : 'Thank you!'}
            </p>
            <p className="text-xs text-gray-500">
              {isPlans
                ? "We'll follow up soon about the full-featured version and our monthly/annual plans."
                : 'Your feedback was sent. It genuinely helps shape what\'s next.'}
            </p>
            <button onClick={onClose} className="mt-5 w-full py-2.5 bg-navy-100 text-navy-700 rounded-xl font-semibold text-sm hover:bg-navy-200 transition-colors">
              Close
            </button>
          </div>
        ) : (
          <form onSubmit={handleSubmit}>
            <div className="flex items-center gap-1.5 mb-4">
              <MessageSquare size={16} className="text-navy-500" />
              <h2 className="text-sm font-display font-bold text-gray-800">
                {isPlans ? 'Interested in the full version?' : 'Share feedback with the team'}
              </h2>
            </div>

            <label className="block text-xs font-semibold text-navy-500 uppercase tracking-wide mb-1">What's this about?</label>
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value as FeedbackCategory)}
              className="w-full text-sm border border-navy-200 rounded-lg px-3 py-2 bg-white cursor-pointer mb-3 focus:outline-none focus:ring-2 focus:ring-navy-400"
            >
              {FEEDBACK_CATEGORIES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
            </select>

            {!isPlans && (
              <>
                <label className="block text-xs font-semibold text-navy-500 uppercase tracking-wide mb-1">
                  Rating <span className="font-normal normal-case text-gray-400">(optional)</span>
                </label>
                <div className="flex gap-1 mb-3">
                  {[1, 2, 3, 4, 5].map((n) => (
                    <button
                      type="button"
                      key={n}
                      onClick={() => setRating(rating === n ? 0 : n)}
                      aria-label={`${n} star${n > 1 ? 's' : ''}`}
                      className="p-0.5"
                    >
                      <Star size={20} className={n <= rating ? 'fill-gold-400 text-gold-500' : 'text-gray-500'} />
                    </button>
                  ))}
                </div>
              </>
            )}

            <label htmlFor="feedback-message" className="block text-xs font-semibold text-navy-500 uppercase tracking-wide mb-1">
              {isPlans ? 'What would you like to know?' : 'Your feedback'}
            </label>
            <textarea
              id="feedback-message"
              required
              maxLength={2000}
              rows={4}
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              placeholder={isPlans
                ? 'Pricing, timeline, features you need. Anything that helps us follow up well.'
                : "What worked, what didn't, what surprised you."}
              className="w-full text-sm border border-navy-200 rounded-lg px-3 py-2 mb-3 resize-none focus:outline-none focus:ring-2 focus:ring-navy-400"
            />

            <label htmlFor="feedback-email" className="block text-xs font-semibold text-navy-500 uppercase tracking-wide mb-1">
              Email {isPlans
                ? <span className="font-normal normal-case text-gray-400">(so we can follow up)</span>
                : <span className="font-normal normal-case text-gray-400">(optional, only if you want a reply)</span>}
            </label>
            <input
              id="feedback-email"
              type="email"
              required={isPlans}
              value={contactEmail}
              onChange={(e) => setContactEmail(e.target.value)}
              placeholder="you@example.com"
              className="w-full text-sm border border-navy-200 rounded-lg px-3 py-2 mb-4 focus:outline-none focus:ring-2 focus:ring-navy-400"
            />

            {status === 'error' && <p className="text-xs text-red-600 mb-3">{errorMsg}</p>}

            <button
              type="submit"
              disabled={status === 'sending' || !message.trim() || (isPlans && !contactEmail.trim())}
              className="w-full py-2.5 bg-navy-500 text-white rounded-xl font-semibold text-sm hover:bg-navy-600 transition-colors disabled:opacity-50 flex items-center justify-center gap-2"
            >
              {status === 'sending' ? <Loader2 size={16} className="animate-spin" /> : (isPlans ? 'Get in touch' : 'Send feedback')}
            </button>
          </form>
        )}
      </div>
    </div>
  )
}

function DemoFlow({ token, code, onSessionEnded, onLogout, onOpenSandbox, onOpenDiagnostic }: {
  token: string
  code: string
  onSessionEnded: () => void
  onLogout: (reason?: 'paused-idle') => void
  onOpenSandbox: () => void
  onOpenDiagnostic: () => void
}) {
  const { t } = useTranslation()
  const [config, setConfig] = useState<SessionConfig | null>(null)
  const [error, setError] = useState('')
  const [finished, setFinished] = useState(false)
  const [feedbackEnabled, setFeedbackEnabled] = useState(false)
  const [showFeedback, setShowFeedback] = useState(false)
  const sessionStartRef = useRef(Date.now())
  const sessionStateRef = useRef<{ history: ChatMessage[]; subjectsCompleted: Subject[] }>({ history: [], subjectsCompleted: [] })
  // Derived once from sessionStartRef (never recomputed) — matches
  // homeschool-tutor/src/store/sessionStore.ts's "read once at session
  // start" semantics: a session that runs past an hour boundary keeps
  // greeting/prayer-framing itself the way it opened rather than flipping
  // mid-session. See api.ts's deriveTimeOfDay for the actual bucketing.
  const timeOfDay = useMemo(() => deriveTimeOfDay(new Date(sessionStartRef.current)), [])

  useEffect(() => {
    getDemoConfig(token).then(setConfig).catch((err) => setError(friendlyErrorMessage(err, 'Could not start your session')))
    // Checked once so the button never appears only to fail on submit on a
    // deployment where FEEDBACK_EMAIL isn't set.
    isFeedbackEnabled().then(setFeedbackEnabled)
  }, [token])

  const runChat = useCallback(
    (subject: Subject, history: ChatMessage[], childMessage: string, drawingImage: string | null, signal: AbortSignal, previousSubject: Subject | null) =>
      streamTutorChat(token, config!, subject, history, childMessage, drawingImage, signal, timeOfDay, previousSubject),
    [token, config, timeOfDay],
  )

  const handleLogout = (reason?: 'paused-idle') => {
    logout(token) // fire-and-forget — invalidates server-side immediately
    clearChatState(code)
    // The drawing goes at the same moment the conversation does. Logging
    // out is the visitor saying they are finished; leaving their page
    // behind for the next person on a shared device would contradict both
    // that and the chat state cleared on the line above.
    clearCanvasPage(code)
    onLogout(reason)
  }

  if (error) {
    return (
      <div className="min-h-screen bg-parchment-50 flex flex-col items-center justify-center gap-4 p-8 text-center">
        <Lock size={32} className="text-gray-400" />
        <p className="text-gray-700 font-medium">Could not start your session</p>
        <p className="text-sm text-gray-500 max-w-sm">{error}</p>
      </div>
    )
  }
  if (!config) {
    return (
      <div className="min-h-screen bg-parchment-50 flex flex-col items-center justify-center gap-4">
        <Loader2 size={28} className="text-navy-500 animate-spin" />
        <p className="text-sm text-gray-500">Loading your session…</p>
      </div>
    )
  }

  if (finished) {
    const elapsedMinutes = Math.max(1, Math.round((Date.now() - sessionStartRef.current) / 60000))
    return (
      <DemoSummaryScreen
        token={token}
        config={config}
        sessionState={sessionStateRef.current}
        durationMinutes={elapsedMinutes}
        feedbackEnabled={feedbackEnabled}
        onDone={() => handleLogout()}
      />
    )
  }

  return (
    <>
      {showFeedback && <FeedbackModal token={token} onClose={() => setShowFeedback(false)} />}
      <ChatScreen
        displayName={config.student_name}
        grade={config.grade}
        subjects={config.subjects}
        currentUnit={config.current_unit}
        initialParentConfig={{
          subjects: config.subjects, current_unit: config.current_unit ?? undefined,
          lesson_focus: config.lesson_focus ?? undefined, faith_emphasis: config.faith_emphasis ?? undefined,
          faith_tradition: config.faith_tradition ?? undefined, grade8_curriculum: config.grade8_curriculum ?? null,
          upper_curriculum: config.upper_curriculum ?? null,
          companion_mode: config.companion_mode, bible_translation: config.bible_translation,
          curriculum_resources: config.curriculum_resources, character_virtues: config.character_virtues,
          learning_support: config.learning_support,
        }}
        runChat={runChat}
        token={token}
        code={code}
        speakToken={token}
        onSessionInvalid={onSessionEnded}
        onPausedIdle={() => handleLogout('paused-idle')}
        sessionStateRef={sessionStateRef}
        sessionStartedAt={sessionStartRef.current}
        header={
          <>
            <button type="button" data-more-item="" onClick={onOpenSandbox} title={t('header.askBedeTooltip')} className={MORE_ITEM_CLASS}>
              <FlaskConical size={16} aria-hidden="true" /> {t('header.askBede')}
            </button>
            {!['9', '10', '11', '12'].includes(config.grade) && (
              <button type="button" data-more-item="" onClick={onOpenDiagnostic} title={t('header.masteryPreviewTooltip')} className={MORE_ITEM_CLASS}>
                <GraduationCap size={16} aria-hidden="true" /> {t('header.masteryPreview')}
              </button>
            )}
            {feedbackEnabled && (
              <button type="button" data-more-item="" onClick={() => setShowFeedback(true)} title={t('header.feedbackTooltip')} className={MORE_ITEM_CLASS}>
                <MessageSquare size={16} aria-hidden="true" /> {t('header.feedback')}
              </button>
            )}
          </>
        }
        onFinishDemo={() => setFinished(true)}
      />
    </>
  )
}

function SessionEndedScreen({ onRetry }: { onRetry: () => void }) {
  const { t } = useTranslation()
  return (
    <div className="min-h-screen bg-gradient-to-br from-parchment-100 via-parchment-50 to-gold-100 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl shadow-lg border border-navy-100 w-full max-w-sm p-8 text-center">
        <KeyRound size={32} className="text-navy-400 mx-auto mb-3" />
        <h1 className="text-xl font-display font-bold text-gray-800 mb-2">{t('sessionEnded.title')}</h1>
        <p className="text-sm text-gray-500 mb-6">
          {t('sessionEnded.body')}
        </p>
        <button onClick={onRetry} className="w-full py-3 bg-navy-500 text-white rounded-lg font-medium hover:bg-navy-600 transition-colors">
          {t('sessionEnded.generateNewCode')}
        </button>
      </div>
    </div>
  )
}

// ── Top-level app ──────────────────────────────────────────────────────────────

type Mode =
  | { kind: 'code-setup'; notice?: 'paused-idle' }
  | { kind: 'code-chat'; token: string; code: string }
  | { kind: 'code-sandbox'; token: string; code: string }
  | { kind: 'diagnostic-view'; token: string; code: string }
  | { kind: 'session-ended' }

export default function App() {
  const betaClosed = usePublicDemoClosed()
  // Resumes a code-chat session straight away if one survived in
  // sessionStorage (see "Session persistence" above) — a reload from a
  // backgrounded-tab app-switch lands back in the conversation instead of
  // at "Generate my code." A stale/invalid token restored this way still
  // fails safely: the first request it makes (getDemoConfig inside
  // DemoFlow) 401s exactly like any other expired token would, routing to
  // the normal "session ended" screen rather than anything silently broken.
  const [mode, setMode] = useState<Mode>(() => {
    const stored = loadStoredAuth()
    return stored ? { kind: 'code-chat', token: stored.token, code: stored.code } : { kind: 'code-setup' }
  })

  useEffect(() => {
    if (betaClosed) clearStoredAuth()
  }, [betaClosed])

  if (betaClosed) {
    return (
      <main className="min-h-screen bg-parchment-50 flex items-center justify-center p-6">
        <section className="min-w-0 w-full max-w-lg rounded-2xl border border-navy-100 bg-white p-6 text-center shadow-lg [overflow-wrap:anywhere] sm:p-8">
          <h1 className="font-display text-3xl font-bold text-navy-800">The demo beta has ended</h1>
          <p className="mt-4 text-navy-700">The public demo closed December 31, 2026, at 11:59 p.m. Central Time.</p>
          <p className="mt-3 text-navy-700">Onboarding requests are open.</p>
          <a href="/inquire/" className="mt-6 inline-block max-w-full rounded-lg bg-gold-400 px-6 py-3 font-bold text-navy-900">Request onboarding</a>
          <p className="mt-5 break-words"><a href="mailto:info@agnusdei.ai" className="text-navy-800 underline">info@agnusdei.ai</a></p>
        </section>
      </main>
    )
  }

  switch (mode.kind) {
    case 'code-setup':
      return <CodeScreen notice={mode.notice} onLoggedIn={(token, code) => { saveStoredAuth(token, code); setMode({ kind: 'code-chat', token, code }) }} />

    case 'code-chat':
      return (
        <DemoFlow
          token={mode.token}
          code={mode.code}
          onSessionEnded={() => { clearStoredAuth(); setMode({ kind: 'session-ended' }) }}
          onLogout={(reason) => { clearStoredAuth(); setMode({ kind: 'code-setup', notice: reason }) }}
          onOpenSandbox={() => setMode({ kind: 'code-sandbox', token: mode.token, code: mode.code })}
          onOpenDiagnostic={() => setMode({ kind: 'diagnostic-view', token: mode.token, code: mode.code })}
        />
      )

    case 'code-sandbox':
      return (
        <DemoSandboxScreen
          token={mode.token}
          onBack={() => setMode({ kind: 'code-chat', token: mode.token, code: mode.code })}
          onSessionInvalid={() => { clearStoredAuth(); setMode({ kind: 'session-ended' }) }}
        />
      )

    case 'diagnostic-view':
      return (
        <DiagnosticViewScreen
          token={mode.token}
          onBack={() => setMode({ kind: 'code-chat', token: mode.token, code: mode.code })}
          onSessionInvalid={() => { clearStoredAuth(); setMode({ kind: 'session-ended' }) }}
        />
      )

    case 'session-ended':
      return <SessionEndedScreen onRetry={() => { clearStoredAuth(); setMode({ kind: 'code-setup' }) }} />
  }
}
