/**
 * Orator's Studio: the client half of homeschool-api/routers/orators_studio.py.
 * An attempt's words are sent to be lined up with the passage and are never
 * kept. A finished rehearsal is recorded for the parent (which passage, and
 * that it was rehearsed), except prayer, Scripture and devotional verse,
 * which the server never records.
 */
import { ApiRequestError } from '../utils/requestFailure'

const BASE = '/api/orators-studio'

export type PassageKind = 'shakespeare' | 'scene' | 'poem' | 'prayer' | 'scripture' | 'parent'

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

async function call<T>(token: string, path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}`, ...(init?.headers ?? {}) },
  })
  if (!res.ok) throw new ApiRequestError(res.status, `Orator's Studio request failed (${res.status})`)
  return res.json() as Promise<T>
}

const who = (name: string) => encodeURIComponent(name)

export const fetchOratorStatus = (token: string, student: string) =>
  call<StudioStatus>(token, `/${who(student)}/status`)

export const fetchOratorPassages = (token: string, student: string) =>
  call<{ suggested: string | null; passages: StudioPassageSummary[] }>(token, `/${who(student)}/passages`)

export const fetchOratorPassage = (token: string, student: string, passageId: string) =>
  call<StudioPassage>(token, `/${who(student)}/passages/${encodeURIComponent(passageId)}`)

export const compareAttempt = (token: string, student: string, passageId: string, turn: number, text: string) =>
  call<Comparison>(token, `/${who(student)}/compare`, {
    method: 'POST', body: JSON.stringify({ passage_id: passageId, turn, text }),
  })

export const finishRehearsal = (token: string, student: string, passageId: string, rehearsalId: string) =>
  call<{ recorded: boolean }>(token, `/${who(student)}/rehearsals`, {
    method: 'POST', body: JSON.stringify({ passage_id: passageId, rehearsal_id: rehearsalId }),
  })

export const fetchOratorHistory = (token: string, student: string) =>
  call<{ rehearsals: Rehearsal[] }>(token, `/${who(student)}/history`)
