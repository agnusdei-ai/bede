/**
 * Essay Studio: the client half of the routes in docs/ESSAY_STUDIO.md.
 *
 * Every route lives under `/essay-studio/{student_name}`. The types below
 * follow that document's API section exactly; change them there first.
 *
 * A refused request throws `EssayStudioError` (an `ApiRequestError`, so
 * `describeFailure` still reads it by status) carrying the server's
 * `detail.code` and, where the server sends them, the current version or the
 * unfinished draft. A collection request refused until a parent finishes the
 * consent step throws the shared `ParentalConsentRequiredError`.
 */
import type { Subject } from '../types'
import { ParentalConsentRequiredError } from './api'
import { ApiRequestError } from '../utils/requestFailure'

const BASE = '/api/essay-studio'

export type EssayExercise = 'narrative' | 'refutation' | 'thesis'
export type EssayStage = 'task' | 'model' | 'position' | 'plan' | 'draft' | 'examine' | 'revise' | 'reflect'
export const ESSAY_STAGES: EssayStage[] = ['task', 'model', 'position', 'plan', 'draft', 'examine', 'revise', 'reflect']
export type EssayStatus = 'active' | 'finished'
export type EssayPersistence = 'saved' | 'session'
export type EssayTier = 'form' | 'reasoning' | 'audience'

export interface EssayExerciseOption {
  id: EssayExercise
  label: string
}

export interface EssayDraftSummary {
  id: string
  title: string
  exercise: EssayExercise
  stage: EssayStage
  status: EssayStatus
  word_count: number
  updated_at: string
}

export interface EssayStudioStatus {
  available: boolean
  reason: 'grade' | 'subject' | 'role' | null
  persistence: EssayPersistence
  stage_band: 'logic' | 'rhetoric' | null
  exercises: EssayExerciseOption[]
  active: EssayDraftSummary | null
}

export interface EssayCoaching {
  draft_version: number
  created_at: string
  stage: EssayStage
  formative: true
  criterion: string
  label: string
  tier: EssayTier
  note: string
  question: string
  analysis: { word_count: number; paragraph_count: number; sentence_count: number }
}

export interface EssayCriterion {
  id: string
  label: string
  tier: EssayTier
}

export interface EssayDraft {
  id: string
  subject: Subject
  exercise: EssayExercise
  prompt: string
  title: string
  stage: EssayStage
  status: EssayStatus
  model_source: string
  model_observation: string
  position: string
  opposing_view: string
  plan: string[]
  text: string
  reflection: string
  next_step: string | null
  version: number
  word_count: number
  paragraph_count: number
  typed_chars: number
  pasted_chars: number
  coaching: EssayCoaching | null
  reflect_questions: string[]
  uses_opposing_view: boolean
  criteria: EssayCriterion[]
  persistence: EssayPersistence
  created_at: string
  updated_at: string
}

/** The student's own writing fields: everything a save may carry. */
export interface EssayFields {
  model_source: string
  model_observation: string
  position: string
  opposing_view: string
  plan: string[]
  text: string
  reflection: string
}
export const ESSAY_FIELD_NAMES: (keyof EssayFields)[] = [
  'model_source', 'model_observation', 'position', 'opposing_view', 'plan', 'text', 'reflection',
]

export interface EssaySaveRequest extends Partial<EssayFields> {
  version: number
  stage?: EssayStage
  /** Characters typed since the last save (an increment, not a total). */
  typed_chars?: number
  /** Characters pasted since the last save (an increment, not a total). */
  pasted_chars?: number
}

export interface EssaySaveResult {
  version: number
  updated_at: string
  persistence: EssayPersistence
}

export type EssayCoachResult =
  | { coaching: EssayCoaching; safeguarding?: undefined }
  | { safeguarding: true; message: string; coaching?: undefined }

/** Limits stated in docs/ESSAY_STUDIO.md; the server enforces them too. */
export const ESSAY_MAX_CHARS = 20_000
export const ESSAY_MAX_PLAN_POINTS = 6

/** A request the Essay Studio routes refused. */
export class EssayStudioError extends ApiRequestError {
  /** `detail.code` from the server, e.g. "version_conflict". */
  readonly code: string | null
  /** For a 409 version conflict: the version the server holds now. */
  readonly currentVersion: number | null
  /** For a 409 active_draft_exists: the unfinished draft. */
  readonly active: EssayDraftSummary | null

  constructor(status: number, code: string | null, currentVersion: number | null = null, active: EssayDraftSummary | null = null) {
    super(status, code ?? `essay studio ${status}`)
    this.name = 'EssayStudioError'
    this.code = code
    this.currentVersion = currentVersion
    this.active = active
  }
}

async function failure(res: Response): Promise<Error> {
  let detail: unknown = null
  try { detail = (await res.json())?.detail ?? null } catch { /* no body */ }
  const d = detail && typeof detail === 'object' ? detail as Record<string, unknown> : {}
  const code = typeof d.code === 'string' ? d.code : typeof d.error === 'string' ? d.error : null
  if (res.status === 403 && code === 'parental_consent_required') return new ParentalConsentRequiredError()
  const current = typeof d.current_version === 'number' ? d.current_version : null
  const active = d.active && typeof d.active === 'object' ? d.active as EssayDraftSummary : null
  return new EssayStudioError(res.status, code, current, active)
}

async function call<T>(token: string, studentName: string, path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}/${encodeURIComponent(studentName)}${path}`, {
    ...init,
    headers: {
      Authorization: `Bearer ${token}`,
      ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
      ...(init?.headers || {}),
    },
  })
  if (!res.ok) throw await failure(res)
  if (res.status === 204) return undefined as T
  return res.json() as Promise<T>
}

export const fetchEssayStatus = (token: string, studentName: string, subject: Subject) =>
  call<EssayStudioStatus>(token, studentName, `/status?subject=${encodeURIComponent(subject)}`)

export interface CreateEssayRequest {
  subject: Subject
  exercise: EssayExercise
  prompt: string
  replace?: boolean
  time_remaining_seconds?: number
}

export const createEssayDraft = (token: string, studentName: string, body: CreateEssayRequest) =>
  call<EssayDraft>(token, studentName, '/drafts', { method: 'POST', body: JSON.stringify(body) })

export const getActiveEssayDraft = (token: string, studentName: string) =>
  call<EssayDraft>(token, studentName, '/drafts/active')

export const getEssayDraft = (token: string, studentName: string, draftId: string) =>
  call<EssayDraft>(token, studentName, `/drafts/${encodeURIComponent(draftId)}`)

export const saveEssayDraft = (token: string, studentName: string, draftId: string, body: EssaySaveRequest) =>
  call<EssaySaveResult>(token, studentName, `/drafts/${encodeURIComponent(draftId)}`, {
    method: 'PUT',
    body: JSON.stringify(body),
  })

export const requestEssayCoaching = (token: string, studentName: string, draftId: string, version: number) =>
  call<EssayCoachResult>(token, studentName, `/drafts/${encodeURIComponent(draftId)}/coach`, {
    method: 'POST',
    body: JSON.stringify({ version }),
  })

export const completeEssayDraft = (token: string, studentName: string, draftId: string) =>
  call<EssayDraft>(token, studentName, `/drafts/${encodeURIComponent(draftId)}/complete`, { method: 'POST' })

/** A parent's list row: the summary plus how much was pasted in. */
export interface EssayParentDraftSummary extends EssayDraftSummary {
  pasted_chars: number
}

/** Parent only: every draft, finished ones included. */
export const listEssayDrafts = (token: string, studentName: string) =>
  call<{ drafts: EssayParentDraftSummary[]; persistence: EssayPersistence }>(token, studentName, '/drafts')

/** Parent only. */
export const deleteEssayDraft = (token: string, studentName: string, draftId: string) =>
  call<void>(token, studentName, `/drafts/${encodeURIComponent(draftId)}`, { method: 'DELETE' })
