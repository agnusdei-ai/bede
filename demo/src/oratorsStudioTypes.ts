/**
 * Orator's Studio wire types and the transport the screen talks through.
 * The household app's transport is services/oratorsStudioApi.ts; the public
 * demo's is demo/src/api.ts's demoOratorTransport. demo/src/oratorsStudioTypes.ts
 * is this file byte for byte (demo/src/oratorsParity.test.ts).
 */
export type PassageKind = 'shakespeare' | 'scene' | 'poem' | 'prayer' | 'scripture' | 'parent' | 'own'

export interface StudioPassageSummary {
  id: string
  title: string
  source: string
  kind: PassageKind
  lang: 'en' | 'es' | 'la'
  /** The parts of a scene; empty for a passage with one speaker. */
  parts: string[]
  /** Whether the word comparison is offered (never for prayer or Scripture). */
  checks: boolean
  /** Whether the memorization aids are offered (not for a prayer, which is
   * shown in full for the child to pray with Bede reading along). */
  aids: boolean
  lines: number
}

export interface StudioTurn {
  /** null for a passage with one speaker; "All" is said by every part. */
  speaker: string | null
  lines: string[]
}

export interface StudioPassage extends StudioPassageSummary {
  note: string
  turns: StudioTurn[]
}

export type WordStatus = 'said' | 'missed' | 'swapped' | 'added'

export interface ComparedWord {
  word: string
  status: WordStatus
  /** What was heard in this word's place, for a swapped word. */
  heard?: string
}

/** Each line of the turn, word by word. Deliberately nothing else: no count,
 * no score, no percentage. */
export interface Comparison {
  lines: ComparedWord[][]
  heard_nothing: boolean
  /** False when the turn was too long to line up in full: only its opening
   * was checked. */
  checked_all?: boolean
}

/** As long as an attempt may be (the server cuts anything longer). */
export const MAX_ATTEMPT_CHARS = 4000

/** Add a newly heard stretch to what is already in the box, never past the
 * length the server checks. */
export function appendHeard(prev: string, heard: string): string {
  const next = heard.trim()
  if (!next) return prev
  const joined = prev.trim() ? `${prev.trim()} ${next}` : next
  return joined.slice(0, MAX_ATTEMPT_CHARS)
}

export interface StudioStatus {
  available: boolean
  reason: 'grade' | 'subject' | null
}

export interface Rehearsal {
  passage_id: string
  title: string
  at: string
}

/** The student's own passage, as the server answers it: the passage, or the
 * safeguarding reply instead. */
export interface OwnPassageResult {
  passage?: StudioPassage
  safeguarding?: boolean
  message?: string
}

/** The kinds of file a student may add for their own passage. */
export type OwnFileKind = 'txt' | 'pdf' | 'image'

/** A file's words for the student to check, or a refusal to show them. */
export interface OwnFileResult {
  text?: string
  refused?: boolean
  safeguarding?: boolean
  message?: string
}

/** What the screen showed for one check, for the grown-ups' observation
 * (docs/DECISIONS.md entry 56). The household server keeps it only while its
 * mastery trace is on; the demo's transport ignores it. Never the attempt. */
export interface CheckMeta {
  aid: 'full' | 'first_letters' | 'blanks' | 'hidden'
  linesShown: number
  mode: 'spoken' | 'typed'
  rehearsalId: string
}

/** What the screen needs from the server. The household transport records a
 * finished rehearsal for the parent; the demo's records nothing. A student's
 * own passage is never stored, so its text goes with each check. */
export interface OratorTransport {
  passages: () => Promise<{ suggested: string | null; passages: StudioPassageSummary[] }>
  passage: (passageId: string) => Promise<StudioPassage>
  compare: (passageId: string, turn: number, text: string, ownText?: string, meta?: CheckMeta) => Promise<Comparison>
  finish: (passageId: string, rehearsalId: string) => Promise<{ recorded: boolean }>
  ownPassage: (text: string, prayerOrScripture: boolean) => Promise<OwnPassageResult>
  readFile: (kind: OwnFileKind, contentBase64: string) => Promise<OwnFileResult>
}
