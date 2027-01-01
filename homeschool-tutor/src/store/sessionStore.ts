import { create } from 'zustand'
import { persist, createJSONStorage } from 'zustand/middleware'
import type { SessionConfig, Subject, ChatMessage, VisualAidData, TodayPlan } from '../types'
import { SUBJECTS } from '../types'
import i18n from '../i18n'
import { displayNameOf } from '../utils/displayName'
import { clearAllCanvasPages } from '../utils/canvasPersistence'
import { clearAllDrafts, fingerprint } from '../utils/chatDraft'
import { effectiveSessionCap } from '../utils/gradeTimer'
import { planFor } from '../utils/todayPlan'
import { clearSpeechCache } from '../utils/speechCache'
import { signOutOnServer } from '../services/openSessions'

interface DisplayMessage {
  id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  tool?: string
  visualAid?: VisualAidData
  /** invite_essay_studio only: the question Bede set and the exercise it
   *  suggested, carried on the tool chunk (never parsed from the card text). */
  essay?: EssayInvitation
  timestamp: Date
  /** Said in a faith subject: never saved and never sent for a summary. */
  private?: boolean
}

/** What a child prays about is not kept (the server's
 *  services/devotional_privacy.py applies the same rule). */
export const PRIVATE_SUBJECTS: ReadonlySet<Subject> = new Set<Subject>(['morning_time', 'scripture', 'saints'])

const mark = (subject: Subject) => (PRIVATE_SUBJECTS.has(subject) ? { private: true } : {})

export interface EssayInvitation {
  prompt: string
  exercise: string | null
}

export type TimeOfDay = 'morning' | 'afternoon' | 'evening'

// Bede has no built-in sense of wall-clock time — this is the only source
// of it, read once from the device's own clock at login. 9am-11:59am =
// morning (Morning Time + its opening prayer), 12pm-4:59pm = afternoon,
// 5pm-11:59pm = evening (its own prayer intro, framed as the day closing
// rather than opening) — see ai_service.py's _time_of_day_note.
export function deriveTimeOfDay(date: Date): TimeOfDay {
  const hour = date.getHours()
  if (hour < 12) return 'morning'
  if (hour < 17) return 'afternoon'
  return 'evening'
}

// The device clock's hour (0-23), read once at session start beside
// deriveTimeOfDay. Only a family that named a Catholic tradition has it
// used, to tell the traditional Angelus hours (about 6, 12 and 18) from the
// three coarse buckets (the backend's services/devotions_catalog.py).
export function deriveLocalHour(date: Date): number {
  return date.getHours()
}

// The subject the child was on immediately before the current one, sent with
// each chat turn as previous_subject so Bede marks a change of subject
// instead of greeting the child again (see the backend's
// _subject_transition_note). Subjects only change through nextSubject(),
// which appends the outgoing subject to subjectsCompleted, so the last
// entry is the previous subject. endSession() also appends the CURRENT
// subject, which is skipped so a finished day never names itself.
export function previousSubjectOf(state: {
  subjectsCompleted: Subject[]
  currentSubject: Subject
}): Subject | null {
  for (let i = state.subjectsCompleted.length - 1; i >= 0; i--) {
    const s = state.subjectsCompleted[i]
    if (s !== state.currentSubject) return s
  }
  return null
}

// The device's own local calendar date (YYYY-MM-DD), sent alongside
// timeOfDay so the backend's weekly poetry/prayer rotation
// (services/poetry_catalog.py, services/prayer_catalog.py) picks the
// week the CHILD's calendar is on, not the server's — otherwise a
// server running in a different timezone (typically UTC) could show a
// different week's poem near a Sunday/Monday boundary in the child's
// own timezone. getFullYear/getMonth/getDate (not toISOString, which
// converts to UTC first) — the same local-vs-UTC distinction
// deriveTimeOfDay above depends on.
export function deriveLocalDate(date: Date): string {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

/** How long Bede thinks before each reply, as the learner chose it for this
 *  sitting (models/schemas.py's TutorRequest.reply_depth). Never above medium
 *  on the server; never persisted, so each sitting starts on Automatic. */
export type ReplyDepth = 'auto' | 'quicker' | 'deeper'

/** Where a child was in a today plan, so a reload or an automatic sign-out
 *  doesn't start the day over. No chat, and a fingerprint instead of a name. */
export interface SavedPlace {
  date: string
  student: string
  sessionId: string
  startedAt: number
  itemSpentMs: number
  currentSubject: Subject
  completed: Subject[]
  timeOfDay: TimeOfDay | null
  localHour: number | null
}

/** LessonFocusClock's saved reading for a today session. */
export const TODAY_CLOCK_KEY = 'bede-today-clock'

/** Only a session running a today plan has a place to save. */
function placeOf(s: SessionState): SavedPlace | null {
  if (!s.sessionConfig?.usual_subjects || !s.sessionId || !s.sessionStartedAt || !s.localDate) return null
  return {
    date: s.localDate,
    student: fingerprint(s.sessionConfig.student_name),
    sessionId: s.sessionId,
    startedAt: s.sessionStartedAt.getTime(),
    itemSpentMs: s.itemSpentMs,
    currentSubject: s.currentSubject,
    completed: s.subjectsCompleted,
    timeOfDay: s.timeOfDay,
    localHour: s.localHour,
  }
}

interface SessionState {
  // Auth
  token: string | null
  role: 'parent' | 'child' | 'educator' | null
  // Chosen at the login screen itself (Login.tsx's English/Español toggle),
  // per-login rather than per-student — see docs/LOCALIZATION.md. Persisted
  // so a page refresh mid-session doesn't silently fall back to English;
  // reset to null on logout so the next login starts from the toggle's own
  // default again, not whatever the last person picked.
  locale: string | null
  setAuth: (token: string, role: 'parent' | 'child' | 'educator', locale?: string) => void
  /** `forgetPlace` only where a person ends the day; an automatic sign-out
   *  keeps the child's place in today's plan. `idle`: nobody touched this tab,
   *  so another tab using the same sign-in keeps it. */
  logout: (opts?: { forgetPlace?: boolean; idle?: boolean }) => void

  // Today's plan (utils/todayPlan.ts).
  savedPlace: SavedPlace | null
  /** Active time spent on the current item of today's plan. */
  itemSpentMs: number
  addItemTime: (ms: number) => void
  /** Show the day's list once when a lesson starts. Never persisted. */
  showPlanOnStart: boolean
  clearShowPlanOnStart: () => void
  /** Takes a newly read plan without changing the current subject. */
  applyFetchedToday: (today: TodayPlan | null) => void

  // Pod — all students configured for today's session (parent's device)
  podStudents: SessionConfig[]
  setPodStudents: (configs: SessionConfig[]) => void

  // Session configuration for the currently active student
  sessionConfig: SessionConfig | null
  setSessionConfig: (config: SessionConfig) => void

  // Active tutoring state
  currentSubjectIndex: number
  currentSubject: Subject
  // Index into displayMessages where the current subject's messages begin.
  // getApiMessages(displayMessages, subjectStart) gives the current-subject context
  // sent to the API; cleared implicitly on each subject transition.
  subjectStart: number
  displayMessages: DisplayMessage[]
  isStreaming: boolean
  // Bede speaking aloud, or the mic capturing/transcribing. Lives in the
  // store only so AppShell — which sits above the router and cannot see
  // SocraticChat's local state — can tell "listening to a passage" apart
  // from "abandoned tab" when deciding whether to log the session out.
  // See utils/idleTimeout.ts.
  voiceActive: boolean
  // The child asked Bede to pause (SocraticChat's Pause button or a spoken
  // "wait"). Lives in the store only so AppShell can let a paused CHILD
  // lesson go to sleep instead of signing out at the idle limit
  // (utils/idleTimeout.ts). Never persisted: a reload starts unpaused.
  lessonPaused: boolean
  // Identifies this sitting for the duration of the session. Only used
  // when the deployment keeps no mastery profile between sessions, where
  // it keys the in-memory estimate — see the backend's
  // services/diagnostic_session.py for why the key must be the session
  // rather than the student. Deliberately NOT in `partialize` below: a
  // reload starts a new session, and a new session should start from a
  // fresh estimate rather than resurrecting the old one.
  sessionId: string | null
  sessionStartedAt: Date | null
  subjectStartedAt: Date | null
  subjectsCompleted: Subject[]
  // Derived once from the device clock when the session starts (see
  // deriveTimeOfDay) and sent to the API on every chat turn so Bede's
  // greeting and opening/closing prayer match the child's actual local
  // time of day, not just subject order.
  timeOfDay: TimeOfDay | null
  // The hour behind timeOfDay, derived once with it (see deriveLocalHour).
  localHour: number | null
  // Derived once alongside timeOfDay (see deriveLocalDate) and sent to
  // the API so the weekly poetry/prayer rotation uses the child's own
  // calendar date, not the server's.
  localDate: string | null

  // Actions
  startSession: (opts?: { resume?: boolean }) => void
  startAssistantStream: () => void
  addUserMessage: (content: string) => void
  appendAssistantChunk: (content: string) => void
  addToolMessage: (tool: string, content: string, essay?: EssayInvitation) => void
  addVisualAidMessage: (visualAid: VisualAidData) => void
  finalizeAssistantMessage: () => void
  /** Ends the current subject. `target` (from Bede's suggest_next_subject)
   *  moves to that subject when it is in today's plan; otherwise the next
   *  subject in order not yet done. */
  nextSubject: (target?: Subject) => void
  endSession: () => void
  setStreaming: (v: boolean) => void
  setVoiceActive: (v: boolean) => void
  setLessonPausedFlag: (v: boolean) => void
  // The Essay Studio draft open over the lesson, if any. Set from the
  // header's Essay Studio button or Bede's card; never persisted.
  essayDraftId: string | null
  setEssayDraftId: (id: string | null) => void
  // The learner's "Answer faster" / "Let Bede choose" / "Think longer" for
  // this sitting. Reset at sign-in, sign-out and a new session; never persisted.
  replyDepth: ReplyDepth
  setReplyDepth: (depth: ReplyDepth) => void
  // Orator's Studio open over the lesson. Set from the header's button or
  // Bede's card; never persisted.
  oratorsStudioOpen: boolean
  setOratorsStudioOpen: (open: boolean) => void
}

let msgIdCounter = 0
const nextId = () => `msg-${++msgIdCounter}`

/** Opaque per-sitting identifier. getRandomValues works on secure and plain-HTTP
 *  LAN origins; unlike Math.random it is cryptographically strong. Never
 *  silently downgrade to an insecure source if Web Crypto is unavailable. */
const newSessionId = (): string => {
  const secureCrypto: Crypto | undefined = typeof crypto === 'undefined' ? undefined : crypto
  if (!secureCrypto || typeof secureCrypto.getRandomValues !== 'function') {
    throw new Error('Secure randomness is required for a tutoring session')
  }
  if (typeof secureCrypto.randomUUID === 'function') return secureCrypto.randomUUID()
  const bytes = secureCrypto.getRandomValues(new Uint8Array(16))
  return `sess-${Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')}`
}

/**
 * Derive API-format ChatMessage[] from a displayMessages slice. Excludes
 * system messages, the streaming placeholder, and any turn left with no
 * text at all once the mapping below runs.
 *
 * Tool-card and visual-aid messages are NOT dropped (real bug this fixes):
 * doing so used to erase Bede's own memory of anything it did outside
 * typed prose — a turn where it only called show_visual_aid, with no other
 * text, looked to Bede like it had said nothing at all last turn. In Art &
 * Music this meant a child saying "I see the picture" right after Bede
 * showed one read, from Bede's side, as an unprompted remark following its
 * own silence — the natural conclusion being "my last attempt didn't
 * work," so it would show the very same image again. Tool-card content is
 * already real natural-language text Bede said to the child, so it's
 * folded back in as ordinary assistant text here; visual aids have no
 * natural text of their own, so they get a short synthesized description
 * instead of the blank string they used to leave behind.
 *
 * @param msgs  - full displayMessages array
 * @param from  - start index (defaults to 0 = full session)
 */
export function getApiMessages(msgs: DisplayMessage[], from = 0): ChatMessage[] {
  return msgs
    .slice(from)
    .filter((m) => (m.role === 'user' || m.role === 'assistant') && m.id !== 'streaming-response')
    .map((m): ChatMessage | null => {
      if (m.visualAid) {
        return {
          role: m.role as 'user' | 'assistant',
          content: `[Showed a picture: "${m.visualAid.title}" by ${m.visualAid.creator} (${m.visualAid.year})]`,
        }
      }
      if (!m.content.trim()) return null
      return { role: m.role as 'user' | 'assistant', content: m.content }
    })
    .filter((m): m is ChatMessage => m !== null)
}

/**
 * What a summary is written from: no faith subjects, and no message Bede has
 * not answered. A lost reply (an error card, or a session that ended first)
 * may have been the safety check's, and the server knows a match by it.
 */
export function getSummaryMessages(msgs: DisplayMessage[]): ChatMessage[] {
  const said = msgs.filter((m) => !m.private && m.id !== 'streaming-response')
  return getApiMessages(said.filter((m, i) => {
    if (m.role !== 'user') return true
    for (const next of said.slice(i + 1)) {
      if (next.role === 'user') return false
      if (next.role === 'assistant' && next.tool !== 'error') return true
    }
    return false
  }))
}

/**
 * Where nextSubject() goes. A subject Bede named (the child asked for it)
 * wins when it is in today's plan and is neither the current subject nor
 * already done. Otherwise the next subject in order that is not done yet,
 * so a jump ahead never makes the subjects it passed over unreachable.
 * Returns an index past the end when nothing is left.
 */
export function nextSubjectIndex(
  subjects: readonly Subject[], current: number, completed: readonly Subject[], target?: Subject,
): number {
  const open = (i: number) => i !== current && !completed.includes(subjects[i])
  if (target) {
    const i = subjects.indexOf(target)
    if (i >= 0 && open(i)) return i
  }
  for (let i = current + 1; i < subjects.length; i++) if (open(i)) return i
  for (let i = 0; i < current; i++) if (open(i)) return i
  return subjects.length
}

export const useSessionStore = create<SessionState>()(
  persist(
    (set, get) => ({
  token: null,
  role: null,
  locale: null,
  setAuth: (token, role, locale) => {
    // A sign-in this one replaces is over, so the server is told.
    const replaced = get().token
    if (replaced && replaced !== token) void signOutOnServer(replaced)
    set({ token, role, locale: locale ?? null })
  },
  logout: (opts) => {
    const ending = get().token
    if (ending) void signOutOnServer(ending, opts?.idle === true)
    const forgetPlace = opts?.forgetPlace === true
    // Read before the fields below are cleared.
    const savedPlace = forgetPlace ? null
      : get().sessionStartedAt ? placeOf(get()) : get().savedPlace
    if (forgetPlace) {
      try { sessionStorage.removeItem(TODAY_CLOCK_KEY) } catch { /* nothing kept */ }
    }
    // A child's unsent words must not wait in the box for whoever signs in
    // next on a shared tablet (utils/chatDraft.ts).
    clearAllDrafts()
    clearAllCanvasPages()
    // Lines Bede spoke are kept in memory for the session only (utils/speechCache.ts).
    clearSpeechCache()
    set({
      token: null,
      role: null,
      locale: null,
      sessionConfig: null,
      podStudents: [],
      displayMessages: [],
      // A turn cut off by the logout no longer clears this itself (it may not
      // write into a session that is not its own), so the store does.
      isStreaming: false,
      subjectStart: 0,
      sessionId: null,
      sessionStartedAt: null,
      subjectStartedAt: null,
      currentSubjectIndex: 0,
      subjectsCompleted: [],
      timeOfDay: null,
      localHour: null,
      localDate: null,
      essayDraftId: null,
      replyDepth: 'auto',
      oratorsStudioOpen: false,
      lessonPaused: false,
      savedPlace,
      itemSpentMs: 0,
      showPlanOnStart: false,
    })
  },

  savedPlace: null,
  itemSpentMs: 0,
  addItemTime: (ms) => set((s) => ({ itemSpentMs: s.itemSpentMs + Math.max(0, ms) })),
  showPlanOnStart: false,
  clearShowPlanOnStart: () => set({ showPlanOnStart: false }),
  applyFetchedToday: (today) => {
    const { sessionConfig: config, currentSubject, localDate } = get()
    if (!config || config.focused_lesson) return
    if (JSON.stringify(config.today ?? null) === JSON.stringify(today)) return
    const next = planFor({ ...config, today }, localDate ?? deriveLocalDate(new Date()))
    // The subject never changes under a child; -1 when today no longer has it,
    // and nextSubjectIndex then takes the first one still open.
    set({ sessionConfig: next, currentSubjectIndex: next.subjects.indexOf(currentSubject) })
  },

  podStudents: [],
  setPodStudents: (configs) => set({ podStudents: configs }),

  sessionConfig: null,
  setSessionConfig: (config) => set({ sessionConfig: planFor(config, get().localDate ?? deriveLocalDate(new Date())) }),

  currentSubjectIndex: 0,
  currentSubject: 'morning_time',
  subjectStart: 0,
  displayMessages: [],
  isStreaming: false,
  voiceActive: false,
  lessonPaused: false,
  essayDraftId: null,
  replyDepth: 'auto',
  oratorsStudioOpen: false,
  sessionId: null,
  sessionStartedAt: null,
  subjectStartedAt: null,
  subjectsCompleted: [],
  timeOfDay: null,
  localHour: null,
  localDate: null,

  startSession: (opts) => {
    const stored = get().sessionConfig
    if (!stored) return
    const now = new Date()
    const localDate = deriveLocalDate(now)
    const config = planFor(stored, localDate)
    const applied = !!config.usual_subjects
    const firstSubject = config.subjects[0] ?? 'morning_time'
    const place = get().savedPlace
    const restore = opts?.resume && applied && place
      && place.date === localDate
      && place.student === fingerprint(config.student_name)
      && now.getTime() - place.startedAt < effectiveSessionCap(config.session_cap_minutes) * 60_000
      ? place : null
    // A saved subject that is finished, or that today no longer has, gives way
    // to the first one still open.
    const completed = restore?.completed ?? []
    const stillOpen = (s: Subject) => config.subjects.includes(s) && !completed.includes(s)
    const open = config.subjects.find(stillOpen)
    const current: Subject = !restore ? firstSubject
      : stillOpen(restore.currentSubject) ? restore.currentSubject
        : open ?? (config.subjects.includes(restore.currentSubject)
          ? restore.currentSubject : config.subjects[config.subjects.length - 1])
    const welcomeMsg: DisplayMessage = {
      id: nextId(),
      role: 'system',
      content: restore
        ? i18n.t(open ? 'today.welcomeBack' : 'today.welcomeBackDone', {
          name: displayNameOf(config),
          subject: i18n.t(`subjects.${current}`),
          interpolation: { escapeValue: false },
        })
        : `Welcome, ${displayNameOf(config)}! Today we begin with ${
          SUBJECTS.find((s) => s.id === firstSubject)?.label ?? firstSubject
        }. Bede is ready to learn with you. 🌿`,
      timestamp: now,
    }
    set({
      sessionConfig: config,
      sessionId: restore ? restore.sessionId : newSessionId(),
      sessionStartedAt: restore ? new Date(restore.startedAt) : now,
      subjectStartedAt: now,
      timeOfDay: restore ? restore.timeOfDay : deriveTimeOfDay(now),
      localHour: restore ? restore.localHour : deriveLocalHour(now),
      localDate,
      currentSubjectIndex: restore ? config.subjects.indexOf(current) : 0,
      currentSubject: current,
      displayMessages: [welcomeMsg],
      isStreaming: false,
      subjectStart: 1, // API history starts after the welcome system message
      subjectsCompleted: restore ? restore.completed : [],
      itemSpentMs: restore ? restore.itemSpentMs : 0,
      showPlanOnStart: applied && !restore,
      essayDraftId: null,
      replyDepth: 'auto',
      oratorsStudioOpen: false,
      lessonPaused: false,
    })
  },

  startAssistantStream: () =>
    set((s) => ({
      isStreaming: true,
      displayMessages: [
        ...s.displayMessages,
        { id: 'streaming-response', role: 'assistant' as const, content: '', timestamp: new Date(), ...mark(s.currentSubject) },
      ],
    })),

  addUserMessage: (content) => {
    set((s) => ({
      displayMessages: [
        ...s.displayMessages,
        { id: nextId(), role: 'user', content, timestamp: new Date(), ...mark(s.currentSubject) },
        // Reserve streaming slot immediately so the UI shows the thinking indicator
        { id: 'streaming-response', role: 'assistant', content: '', timestamp: new Date(), ...mark(s.currentSubject) },
      ],
      isStreaming: true,
    }))
  },

  appendAssistantChunk: (content) => {
    set((s) => ({
      displayMessages: s.displayMessages.map((m) =>
        m.id === 'streaming-response'
          ? { ...m, content: m.content + content }
          : m,
      ),
    }))
  },

  addToolMessage: (tool, content, essay) => {
    set((s) => ({
      displayMessages: [
        ...s.displayMessages.filter((m) => m.id !== 'streaming-response'),
        // Preserve any text already streamed before the tool call
        ...s.displayMessages
          .filter((m) => m.id === 'streaming-response' && m.content)
          .map((m) => ({ ...m, id: nextId() })),
        { id: nextId(), role: 'assistant' as const, content, tool, ...(essay ? { essay } : {}), timestamp: new Date(), ...mark(s.currentSubject) },
        // Reopen streaming slot for any text that follows the tool call
        { id: 'streaming-response', role: 'assistant' as const, content: '', timestamp: new Date(), ...mark(s.currentSubject) },
      ],
    }))
  },

  addVisualAidMessage: (visualAid) => {
    set((s) => ({
      displayMessages: [
        ...s.displayMessages.filter((m) => m.id !== 'streaming-response'),
        ...s.displayMessages
          .filter((m) => m.id === 'streaming-response' && m.content)
          .map((m) => ({ ...m, id: nextId() })),
        { id: nextId(), role: 'assistant' as const, content: '', visualAid, timestamp: new Date(), ...mark(s.currentSubject) },
        { id: 'streaming-response', role: 'assistant' as const, content: '', timestamp: new Date(), ...mark(s.currentSubject) },
      ],
    }))
  },

  finalizeAssistantMessage: () => {
    set((s) => {
      const streamingMsg = s.displayMessages.find((m) => m.id === 'streaming-response')
      const fullContent = streamingMsg?.content ?? ''
      const withoutSlot = s.displayMessages.filter((m) => m.id !== 'streaming-response')
      const display = fullContent
        ? [
            ...withoutSlot,
            {
              id: nextId(),
              role: 'assistant' as const,
              content: fullContent,
              timestamp: new Date(),
              ...(streamingMsg?.private ? { private: true } : {}),
            },
          ]
        : withoutSlot

      return { displayMessages: display, isStreaming: false }
    })
  },

  nextSubject: (target) => {
    const { currentSubjectIndex, sessionConfig, currentSubject, subjectsCompleted } = get()
    if (!sessionConfig) return
    // Every subject already marked complete — nothing left to transition
    // to. A second call here (e.g. Bede calling suggest_next_subject again
    // after the day is already wrapped up) must be a no-op, not another
    // "All subjects complete!" system message stacking up.
    if (subjectsCompleted.includes(currentSubject) && sessionConfig.subjects.every((s) => subjectsCompleted.includes(s))) return
    const nextIndex = nextSubjectIndex(sessionConfig.subjects, currentSubjectIndex, subjectsCompleted, target)
    const nextSubj = sessionConfig.subjects[nextIndex]
    set((s) => {
      const transitionMsg: DisplayMessage = {
        id: nextId(),
        role: 'system',
        content: nextSubj
          // In the reader's language: this line used to be English in a
          // Spanish lesson, beside the localized subject picker.
          ? i18n.t('chat.movingToSubject', {
            subject: i18n.t(`subjects.${nextSubj}`, { defaultValue: SUBJECTS.find((sub) => sub.id === nextSubj)?.label ?? nextSubj }),
          })
          : i18n.t('chat.allSubjectsComplete'),
        timestamp: new Date(),
      }
      return {
        currentSubjectIndex: nextIndex,
        currentSubject: nextSubj ?? currentSubject,
        itemSpentMs: 0,
        subjectsCompleted: [...s.subjectsCompleted, currentSubject],
        subjectStartedAt: nextSubj ? new Date() : s.subjectStartedAt,
        // Real bug this fixes (scripts/bugcatcher.mts's S4 scenario): once
        // there's no next subject, there's no new context to start fresh —
        // this must NOT jump past the transition message, or any further
        // chat (a child who keeps talking after finishing the day) gets
        // sliced down to a completely empty history on the very next turn.
        subjectStart: nextSubj ? s.displayMessages.length + 1 : s.subjectStart,
        displayMessages: [...s.displayMessages, transitionMsg],
      }
    })
  },

  endSession: () => {
    const { currentSubject } = get()
    set((s) => ({
      subjectsCompleted: s.subjectsCompleted.includes(currentSubject)
        ? s.subjectsCompleted
        : [...s.subjectsCompleted, currentSubject],
    }))
  },

      setStreaming: (v) => set({ isStreaming: v }),
      setVoiceActive: (v) => set({ voiceActive: v }),
      setLessonPausedFlag: (v) => set({ lessonPaused: v }),
      setEssayDraftId: (id) => set({ essayDraftId: id }),
      setReplyDepth: (depth) => set({ replyDepth: depth }),
      setOratorsStudioOpen: (open) => set({ oratorsStudioOpen: open }),
    }),
    {
      name: 'agnus-dei-session',
      storage: createJSONStorage(() => sessionStorage),
      // Only persist auth + config — never chat history or streaming state
      partialize: (s) => ({
        token: s.token,
        role: s.role,
        locale: s.locale,
        sessionConfig: s.sessionConfig,
        podStudents: s.podStudents,
        savedPlace: s.sessionStartedAt ? placeOf(s) : s.savedPlace,
      }),
    }
  )
)
