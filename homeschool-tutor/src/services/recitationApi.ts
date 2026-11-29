/**
 * Shakespeare recitation in Art & Music: the client half of
 * homeschool-api/routers/recitation.py. An attempt's text is sent to be
 * counted and is never kept; only the word count is recorded, for the parent.
 */
import { ApiRequestError } from '../utils/requestFailure'

const BASE = '/api/recitation'

export interface PassageSummary {
  id: string
  title: string
  play: string
  speaker: string
  act: number
  scene: number
  lines: number
  note: string
}

export interface Passage extends PassageSummary {
  text: string[]
  first_line: number
  last_line: number
}

export interface RecallResult {
  recalled: number
  total: number
  /** One flag per word of each line: was it said back. */
  lines: boolean[][]
  recorded: boolean
}

export interface RecitationAttempt {
  passage_id: string | null
  title: string
  play: string | null
  words_recalled: number | null
  words_total: number | null
  at: string
}

async function call<T>(token: string, path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}`, ...(init?.headers ?? {}) },
  })
  if (!res.ok) throw new ApiRequestError(res.status, `Recitation request failed (${res.status})`)
  return res.json() as Promise<T>
}

const who = (name: string) => encodeURIComponent(name)

export const fetchPassages = (token: string, grade: string) =>
  call<{ default: string; passages: PassageSummary[] }>(token, `/passages?grade=${encodeURIComponent(grade)}`)

export const fetchPassage = (token: string, student: string) =>
  call<Passage>(token, `/${who(student)}/passage`)

export const checkAttempt = (token: string, student: string, passageId: string,
  phase: 'together' | 'your_turn', text: string) =>
  call<RecallResult>(token, `/${who(student)}/attempts`, {
    method: 'POST', body: JSON.stringify({ passage_id: passageId, phase, text }),
  })

export const fetchRecitationHistory = (token: string, student: string) =>
  call<{ attempts: RecitationAttempt[] }>(token, `/${who(student)}/history`)
