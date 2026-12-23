import type { DiagramSpec } from './Diagram'
import type { ClassicalAnswerResult, ClassicalLanguage, ClassicalLesson, ClassicalPracticeTransport } from './classicalPracticeTypes'
import type { LogicAnswerResult, LogicLesson, LogicPracticeTransport } from './logicPracticeTypes'
import type { MusicAnswerResult, MusicLesson, MusicPracticeTransport } from './musicPracticeTypes'
import type { InstrumentAnswerResult, InstrumentLesson, InstrumentPracticeTransport } from './instrumentPracticeTypes'
import type { EarAnswerResult, EarLesson, EarTrainingTransport } from './earTrainingTypes'
// Client for the demo — talks to a real homeschool-api backend instead of
// Anthropic directly, so the operator's key never reaches the browser. This
// is the ONLY safe way to do it: a purely static site cannot hide a secret
// from its own devtools, no matter how it's encoded, since the browser would
// have to hold the plaintext key to use it directly — that's why the old
// "bring your own key" path was removed. The shared-PIN trial tier was later
// removed too (single-active-session collisions under concurrent visitors);
// the self-service one-time code below is the sole entry point now.

import { logDebug } from './debugBus'
import { currentVoiceRate } from './useVoiceSpeed'
import { audioSecondsOf, governor, speechCache, speechCacheKey } from './speechCache'
import { isNetworkFailure, StreamTruncatedError } from './networkFailure'
import type { MathLesson, MathPracticeAnswer, MathPracticeTransport } from './k2MathTypes'
import type { PhonicsAnswerResult, PhonicsLesson, PhonicsPracticeTransport } from './k2PhonicsTypes'
import type { MapAnswerResult, MapLesson, MapPracticeTransport } from './mapPracticeTypes'
import type {
  Comparison, OratorTransport, OwnFileResult, OwnPassageResult, StudioPassage, StudioStatus,
} from './oratorsStudioTypes'

export type GradeStage = 'K-2' | '3-5' | '6-8'

export const SUBJECTS = [
  'morning_time', 'living_books', 'mathematics', 'nature_study', 'history',
  'language_arts', 'science', 'art_music', 'saints', 'scripture', 'latin', 'greek', 'logic', 'free_study',
  'spanish', 'computing', 'movement_health',
] as const
export type Subject = typeof SUBJECTS[number]

export const SUBJECT_LABELS: Record<Subject, string> = {
  morning_time: 'Morning Time', living_books: 'Living Books', mathematics: 'Mathematics',
  nature_study: 'Nature Study', history: 'History & Geography', language_arts: 'Language Arts',
  science: 'Science', art_music: 'Art & Music', saints: 'Saints & Catechism',
  scripture: 'Scripture & Bible Study', latin: 'Latin & Christian Foundations',
  greek: 'Greek & New Testament Foundations', logic: 'Logic',
  free_study: 'Free Study',
  spanish: 'Spanish', computing: 'Computing & Research', movement_health: 'Movement & Health Literacy',
}

export interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
}

export interface VisualAidData {
  id: string
  title: string
  creator: string
  year: string
  wiki_title: string
  description: string
  category: string
}

export type StreamChunk =
  | { type: 'text'; content: string }
  | { type: 'tool'; tool: string; content: string; language?: 'latin' | 'greek' }
  | { type: 'visual_aid'; visualAid: VisualAidData }
  | { type: 'subject_complete'; reason: 'mastery' | 'frustration' | 'child_asked'; content: string; next_subject?: Subject }
  | { type: 'pause' }
  | { type: 'done' }

/** Events from GET /voice/stream/{id}/events — see homeschool-api's
 *  services/streaming_transcription.py. 'partial' arrives roughly once per
 *  chunk upload interval while still holding, 'final' once after finish(),
 *  'done' closes the stream, 'error' means the session id itself wasn't
 *  recognized (expired/unknown). */
export type VoiceStreamEvent =
  | { type: 'partial'; text: string }
  | { type: 'final'; text: string }
  | { type: 'done' }
  | { type: 'error'; message: string }

// Must point at a real, publicly-reachable homeschool-api deployment with
// DEMO_PIN set. Baked in at build time — set via VITE_DEMO_API_BASE. Without
// it, generateDemoCode() below surfaces a clear "not enabled" error the
// moment a visitor clicks the one button the demo offers.
const BASE = import.meta.env.VITE_DEMO_API_BASE as string | undefined

/** Thrown when the backend rejects a request as ended (message quota
 *  reached and code logged out, or the token was otherwise invalidated) —
 *  lets the UI route to a clear "session ended" screen instead of just
 *  showing an inline error bubble on a dead chat. */
export class TrialSessionEndedError extends Error {}

/** Thrown when this IP has used up its diagnostic-preview quota (see
 *  homeschool-api/core/diagnostic_preview_quota.py) — distinct from
 *  TrialSessionEndedError since the demo session itself is still fine,
 *  only the diagnostic preview specifically is capped. */
export class DiagnosticPreviewQuotaExceededError extends Error {}

export interface SessionConfig {
  student_name: string
  grade: string
  grade_stage: GradeStage
  subjects: Subject[]
  lesson_focus?: string | null
  faith_emphasis?: string | null
  current_unit?: string | null
  grade8_curriculum?: DemoParentConfig['grade8_curriculum']
  upper_curriculum?: DemoParentConfig['upper_curriculum']
  companion_mode?: CompanionMode
  bible_translation?: string
  curriculum_resources?: string[]
  character_virtues?: string[]
  learning_support?: string[]
  faith_tradition?: string | null
  voice_required?: boolean
  screen_time_limit_minutes?: number | null
  eye_rest_break_minutes?: number
}

function apiBase(): string {
  if (!BASE) throw new Error('The free demo is not configured on this deployment.')
  // Every call site does `${apiBase()}/some/path` — a trailing slash on the
  // configured VITE_DEMO_API_BASE would otherwise produce a double slash
  // (".../onrender.com//auth/login"), which most backends (including this
  // one's FastAPI routes) won't match. Stripping it here means the exact
  // value entered for the GitHub Actions variable can never break every
  // request over one stray character.
  return BASE.replace(/\/+$/, '')
}

/** Decodes a JWT's payload without verifying the signature — fine for reading
 *  our own freshly-issued `exp` claim to drive the countdown UI; the server
 *  is what actually enforces expiry on every request regardless. */
/**
 * The demo's own Parent Setup, mirroring what a family sets in
 * ParentSetup.tsx. Sent once when the visitor saves the panel; the backend
 * validates it by building a real SessionConfig, so anything the product
 * would refuse is refused here too (see POST /auth/demo-code/config).
 */
export interface DemoParentConfig {
  subjects?: Subject[]
  companion_mode?: CompanionMode
  lesson_focus?: string
  faith_emphasis?: string
  current_unit?: string
  grade8_curriculum?: { release_id?: 'bede-grade8-2026-accepted'; week: number; pathway: 'foundations' | 'algebra'; lesson_id?: string | null } | null
  upper_curriculum?: { release_id?: 'bede-upper-2026-reviewed'; week: number; lesson_id?: string | null } | null
  faith_tradition?: string
  bible_translation?: string
  curriculum_resources?: string[]
  character_virtues?: string[]
  learning_support?: string[]
  /** Grades 3-5: the visitor marks the child ready to write in Essay Studio. */
  essay_ready_to_write?: boolean
}

export interface DemoPracticeAssessment {
  subject: string
  sections: Array<{
    label: string
    instructions: string
    required_format: 'complete_sentence' | 'single_word' | 'color_fill' | 'free' | 'unknown'
    word_bank: string[]
    items: Array<{
      number: number
      prompt: string
      stimulus?: string | null
      diagram?: DiagramSpec | null
      student_response?: string | null
      teacher_mark: 'correct' | 'incorrect' | 'partial' | 'unmarked'
      teacher_correction?: string | null
      confidence: number
      ask_parent?: string | null
    }>
  }>
}

export interface DemoPracticeSetDraft {
  targets: string[]
  mode: 'drill' | 'retrieval'
  est_minutes: number
  items: Array<{
    kind: 'drill' | 'sentence_habit' | 'retrieval'
    target: string
    prompt: string
    expected_answer: string
    hint: string
    diagram?: DiagramSpec | null
  }>
  parent_script: string
  recheck_schedule: string[]
}

export interface DemoPracticeDeliveryItem {
  index: number
  prompt: string
  hint: string
  diagram?: DiagramSpec | null
}

async function demoPracticeFetch<T>(token: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${apiBase()}/practice/demo${path}`, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  if (!res.ok) {
    let detail: unknown = null
    try { detail = (await res.json())?.detail } catch { /* not json */ }
    throw new Error(typeof detail === 'string' ? detail : 'The demo practice could not complete that step.')
  }
  return res.json()
}

async function demoMathFetch<T>(token: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${apiBase()}/k2-practice/demo/math${path}`, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  if (!res.ok) {
    let detail: unknown = null
    try { detail = (await res.json())?.detail } catch { /* not json */ }
    throw new Error(typeof detail === 'string' ? detail : 'Number Time could not complete that step.')
  }
  return res.json()
}

export function demoMathTransport(token: string): MathPracticeTransport {
  return {
    load: (_audio, topic) => {
      const params = new URLSearchParams()
      if (topic) params.set('topic', topic)
      const query = params.size ? `?${params}` : ''
      return demoMathFetch<MathLesson>(token, `/lesson${query}`)
    },
    answer: (lessonId, phase, index, choice, submissionId) =>
      demoMathFetch<MathPracticeAnswer>(
        token,
        `/lessons/${encodeURIComponent(lessonId)}/answers`,
        { phase, index, choice, submission_id: submissionId },
      ),
  }
}

// Sound Time and Map Practice in the public demo: the same rounds and checks
// as the household app, held briefly on the server for this demo session only.
// Nothing is recorded, and no model is called.
async function demoRoundFetch<T>(token: string, area: 'phonics' | 'maps', path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${apiBase()}/k2-practice/demo/${area}${path}`, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  if (!res.ok) {
    let detail: unknown = null
    try { detail = (await res.json())?.detail } catch { /* not json */ }
    throw new Error(typeof detail === 'string' ? detail : 'That practice step could not finish.')
  }
  return res.json()
}

// Reasoning Practice (Logic, grades 3-12) in the public demo: the household
// round, built and checked by the server. Each right "Your turn" answer goes to
// this demo session's work record only, never a mastery estimate.
async function demoLogicFetch<T>(token: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${apiBase()}/logic-practice/demo${path}`, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  if (!res.ok) throw new Error('That practice step could not finish.')
  return res.json()
}

export function demoLogicTransport(token: string): LogicPracticeTransport {
  return {
    load: () => demoLogicFetch<LogicLesson>(token, '/lesson'),
    answer: (lessonId, phase, index, choice) =>
      demoLogicFetch<LogicAnswerResult>(token, `/lessons/${encodeURIComponent(lessonId)}/answers`, { phase, index, choice }),
  }
}

// Music Practice (grades 3-8) in the public demo: the household round, built
// from the server's fixed music tables and checked by the server. It plays no
// sound. Each right "Your turn" answer goes to this demo session's work record
// only, never a mastery estimate; grades 9-12 are declined, as every engine does.
async function demoMusicFetch<T>(token: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${apiBase()}/music-practice/demo${path}`, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  if (!res.ok) throw new Error('That practice step could not finish.')
  return res.json()
}

export function demoMusicTransport(token: string): MusicPracticeTransport {
  return {
    load: () => demoMusicFetch<MusicLesson>(token, '/lesson'),
    answer: (lessonId, phase, index, choice) =>
      demoMusicFetch<MusicAnswerResult>(token, `/lessons/${encodeURIComponent(lessonId)}/answers`, { phase, index, choice }),
  }
}

// Instrument Practice (kindergarten to grade 8) in the public demo: the
// household round, built from the server's fixed tables and checked by the
// server. The keys sound tones the browser makes itself. Each right "Your
// turn" phrase goes to this demo session's work record only, never anything
// else; grades 9-12 are declined, as every engine does.
async function demoInstrumentFetch<T>(token: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${apiBase()}/instrument-practice/demo${path}`, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  if (!res.ok) throw new Error('That practice step could not finish.')
  return res.json()
}

// Ear Training (grades 3-8) in the public demo: the household round. The tones
// are made by the visitor's own browser (toneEngine.ts); the server only sends
// note names and checks the tapped choice. No answer is recorded anywhere, and a
// finished round writes one line to this demo session's work record only.
async function demoEarFetch<T>(token: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${apiBase()}/ear-training/demo${path}`, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  if (!res.ok) throw new Error('That practice step could not finish.')
  return res.json()
}

export function demoInstrumentTransport(token: string): InstrumentPracticeTransport {
  return {
    load: () => demoInstrumentFetch<InstrumentLesson>(token, '/lesson'),
    answer: (lessonId, phase, index, keys) =>
      demoInstrumentFetch<InstrumentAnswerResult>(token, `/lessons/${encodeURIComponent(lessonId)}/answers`, { phase, index, keys }),
  }
}

export function demoEarTransport(token: string): EarTrainingTransport {
  return {
    load: () => demoEarFetch<EarLesson>(token, '/lesson'),
    answer: (lessonId, phase, index, choice) =>
      demoEarFetch<EarAnswerResult>(token, `/lessons/${encodeURIComponent(lessonId)}/answers`, { phase, index, choice }),
    finish: async (lessonId) => { await demoEarFetch<{ recorded: boolean }>(token, `/lessons/${encodeURIComponent(lessonId)}/done`, {}) },
  }
}

// Latin and Greek practice in the public demo: the household round, built
// from the fixed Latin and Greek texts and checked by the server. Each right
// "Your turn" answer goes to this demo session's work record only.
export function demoClassicalTransport(token: string, language: ClassicalLanguage): ClassicalPracticeTransport {
  const go = async <T,>(path: string, body?: unknown): Promise<T> => {
    const res = await fetch(`${apiBase()}/classical-practice/demo/${language}${path}`, {
      method: body === undefined ? 'GET' : 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    })
    if (!res.ok) throw new Error('That practice step could not finish.')
    return res.json()
  }
  return {
    load: () => go<ClassicalLesson>('/lesson'),
    answer: (lessonId, phase, index, choice) =>
      go<ClassicalAnswerResult>(`/lessons/${encodeURIComponent(lessonId)}/answers`, { phase, index, choice }),
  }
}

export function demoPhonicsTransport(token: string): PhonicsPracticeTransport {
  return {
    load: (audio) => demoRoundFetch<PhonicsLesson>(token, 'phonics', `/lesson?audio=${audio ? 'true' : 'false'}`),
    answer: (lessonId, phase, index, choice) =>
      demoRoundFetch<PhonicsAnswerResult>(token, 'phonics', `/lessons/${encodeURIComponent(lessonId)}/answers`, { phase, index, choice }),
  }
}

export function demoMapTransport(token: string): MapPracticeTransport {
  return {
    load: () => demoRoundFetch<MapLesson>(token, 'maps', '/lesson'),
    answer: (lessonId, phase, index, answer) =>
      demoRoundFetch<MapAnswerResult>(token, 'maps', `/lessons/${encodeURIComponent(lessonId)}/answers`, { phase, index, ...answer }),
  }
}

export const fetchDemoPracticePacks = (token: string) =>
  demoPracticeFetch<{ id: string; display_name: string }[]>(token, '/packs')

export const fetchDemoPracticeReadingRoute = (token: string) =>
  demoPracticeFetch<{ local_available: boolean; cloud_provider: string | null }>(token, '/reading-route')

export const readDemoPracticePhotos = (
  token: string,
  body: {
    subject: string; pages: { data: string }[]; cloud_consent: boolean
    /** A long upload goes in parts: where this part starts, and what earlier parts read. */
    first_page?: number; continues?: DemoPracticeAssessment; progress_id?: string
  },
) => demoPracticeFetch<{
  id: 0
  status: 'needs_review' | 'confirmed'
  assessment: DemoPracticeAssessment
  ask_parent: string[]
  teacher_mark_count: { correct: number; total: number; source: 'teacher_marks' }
  pages_read?: number
}>(token, '/read', body)

/** How far a reading has got (null when the server does not know). */
export const fetchDemoReadingProgress = async (token: string, id: string) => {
  try {
    const res = await fetch(`${apiBase()}/practice/demo/progress/${encodeURIComponent(id)}`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    return res.ok ? (await res.json() as { stage: 'checking' | 'reading' | 'drafting'; done: number; total: number | null }) : null
  } catch {
    return null
  }
}

export const planDemoPractice = (token: string, assessment: DemoPracticeAssessment) =>
  demoPracticeFetch<{
    summary: string
    diagnosis: {
      errors: Array<{ item_ref: string; category: string; evidence: string; audience: 'parent_and_child' | 'parent_only' }>
      strengths: Array<{ category: string; note: string }>
      ask_parent: string[]
    }
    practice_set: DemoPracticeSetDraft | null
  }>(token, '/plan', { assessment })

export const approveDemoPractice = (token: string, practiceSet: DemoPracticeSetDraft) =>
  demoPracticeFetch<{ approved: true; items: DemoPracticeDeliveryItem[] }>(
    token, '/approve', { practice_set: practiceSet },
  )

export type QuizKind = 'ad_hoc' | 'quiz' | 'unit_test' | 'midterm' | 'final' | 'prep_exam'
export type QuizLevel = 'review' | 'on_level' | 'challenge'

export interface QuizQuestion {
  number: number
  type: 'multiple_choice' | 'true_false' | 'short_answer' | 'fill_in_blank' | 'computation' | 'written_response'
  topic: string
  prompt: string
  options: string[]
  answer: string
  /** One or two sentences on why, for the answer key only; may be empty. */
  explanation?: string
  diagram?: DiagramSpec | null
  answer_check: 'computed' | 'checked' | 'verify'
  second_answer?: string | null
}

export interface GeneratedQuiz {
  title: string
  subject: string
  grade: string
  kind: QuizKind
  level: QuizLevel
  coverage: string[]
  est_minutes: number
  questions: QuizQuestion[]
}

export interface QuizOptions {
  subjects: { id: string; display_name: string }[]
  grades: string[]
  kinds: QuizKind[]
  levels: QuizLevel[]
  max_questions: number
  // cloud_provider reads photos; draft_provider drafts from typed text only.
  route: { local_available: boolean; cloud_provider: string | null; draft_provider?: string | null }
}

export interface GenerateQuizBody {
  subject: string
  grade: string
  kind: QuizKind
  level: QuizLevel
  question_count: number
  focus?: string
  source_text?: string
  pages: { data: string }[]
  cloud_consent: boolean
  /** A long upload's pages, copied out as text part by part (copyDemoQuizSource). */
  source_pages_text?: string
  progress_id?: string
}

/** One part of a long quiz source, copied out as text; each six pages is one message. */
export const copyDemoQuizSource = (
  token: string,
  body: { subject: string; pages: { data: string }[]; cloud_consent: boolean; first_page: number; progress_id?: string },
) => demoPracticeFetch<{ text: string; pages_read: number }>(token, '/quiz/source', body)

export const fetchDemoQuizOptions = (token: string) =>
  demoPracticeFetch<QuizOptions>(token, '/quiz-options')

export const generateDemoQuiz = (token: string, body: GenerateQuizBody) =>
  demoPracticeFetch<{ quiz: GeneratedQuiz; report: { answers_recomputed: number; dropped: number; short_by: number } }>(
    token, '/quiz/generate', body,
  )

/** A question as the student sees it: the prompt, with any options under it. */
export function quizPrompt(question: Pick<QuizQuestion, 'prompt' | 'options'>): string {
  if (!question.options.length) return question.prompt
  return `${question.prompt}\n${question.options.map((o, i) => `${String.fromCharCode(65 + i)}) ${o}`).join('\n')}`
}

export type CompanionMode = 'book_companion' | 'guided' | 'full_plan'

/** Mirrors models/schemas.py's COMPANION_MODES presets. */
export const COMPANION_MODES: ReadonlyArray<{
  id: CompanionMode
  label: string
  blurb: string
  subjects: Subject[]
}> = [
  {
    id: 'book_companion',
    label: 'Book Companion',
    blurb: 'Bede follows the books you already read together.',
    subjects: ['morning_time', 'living_books', 'mathematics'],
  },
  {
    id: 'guided',
    label: 'A Bit More Structure',
    blurb: 'A short core rotation, still anchored on your own material.',
    subjects: ['morning_time', 'living_books', 'mathematics', 'nature_study', 'language_arts'],
  },
  {
    id: 'full_plan',
    label: 'Full Daily Plan',
    blurb: 'The full Mater Amabilis core rotation.',
    subjects: [
      'morning_time', 'living_books', 'mathematics', 'nature_study',
      'history', 'language_arts', 'science', 'art_music', 'saints', 'scripture',
    ],
  },
]

/** Mirrors models/schemas.py's MASTERY_SUBJECTS: the five subjects with a
 *  tracked mastery outcome, the only ones ever shown as "in progress". */
export const MASTERY_SUBJECTS = [
  'mathematics', 'language_arts', 'living_books', 'science', 'nature_study',
] as const

/** Mirrors models/schemas.py's FAITH_TRADITIONS: the church-tradition
 *  dropdown's stored values. "Prefer not to say" is the empty value. */
export const FAITH_TRADITIONS = [
  'Catholic', 'Orthodox', 'Protestant', 'Non-denominational Christian',
] as const

/** Mirrors models/schemas.py's BIBLE_TRANSLATIONS, both traditions. */
export const BIBLE_TRANSLATIONS = [
  'KJV', 'NKJV', 'ESV', 'NIV', 'NASB', 'NLT', 'CSB',
  'RSV-CE', 'NABRE', 'NRSV-CE', 'Douay-Rheims',
] as const

/** Public-domain ones Bede may quote freely — models/schemas.py's
 *  PUBLIC_DOMAIN_BIBLE_TRANSLATIONS. */
export const PUBLIC_DOMAIN_BIBLE_TRANSLATIONS = [
  'KJV', 'Douay-Rheims',
] as const

export const CURRICULUM_RESOURCE_SUGGESTIONS = [
  'Memoria Press', 'Classical Academic Press', 'Well-Trained Mind Press',
  'Institute for Excellence in Writing', 'RightStart Mathematics', 'Logic of English',
] as const

export const CHARACTER_VIRTUE_SUGGESTIONS = [
  'Courage', 'Humility', 'Wonder', 'Attentiveness',
  'Honesty', 'Gratitude', 'Perseverance', 'Kindness',
] as const

export const LEARNING_SUPPORT_SUGGESTIONS = [
  'More time to answer',
  'Shorter passages at a time',
  'Answer out loud instead of writing',
  'Read the passage aloud to them',
  'Break tasks into one step at a time',
  'Frequent short breaks',
  'Repeat instructions before starting',
  'Say numbers and letters clearly, one at a time',
  "Say what's coming next before starting",
  'Keep the same routine each session',
  'Ask one direct question rather than an open one',
  'Say what a good answer would include',
  'Give the question, then quiet time to think',
  'Offer a movement break partway through',
  'Let them look back at the book while telling it back',
  'Recap what was just covered before asking about it',
] as const

export async function setDemoParentConfig(
  token: string,
  config: DemoParentConfig,
): Promise<void> {
  const res = await fetch(`${apiBase()}/auth/demo-code/config`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify(config),
  })
  if (res.status === 401) throw new TrialSessionEndedError('This demo session has ended')
  if (!res.ok) throw new Error(`Could not save these settings (${res.status})`)
}

export async function getGrade8Release(week: number, pathway: string) {
  const res = await fetch(`${apiBase()}/catalog/grade8/release?week=${week}&pathway=${encodeURIComponent(pathway)}`)
  if (!res.ok) throw new Error(`Could not load curriculum (${res.status})`)
  return { ...await res.json(), atlas_url: `${apiBase()}/catalog/grade8/atlas`,
    visual_source_url: `${apiBase()}/catalog/grade8/visual-source` }
}

export async function getUpperRelease(grade: string, week: number) {
  const res = await fetch(`${apiBase()}/catalog/upper/release?grade=${encodeURIComponent(grade)}&week=${week}`)
  if (!res.ok) throw new Error(`Could not load curriculum (${res.status})`)
  return res.json()
}

export function decodeExpiry(token: string): number | null {
  try {
    const [, payloadB64] = token.split('.')
    const json = atob(payloadB64.replace(/-/g, '+').replace(/_/g, '/'))
    const payload = JSON.parse(json)
    return typeof payload.exp === 'number' ? payload.exp * 1000 : null
  } catch {
    return null
  }
}

/**
 * Mints a fresh one-time 6-digit code with no credentials required (see
 * auth.py's /auth/demo-code). The code is exchanged for a JWT immediately
 * via loginWithCode — the caller never needs to show a separate "enter your
 * code" screen.
 */
/** Demo-only choices; mirrors VALID_DEMO_GRADES, not full-year approval. */
export const DEMO_GRADES = ['K', '1', '2', '3', '4', '5', '6', '7', '8', '9', '10', '11', '12'] as const

export async function generateDemoCode(
  studentName?: string, grade?: string, currentUnit?: string, faithTradition?: string,
): Promise<string> {
  const hasBody = (studentName && studentName.trim()) || grade || (currentUnit && currentUnit.trim())
    || (faithTradition && faithTradition.trim())
  const res = await fetch(`${apiBase()}/auth/demo-code`, {
    method: 'POST',
    ...(hasBody && {
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        student_name: studentName?.trim() || undefined,
        grade: grade || undefined,
        current_unit: currentUnit?.trim() || undefined,
        faith_tradition: faithTradition?.trim() || undefined,
      }),
    }),
  })
  if (res.status === 404) throw new Error('The free demo is not enabled on this deployment.')
  if (res.status === 429) throw new Error('Too many demo sessions are active right now. Please try again shortly.')
  if (!res.ok) throw new Error('Could not start a session right now. Please try again.')
  const data = await res.json()
  return data.code
}

/** Exchanges a code from generateDemoCode() for a JWT. One-time only — the
 *  backend rejects a code that's already been redeemed once. locale is the
 *  visitor's own choice from CodeScreen's language toggle (see
 *  docs/LOCALIZATION.md) — the backend embeds it as a JWT claim exactly the
 *  same way it does for the real app's parent/child logins; no backend
 *  change was needed to support the demo_code role here. */
export async function loginWithCode(code: string, locale?: string): Promise<{ token: string; expiresAt: number | null }> {
  const res = await fetch(`${apiBase()}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(locale ? { role: 'demo_code', credential: code, locale } : { role: 'demo_code', credential: code }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || 'Could not start your session')
  }
  const data = await res.json()
  return { token: data.access_token, expiresAt: decodeExpiry(data.access_token) }
}

export interface AvailableLocale {
  code: string
  name: string
}

// Public, pre-auth — CodeScreen calls this on mount to decide whether to
// render the language toggle at all. Empty array on an English-only
// deployment (the default), same "toggle just isn't there" behavior as
// homeschool-tutor's Login.tsx.
export async function fetchAvailableLocales(): Promise<AvailableLocale[]> {
  try {
    const res = await fetch(`${apiBase()}/auth/locales`)
    if (!res.ok) return []
    const data = await res.json()
    return data.locales ?? []
  } catch {
    return []
  }
}

/** Instantly invalidates the demo code server-side (see auth.py's
 *  /auth/logout) rather than just discarding the token client-side, so a
 *  leaked/copied token can't keep being used after the visitor logs out. */
export async function logout(token: string): Promise<void> {
  try {
    await fetch(`${apiBase()}/auth/logout`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
    })
  } catch {
    // best-effort — the token expires on its own eventually regardless
  }
}

/** Bede's spoken voice via the backend's OpenAI TTS (see
 *  homeschool-api/services/voice_synthesis.py) — the same voice production
 *  uses. `configured` reflects the X-TTS-Configured header — whether SOME
 *  backend TTS is set up at all, not just whether this one call succeeded —
 *  so callers can tell "nothing configured, fall back to the browser's own
 *  speech" apart from "configured but this call failed, stay silent rather
 *  than degrading to a different voice mid-conversation" (see
 *  useTextToSpeech.ts's speak()). */
// Once a real response confirms the backend has TTS configured, remember it
// for the rest of the tab session. A network-level exception below (timeout,
// connection reset, a Render free-tier cold start mid-request) tells us
// NOTHING about whether TTS is configured — it's a transient failure of this
// one call, not a fact about the deployment. Treating that exception as
// "unconfigured" was the actual cause of voice audibly flipping from Fable
// to the browser's robotic fallback partway through a conversation: the very
// first hiccupy request lied about the deployment being unconfigured, even
// though every other request that same session succeeded fine.
let lastKnownTtsConfigured = false

/** Same limit as the app's useTextToSpeech: longer than any real line. */
export const SPEAK_REQUEST_TIMEOUT_MS = 20_000

export async function speakViaBackend(
  token: string,
  text: string,
  // Aborted by the voice hook's stop(), so a barge-in drops the pieces of a
  // reply still being fetched.
  cancel?: AbortSignal,
): Promise<{ audio: Blob | null; configured: boolean; cached?: boolean }> {
  const body = JSON.stringify({ text })
  // A line already spoken in this session, at this speed, is in memory:
  // said again without asking the server (speechCache.ts).
  const key = speechCacheKey(token, currentVoiceRate(), body)
  const kept = speechCache.get(key)
  if (kept) return { audio: kept, configured: true, cached: true }
  // A speech service that never answers must not leave Bede "speaking":
  // the piece is given up and stays silent, and the visitor carries on.
  const controller = new AbortController()
  let timedOut = false
  const asked = performance.now()
  const timer = setTimeout(() => { timedOut = true; controller.abort() }, SPEAK_REQUEST_TIMEOUT_MS)
  if (cancel) {
    if (cancel.aborted) controller.abort()
    else cancel.addEventListener('abort', () => controller.abort(), { once: true })
  }
  try {
    const res = await fetch(`${apiBase()}/tutor/speak`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body,
      signal: controller.signal,
    })
    const configured = res.headers.get('X-TTS-Configured') === 'True'
    lastKnownTtsConfigured = configured
    if (res.status !== 200) {
      governor.record(performance.now() - asked, false)
      return { audio: null, configured }
    }
    const audio = await res.blob()
    governor.record(performance.now() - asked, true, audioSecondsOf(audio))
    speechCache.set(key, audio)
    return { audio, configured }
  } catch {
    // A piece the visitor's own stop() dropped says nothing about the voice.
    if (timedOut || !controller.signal.aborted) governor.record(performance.now() - asked, false)
    return { audio: null, configured: lastKnownTtsConfigured }
  } finally {
    clearTimeout(timer)
  }
}

/** Whether Bede's voice can speak right now for this demo session (GET
 *  /tutor/voice: a voice is set up and answering in the session's language),
 *  the same answer the app's voiceSpeaks() reads. False when it cannot be
 *  told. The voice speed choice in the More menu shows only when this is
 *  true, so it never offers a speed for a voice that is not speaking. */
export async function fetchVoiceAvailable(token: string): Promise<boolean> {
  try {
    const res = await fetch(`${apiBase()}/tutor/voice`, { headers: { Authorization: `Bearer ${token}` } })
    if (!res.ok) return false
    const body = await res.json()
    return body?.configured === true && body?.available === true
  } catch {
    return false
  }
}

export type FeedbackCategory = 'cx' | 'ux' | 'content_quality' | 'plans' | 'other' | 'beta_close'

/** Wakes the demo backend the moment the page loads. The demo API sleeps
 *  between visitors on Render's free plan, and without this the FIRST real
 *  request (generating a code) silently eats the whole cold start — the
 *  visitor just sees a long spinner. Pinging /health at page load starts
 *  the wake-up in parallel with the part of the visit that needs no
 *  server at all: reading the consent notice and typing a name. Fire and
 *  forget — a failure means nothing here (the backend may simply still be
 *  waking, or the demo unconfigured), and every real call handles its own
 *  errors. */
export function warmDemoBackend(): void {
  try {
    fetch(`${apiBase()}/health`).catch(() => {})
  } catch {
    // VITE_DEMO_API_BASE unset (apiBase throws) — nothing to warm.
  }
}

// ── Server-side streaming transcription (primary voice-input path) ──────────
//
// Replaces browser-native SpeechRecognition entirely — see
// useHybridVoiceInput.ts and homeschool-api's services/streaming_transcription.py
// for the full design. The client always captures raw mic audio locally
// (useVoiceRecorder.ts) and periodically uploads the growing buffer here;
// each upload is re-transcribed server-side and the result appears on the
// SSE event stream below.

/** Starts a new server-side streaming-transcription session. Returns its id
 *  — pass it to pushVoiceStreamChunk/finishVoiceStream/streamVoiceEvents. */
export async function startVoiceStream(token: string, language = 'en', signal?: AbortSignal): Promise<string> {
  return withRequestDeadline(async (requestSignal) => {
  const res = await fetch(`${apiBase()}/voice/stream/start`, {
    signal: requestSignal,
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ language }),
  })
  if (!res.ok) throw new Error('Could not start voice streaming')
  const data = await res.json()
  return data.session_id as string
  }, signal)
}

/** Uploads a DELTA — only what was captured since the caller's last upload,
 *  as raw headerless PCM (see useVoiceRecorder.ts's snapshotPcmDelta and
 *  audioUtils.ts's encodePcm16). The server appends deltas into one growing
 *  buffer and wraps it in a WAV header once, at transcription time (see
 *  homeschool-api/services/streaming_transcription.py's push_chunk/
 *  _wav_from_pcm16) — it tells this apart from the legacy whole-buffer
 *  upload by sniffing for a RIFF header, so an older client still works
 *  against a newer server.
 *
 *  The 'chunk.wav' filename below is sent unconditionally regardless of
 *  which protocol the payload actually is; the server does not use it to
 *  decide which path to take, only routers/voice.py's own upload-size and
 *  container/extension allowlist check reads it.
 *
 *  Throws on failure. The caller ends the turn: a failed response cannot
 *  prove whether the server appended the delta, so resending is unsafe. */
export async function pushVoiceStreamChunk(token: string, sessionId: string, wavBlob: Blob, signal?: AbortSignal): Promise<void> {
  const form = new FormData()
  form.append('audio', wavBlob, 'chunk.wav')
  const res = await withRequestDeadline((requestSignal) => fetch(`${apiBase()}/voice/stream/${sessionId}/chunk`, {
    signal: requestSignal,
    method: 'POST',
    headers: { Authorization: `Bearer ${token}` },
    body: form,
  }), signal)
  if (!res.ok) throw new Error('Voice chunk upload failed')
}

/** Signals no more chunks are coming — the server transcribes the final
 *  buffer once more, emits a 'final' event, then 'done' closes the stream. */
export async function finishVoiceStream(token: string, sessionId: string, signal?: AbortSignal): Promise<void> {
  const res = await withRequestDeadline((requestSignal) => fetch(`${apiBase()}/voice/stream/${sessionId}/finish`, {
    signal: requestSignal,
    method: 'POST',
    headers: { Authorization: `Bearer ${token}` },
  }), signal)
  if (!res.ok) throw new Error('Voice stream finish failed')
}

/** Consumed via fetch() + parseSSEStream, NOT the browser's native
 *  EventSource API — EventSource can't attach an Authorization header (see
 *  homeschool-api's routers/voice.py's stream_events_endpoint docstring). */
export async function* streamVoiceEvents(token: string, sessionId: string, signal?: AbortSignal): AsyncGenerator<VoiceStreamEvent> {
  const res = await withRequestDeadline((requestSignal) => fetch(`${apiBase()}/voice/stream/${sessionId}/events`, {
    signal: requestSignal,
    headers: { Authorization: `Bearer ${token}` },
  }), signal)
  if (!res.ok) throw new Error('Could not open the voice event stream')
  yield* parseSSEStream<VoiceStreamEvent>(res, signal, VOICE_EVENTS_SILENCE_MS)
}

/** The fallback when a streaming turn fails: the child's whole answer, as
 *  one WAV, to the stateless one-shot POST /voice/transcribe (homeschool-api's
 *  routers/voice.py). Returns the text, possibly empty. Nothing is stored
 *  server-side. Throws on any failure; the caller decides whether a transport
 *  failure is worth one more try (useHybridVoiceInput.ts). Refuses, without
 *  sending, a file larger than the server accepts. */
export async function transcribeAudio(token: string, wavBlob: Blob, language = 'en', signal?: AbortSignal): Promise<string> {
  if (wavBlob.size > MAX_TRANSCRIBE_UPLOAD_BYTES) {
    throw new Error(`Recording too large to send (${wavBlob.size} bytes)`)
  }
  return withRequestDeadline(async (requestSignal) => {
    const form = new FormData()
    form.append('audio', wavBlob, 'answer.wav')
    form.append('language', language)
    const res = await fetch(`${apiBase()}/voice/transcribe`, {
      signal: requestSignal,
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body: form,
    })
    if (!res.ok) throw new Error('Voice transcription failed')
    const data = await res.json()
    return typeof data?.text === 'string' ? data.text : ''
  // A whole answer is up to ~9.6MB (five minutes) on a phone connection, and
  // the server transcribes it in one pass, so this gets longer than the 30s
  // default: 60 seconds for up to two minutes of audio (16kHz 16-bit mono is
  // 32 bytes a millisecond), plus half a second for each second beyond, the
  // same shape as useHybridVoiceInput.ts's finishDeadlineMs.
  }, signal, 60_000 + Math.max(0, wavBlob.size / 32 - 120_000) / 2)
}

/** Whether FEEDBACK_EMAIL is configured on this deployment — checked before
 *  showing the feedback button at all, so it never appears only to fail on
 *  submit. Unauthenticated — see homeschool-api's routers/feedback.py. */
export async function isFeedbackEnabled(): Promise<boolean> {
  try {
    const res = await fetch(`${apiBase()}/feedback/enabled`)
    if (!res.ok) return false
    const data = await res.json()
    return Boolean(data.enabled)
  } catch {
    return false
  }
}

/** Sends beta CX/UX/content-quality feedback to the operator's own inbox —
 *  never persisted server-side beyond that one email (see
 *  homeschool-api/routers/feedback.py). */
export async function submitFeedback(
  token: string,
  category: FeedbackCategory,
  message: string,
  rating?: number,
  contactEmail?: string,
): Promise<void> {
  const res = await fetch(`${apiBase()}/feedback`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({
      category,
      message,
      rating: rating || undefined,
      contact_email: contactEmail?.trim() || undefined,
    }),
  })
  if (res.status === 401) throw new TrialSessionEndedError('Your session has ended.')
  if (!res.ok) throw new Error('Could not send feedback right now. Please try again later.')
}

export async function getDemoConfig(token: string): Promise<SessionConfig> {
  const res = await fetch(`${apiBase()}/tutor/demo-config`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error('Could not load your session. Please generate a new code.')
  return res.json()
}

/** Thrown when this session has already used its one allowed email send
 *  (see homeschool-api's core/demo_code_session.claim_email_send). */
export class TrialEmailCappedError extends Error {}

/** Emails Bede's end-of-demo notes to a parent-supplied address once, via
 *  the same backend the chat itself uses. The address is never sent
 *  anywhere else, never persisted by the backend, and the notes are never
 *  shown to the student in this browser — see
 *  homeschool-api/services/email_service.py. Capped at one send per code to
 *  protect the operator's own Claude/Resend usage. */
export async function emailTrialSummary(
  token: string,
  email: string,
  config: SessionConfig,
  history: ChatMessage[],
  subjectsCompleted: Subject[],
  durationMinutes: number
): Promise<void> {
  const res = await fetch(`${apiBase()}/tutor/email-summary`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({
      email,
      session_config: config,
      conversation_history: history,
      subjects_completed: subjectsCompleted,
      duration_minutes: durationMinutes,
    }),
  })
  if (res.status === 401) throw new TrialSessionEndedError('Your session has ended.')
  if (res.status === 429) throw new TrialEmailCappedError('This session has already sent its one email.')
  if (!res.ok) throw new Error('Could not send the email. Please try again later.')
}

function stripDataUrlPrefix(dataUrl: string): string {
  const idx = dataUrl.indexOf(',')
  return idx === -1 ? dataUrl : dataUrl.slice(idx + 1)
}

/**
 * Pulls text out of a narration file the child already has — e.g. exported
 * from a smart pen/notebook app like inq (https://inq.shop), whose own AI
 * already transcribed their handwriting to a .txt/.pdf. There's no public
 * inq API to integrate against, so this is the realistic integration
 * surface: the family exports the file themselves and uploads it here. The
 * returned text is meant to be dropped into the normal chat input for the
 * child to review/edit before sending — see homeschool-api's
 * services/document_extraction.py.
 */
export async function extractNarrationText(token: string, filename: string, contentBase64: string): Promise<string> {
  const res = await fetch(`${apiBase()}/tutor/extract-narration`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ filename, content_base64: contentBase64 }),
  })
  if (res.status === 401) throw new TrialSessionEndedError('Your session has ended.')
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || 'Could not read that file. Try a .txt or .pdf export instead.')
  }
  const data = await res.json()
  return data.text
}

// ── A dropped connection is not a lost turn ─────────────────────────────
//
// `fetch()` rejecting with a TypeError means no response was received at
// all: the request never reached a server, or the connection died before
// any headers came back. On a child's tablet on mobile data that is an
// ordinary event, not an exceptional one — a real trace from a 5G phone
// mid-lesson shows the POST failing after 12.9 seconds, the child's own
// answer ("I was coughing the whole day") discarded, and nothing but
// Safari's own words, "Load failed", where Bede's reply should have been.
//
// The turn was simply gone. Nothing retried it, and the only thing that
// eventually spoke was the 60-second idle timer sending [CONTINUE], which
// asks the child to go on as though they had said nothing at all.
//
// `useHybridVoiceInput.ts` already reached this conclusion for the request
// that OPENS a voice stream — see its START_STREAM_MAX_ATTEMPTS, whose own
// comment records that without a retry "every single hold immediately gave
// up ... making voice input feel unusable on anything less than a
// rock-solid connection." That reasoning was never applied to the turn
// carrying the child's actual words, which is the more costly of the two
// to lose. This applies it.
//
// Three properties keep it honest:
//
//   1. **Only a transport failure retries.** A 4xx/5xx is a decision the
//      server actually made; repeating it just asks to be refused twice.
//      `isNetworkFailure` is the same predicate the voice path uses.
//   2. **Only before anything has been shown.** Once a single chunk has
//      reached the caller, text is on screen and a retry would duplicate
//      it mid-sentence, so a failure after that point is final.
//   3. **Never past an abort.** A child who navigated away, or a turn
//      superseded by the next one, must not have a request quietly
//      reissued on their behalf.
//
// A silent connection IS retried. The server sends a keep-alive comment
// every 15 seconds for as long as it is working on a turn (sse-starlette's
// default ping, pinned by tests/test_tutor_stream_keepalive.py), and any
// byte, keep-alive included, restarts the silence timer. So TUTOR_SILENCE_MS
// of total silence means the connection is gone, not that the server is
// busy: nothing more can arrive on it, and asking again is the only way the
// child gets an answer. Reported from a real demo trace: headers arrived,
// then nothing at all for 60 seconds, and the turn simply failed. A stall is
// still final once any chunk has been shown, like every other failure.
//
// A stream that ENDS without its `done` event is retried the same way, for
// the same reason (StreamTruncatedError): before anything was shown, the
// turn simply never arrived; after, the reader is told the connection dropped.
//
// The retries have to outlast a dead zone, not just a blip. Three attempts
// 600ms apart gave up within about two seconds, which is shorter than a
// lift, a tunnel or a cellular handoff. The waits below double from one
// second and stop after about 25 seconds in all (TUTOR_RETRY_BUDGET_MS,
// measured from the first failure). When the browser says it is offline
// there is no point knocking, so the next attempt waits for the `online`
// event instead, inside the same budget.
export const TUTOR_RETRY_DELAYS_MS: readonly number[] = [1_000, 2_000, 4_000, 8_000, 10_000]
export const TUTOR_RETRY_BUDGET_MS = TUTOR_RETRY_DELAYS_MS.reduce((sum, ms) => sum + ms, 0)
const TUTOR_MAX_ATTEMPTS = TUTOR_RETRY_DELAYS_MS.length + 1
// Two missed keep-alives plus slack.
const TUTOR_SILENCE_MS = 35_000

function browserSaysOffline(): boolean {
  return typeof navigator !== 'undefined' && navigator.onLine === false
}

/** Resolves true once the browser reports it is back online, or false if it
 *  is still offline when `ms` runs out. Cancellable like retryPause. */
function waitForOnline(ms: number, signal?: AbortSignal): Promise<boolean> {
  return new Promise((resolve, reject) => {
    if (!browserSaysOffline()) {
      resolve(true)
      return
    }
    const cleanup = () => {
      clearTimeout(timer)
      if (typeof window !== 'undefined') window.removeEventListener('online', onOnline)
      signal?.removeEventListener('abort', abort)
    }
    const onOnline = () => { cleanup(); resolve(true) }
    const abort = () => { cleanup(); reject(new DOMException('Aborted', 'AbortError')) }
    const timer = setTimeout(() => { cleanup(); resolve(!browserSaysOffline()) }, ms)
    if (typeof window !== 'undefined') window.addEventListener('online', onOnline)
    signal?.addEventListener('abort', abort, { once: true })
    if (signal?.aborted) abort()
  })
}

// Bounds response headers (and short JSON bodies), not a whole SSE session.
// A deadline is ambiguous: the server may already be working, so never retry it.
export async function withRequestDeadline<T>(
  operation: (signal: AbortSignal) => Promise<T>, signal?: AbortSignal, ms = 30_000,
): Promise<T> {
  const controller = new AbortController()
  let timer: ReturnType<typeof setTimeout> | undefined
  let abort: () => void = () => {}
  const canceled = new Promise<never>((_, reject) => {
    abort = () => {
      reject(new DOMException('Aborted', 'AbortError'))
      controller.abort()
    }
    signal?.addEventListener('abort', abort, { once: true })
    timer = setTimeout(() => {
      reject(new Error('Request timed out'))
      controller.abort()
    }, ms)
  })
  try {
    if (signal?.aborted) throw new DOMException('Aborted', 'AbortError')
    return await Promise.race([canceled, operation(controller.signal)])
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', abort)
  }
}

/** A cancellable pause, so a retry delay can't outlive the turn it belongs to. */
function retryPause(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const abort = () => {
      clearTimeout(timer)
      reject(new DOMException('Aborted', 'AbortError'))
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', abort)
      resolve()
    }, ms)
    signal?.addEventListener('abort', abort, { once: true })
    if (signal?.aborted) abort()
  })
}

// How long a gap between consecutive SSE chunks this client will tolerate
// before giving up on the stream. The backend has its own matching
// server-side stall guard (core/sse_utils.py) that normally closes a
// stuck stream with a clean, recoverable error chunk well before this —
// this is the client's own backstop for the case that guard can't catch:
// a network path that goes silent without properly closing the
// connection (a black-holed proxy, a dropped wifi/cellular handoff),
// where the server-side fix alone can't help since the server itself may
// still think it's fine. Without this, reader.read() below just waits
// forever with nothing to time it out, and the send button spins
// indefinitely with no way to recover short of reloading the page.
const SSE_STALL_TIMEOUT_MS = 60_000

export class StreamStallError extends Error {}
export { StreamTruncatedError }

// The voice events stream gets a much shorter silence limit than a chat
// turn: the server pings it every 3 seconds (routers/voice.py), so ten
// seconds of nothing is three missed pings and a connection that is gone.
// Noticing that in 10s rather than 60 is what lets a lost stream fall back
// to a one-shot upload of the child's answer while they are still waiting.
export const VOICE_EVENTS_SILENCE_MS = 10_000

// homeschool-api's routers/voice.py `_MAX_AUDIO_BYTES`. The recorder stores
// 16kHz 16-bit mono (32,000 bytes a second), so the 300-second ceiling
// is 9,600,044 bytes with its header, under this 10,485,760. transcribeAudio checks anyway rather
// than uploading a file the server is certain to refuse.
export const MAX_TRANSCRIBE_UPLOAD_BYTES = 10 * 1024 * 1024

/** Shared line-buffered SSE parser used by the tutor, sandbox, diagnostic,
 *  and voice-streaming chat streams — generic over the event shape since
 *  the voice stream (VoiceStreamEvent) and tutor chat stream (StreamChunk)
 *  differ, but both are a sequence of plain-JSON "data: " lines ending in
 *  a {type: 'done'} sentinel. A body that ends without that sentinel
 *  throws StreamTruncatedError rather than ending quietly, so half an
 *  answer can never pass for a whole one. */
async function* parseSSEStream<T extends { type: string }>(res: Response, signal?: AbortSignal, silenceMs = SSE_STALL_TIMEOUT_MS): AsyncGenerator<T> {
  const reader = res.body!.getReader()
  const cancel = () => { reader.cancel().catch(() => {}) }
  signal?.addEventListener('abort', cancel, { once: true })
  const decoder = new TextDecoder()
  let buffer = ''

  try {
    while (true) {
      if (signal?.aborted) throw new DOMException('Aborted', 'AbortError')
      let timeoutId: ReturnType<typeof setTimeout>
      const stallTimeout = new Promise<never>((_, reject) => {
        timeoutId = setTimeout(() => reject(new StreamStallError("Bede's connection stalled. Please try again.")), silenceMs)
      })
      let done: boolean, value: Uint8Array | undefined
      try {
        ;({ done, value } = await Promise.race([reader.read(), stallTimeout]))
      } finally {
        clearTimeout(timeoutId!)
      }
      if (signal?.aborted) throw new DOMException('Aborted', 'AbortError')
      // The body ended. Read whatever is left of the last line (a final
      // `done` with no trailing newline is still a complete stream), and if
      // that was not the sentinel, the stream was cut off in transit.
      buffer += done ? decoder.decode() : decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = done ? '' : (lines.pop() ?? '')
      for (const line of lines) {
        if (!line.startsWith('data: ')) continue
        const jsonStr = line.slice(6).trim()
        if (!jsonStr) continue
        try {
          const chunk: T = JSON.parse(jsonStr)
          yield chunk
          if (chunk.type === 'done') return
        } catch {
          // skip malformed chunk
        }
      }
      if (done) throw new StreamTruncatedError()
    }
  } finally {
    signal?.removeEventListener('abort', cancel)
    cancel()
  }
}

// The visitor's own device calendar date (YYYY-MM-DD), computed fresh at
// each request — mirrors homeschool-tutor/src/store/sessionStore.ts's
// deriveLocalDate. Sent as local_date so the backend's weekly poetry/prayer
// rotation (services/poetry_catalog.py, services/prayer_catalog.py) picks
// the week the VISITOR's calendar is on, not the server's — otherwise a
// server running in a different timezone (typically UTC) could show a
// different week's poem near a Sunday/Monday boundary in the visitor's own
// timezone. getFullYear/getMonth/getDate (not toISOString, which converts
// to UTC first) — the same local-vs-UTC distinction that bug is about.
export function deriveLocalDate(): string {
  const now = new Date()
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

export type TimeOfDay = 'morning' | 'afternoon' | 'evening'

// Mirrors homeschool-tutor/src/store/sessionStore.ts's deriveTimeOfDay —
// see that file's comment for the exact hour boundaries and why Bede's
// greeting/prayer framing needs this. Unlike deriveLocalDate above, this
// is meant to be called ONCE per session (DemoFlow derives it from
// sessionStartRef, the same stable timestamp already used for the
// session's hard-stop/break rules) rather than fresh per request — a
// session that happens to run past an hour boundary should keep
// greeting/framing itself the way it opened, not flip mid-session.
export function deriveTimeOfDay(date: Date): TimeOfDay {
  const hour = date.getHours()
  if (hour < 12) return 'morning'
  if (hour < 17) return 'afternoon'
  return 'evening'
}

export async function* streamTutorChat(
  token: string,
  config: SessionConfig,
  subject: Subject,
  history: ChatMessage[],
  childMessage: string,
  drawingImageDataUrl: string | null,
  signal?: AbortSignal,
  timeOfDay?: TimeOfDay | null,
  previousSubject?: Subject | null,
): AsyncGenerator<StreamChunk> {
  const localDate = deriveLocalDate()
  // The debug panel is the only way a report like "greeting doesn't match
  // the time of day" or "wrong week's poem" can actually be diagnosed
  // remotely — neither value was ever traced anywhere before, so a family
  // hitting either had no way to show what the client thought "now" was.
  logDebug(`streamTutorChat local_date=${localDate} local_time_of_day=${timeOfDay ?? 'null'}`)
  // See TUTOR_MAX_ATTEMPTS above for why this loop exists and what it
  // deliberately will not retry.
  // Set at the first retryable failure: the whole retry budget runs from there.
  let retryDeadline: number | undefined
  for (let attempt = 1; ; attempt++) {
    // Set before the first yield, so a failure that arrives after the visitor
    // has already seen part of Bede's reply is final rather than restarting
    // the sentence they are mid-way through reading.
    let delivered = false
    try {
      const res = await withRequestDeadline((requestSignal) => fetch(`${apiBase()}/tutor/chat`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          session_config: config,
          current_subject: subject,
          conversation_history: history,
          child_message: childMessage,
          drawing_image: drawingImageDataUrl ? stripDataUrlPrefix(drawingImageDataUrl) : null,
          local_date: localDate,
          local_time_of_day: timeOfDay ?? null,
          // The subject the visitor just came from, so Bede marks the change
          // instead of greeting them again (TutorRequest.previous_subject).
          previous_subject: previousSubject ?? null,
        }),
        signal: requestSignal,
      }), signal, SSE_STALL_TIMEOUT_MS)

      if (res.status === 401) throw new TrialSessionEndedError('Your session has ended. Generate a new code to keep going.')
      if (!res.ok) throw new Error('Tutor request failed. Check your connection.')

      for await (const chunk of parseSSEStream<StreamChunk>(res, signal, TUTOR_SILENCE_MS)) {
        delivered = true
        yield chunk
      }
      return
    } catch (err) {
      const retryable = isNetworkFailure(err) || err instanceof StreamStallError || err instanceof StreamTruncatedError
      if (delivered || attempt >= TUTOR_MAX_ATTEMPTS || signal?.aborted || !retryable) {
        throw err
      }
      retryDeadline ??= Date.now() + TUTOR_RETRY_BUDGET_MS
      const remaining = retryDeadline - Date.now()
      if (remaining <= 0) throw err
      const why = err instanceof StreamStallError ? 'a silent connection'
        : err instanceof StreamTruncatedError ? 'a stream cut off before it finished'
        : 'network failure'
      if (browserSaysOffline()) {
        logDebug(`streamTutorChat offline after ${why} (attempt ${attempt}/${TUTOR_MAX_ATTEMPTS}); waiting up to ${remaining}ms for the connection to return`)
        if (!(await waitForOnline(remaining, signal))) throw err
      } else {
        const wait = Math.min(TUTOR_RETRY_DELAYS_MS[attempt - 1], remaining)
        logDebug(`streamTutorChat retrying after ${why} (attempt ${attempt}/${TUTOR_MAX_ATTEMPTS}, waiting ${wait}ms)`)
        await retryPause(wait, signal)
      }
    }
  }
}

/**
 * Preview of the parent-only "Ask Bede" sandbox (direct answers, not
 * Socratic, free topic-switching) — reachable from the demo-code session,
 * since it needs the same server-side session that gates the regular demo
 * chat. Nothing said here is saved server-side either — see
 * homeschool-api/routers/sandbox.py's /demo-chat.
 */
export async function* streamSandboxDemoChat(
  token: string,
  history: ChatMessage[],
  message: string,
  customInstructions: string,
  signal?: AbortSignal
): AsyncGenerator<StreamChunk> {
  const res = await fetch(`${apiBase()}/sandbox/demo-chat`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({
      conversation_history: history,
      message,
      custom_instructions: customInstructions,
    }),
    signal,
  })

  if (res.status === 401) throw new TrialSessionEndedError('Your session has ended. Generate a new code to keep going.')
  if (!res.ok) throw new Error('Sandbox request failed. Check your connection.')

  yield* parseSSEStream<StreamChunk>(res)
}

// ── Diagnostic preview (demo-scoped, no separate login) ───────────────────────
//
// Reachable with the exact same demo_code token the current session
// already has — no separate login, same precedent as the "Ask Bede"
// sandbox preview. See routers/diagnostic.py. Single-session only: nothing
// here survives past that demo code's own lifetime, same as everything
// else about it.

export type MasteryLevel = 'gap' | 'developing' | 'secure'

export interface SkillMasteryView {
  skill_id: string
  label: string
  domain: string
  grade_band: string
  probability: number
  level: MasteryLevel
}

export interface DomainMasteryView {
  domain: string
  average_probability: number
  level: MasteryLevel
  skills: SkillMasteryView[]
}

export interface MasteryProfileSummary {
  student_name: string
  subject_area: string
  evidence_count: number
  calibration: boolean
  domains: DomainMasteryView[]
  gaps: SkillMasteryView[]
  next_steps: SkillMasteryView[]
  updated_at: string
}

// Reads the backend's own detail message (routers/diagnostic.py's
// _require_diagnostic_quota — mentions the real contact info) rather than
// duplicating a hardcoded copy here that would silently drift out of sync
// the next time that message is updated server-side.
async function diagnosticQuotaError(res: Response): Promise<DiagnosticPreviewQuotaExceededError> {
  const body = await res.json().catch(() => ({}))
  return new DiagnosticPreviewQuotaExceededError(
    body.detail || "You've reached the diagnostic preview limit for this demo."
  )
}

/** One completed activity, aggregated per skill — the same shape the real
 *  app's Progress page renders (homeschool-api's
 *  services/diagnostic/activity.summarize_records builds both). */
export interface DemoWorkLedgerSkill {
  skill_id: string
  label: string
  subject_area: string
  completed: number
  unaided: number
  with_a_hint: number
  with_help: number
  scored: number
  quality: { adequate: number; proficient: number; exemplary: number }
  distinction: { expected: number; noteworthy: number; original: number }
  speed: { deliberate: number; steady: number; brisk: number }
  last_worked: string | null
}

export interface DemoWorkLedger {
  student_name: string
  since_days: number
  total: number
  skills: DemoWorkLedgerSkill[]
  initiative: {
    scored_activities: number
    exemplary: number
    beyond_the_task: number
    brisk: number
    standout_skills: { skill_id: string; label: string }[]
  }
}

/**
 * What this demo session has actually finished so far.
 *
 * Deliberately NOT quota-gated the way fetchDiagnosticSummary above is —
 * see routers/diagnostic.py's get_demo_activity. This reads the visitor's
 * own work from minutes ago; charging a preview use for it would be
 * charging for the receipt. 404 (nothing completed yet) returns null so
 * the caller renders nothing rather than an empty card.
 */
export async function fetchDemoActivity(token: string): Promise<DemoWorkLedger | null> {
  const res = await fetch(`${apiBase()}/diagnostic/demo/activity`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (res.status === 404) return null
  if (res.status === 401) throw new TrialSessionEndedError('This demo session has ended.')
  if (!res.ok) return null
  return res.json()
}

export async function fetchDiagnosticSummary(token: string): Promise<MasteryProfileSummary | null> {
  const res = await fetch(`${apiBase()}/diagnostic/summary`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (res.status === 404) return null
  if (res.status === 401) throw new TrialSessionEndedError('This diagnostic session has ended.')
  if (res.status === 429) throw await diagnosticQuotaError(res)
  if (!res.ok) throw new Error('Could not load the mastery summary right now.')
  return res.json()
}

export async function* streamDiagnosticChat(
  token: string,
  history: ChatMessage[],
  message: string,
  signal?: AbortSignal
): AsyncGenerator<StreamChunk> {
  const res = await fetch(`${apiBase()}/diagnostic/chat`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ conversation_history: history, message }),
    signal,
  })

  if (res.status === 401) throw new TrialSessionEndedError('This diagnostic session has ended.')
  if (res.status === 429) throw await diagnosticQuotaError(res)
  if (!res.ok) throw new Error('Diagnostic chat request failed. Check your connection.')

  yield* parseSSEStream<StreamChunk>(res)
}

// Orator's Studio in the public demo: the household app's library and word
// comparison, read from this demo session's own settings. The attempt is
// compared in memory and dropped, and no rehearsal is ever recorded, so
// `finish` makes no request at all.
async function demoOratorFetch<T>(token: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${apiBase()}/orators-studio/demo${path}`, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  if (!res.ok) throw new Error("Orator's Studio could not complete that step.")
  return res.json()
}

export const fetchDemoOratorStatus = (token: string) =>
  demoOratorFetch<StudioStatus>(token, '/status')

export function demoOratorTransport(token: string): OratorTransport {
  return {
    passages: () => demoOratorFetch(token, '/passages'),
    passage: (id) => demoOratorFetch<StudioPassage>(token, `/passages/${encodeURIComponent(id)}`),
    compare: (id, turn, text, ownText) => demoOratorFetch<Comparison>(token, '/compare', {
      passage_id: id, turn, text, ...(ownText === undefined ? {} : { own_text: ownText }),
    }),
    finish: async () => ({ recorded: false }),
    ownPassage: (text, faith) => demoOratorFetch<OwnPassageResult>(token, '/own-passage', { text, prayer_or_scripture: faith }),
    readFile: (kind, b64) => demoOratorFetch<OwnFileResult>(token, '/own-passage/file', { kind, content_base64: b64 }),
  }
}
