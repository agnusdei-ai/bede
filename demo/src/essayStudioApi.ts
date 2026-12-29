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
import type { Subject } from './essayShared'
import { ParentalConsentRequiredError } from './essayShared'
import { ApiRequestError } from './essayShared'

import { DEMO_ESSAY_BASE } from './essayShared'
const BASE = DEMO_ESSAY_BASE
/** Where one learner's routes live. The public demo's mirror of this file
 * differs in this line only: its routes are the demo visitor's own, under
 * `/essay-studio/demo` (demo/src/essayParity.test.ts). */
const root = (_studentName: string) => BASE

export type EssayExercise = 'fable' | 'narrative' | 'description' | 'refutation' | 'thesis'
export type EssayStage = 'task' | 'model' | 'position' | 'plan' | 'draft' | 'examine' | 'revise' | 'reflect'
export const ESSAY_STAGES: EssayStage[] = ['task', 'model', 'position', 'plan', 'draft', 'examine', 'revise', 'reflect']
export type EssayStatus = 'active' | 'finished' | 'set_aside' | 'archived'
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
  /** The exercise the ladder suggests next, when offered. Never a level. */
  suggested?: EssayExercise | null
  /** Grades 3-5 not yet confirmed ready to write: narration in the lessons. */
  narration_first?: boolean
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
  /** Grades 3-5 creative composition (docs/ESSAY_STUDIO.md). */
  grammar_stage?: boolean
  exercise_label?: string
  /** Whether the student has marked the model read (grades 3-5). */
  model_read?: boolean
  /** Fixed prompts authored in code; empty when working independently. */
  structure_labels?: string[]
  starting_ideas?: string[]
  /** The fable's first step: tell the model back. */
  tell_back_prompt?: string | null
  /** "Read it again": read it aloud yourself; Bede plays no audio. */
  read_aloud_prompt?: string | null
  /** An optional reflection after a story; never required. */
  optional_follow_up?: string | null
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
  /** Grades 3-5: the student marked the model read. */
  model_read?: boolean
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
  // `redirect`: the ordinary "back to the lesson" line, not a supportive reply.
  | { safeguarding: true; message: string; redirect?: true; coaching?: undefined }

/** The finished essay, with the same supportive message coaching gives when
 *  the writing may hold a disclosure. Only this one reply carries it. */
export type EssayFinished = EssayDraft & { safeguarding?: true; message?: string }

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
  const res = await fetch(`${root(studentName)}${path}`, {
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
  call<EssayFinished>(token, studentName, `/drafts/${encodeURIComponent(draftId)}/complete`, { method: 'POST' })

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

/** The student's own "More help" or "Try it myself". Answers with the fixed
 *  prompts to show, never a level. */
export const stepEssaySupport = (token: string, studentName: string, draftId: string,
  direction: 'more_help' | 'try_myself') =>
  call<{ structure_labels: string[]; starting_ideas: string[] }>(token, studentName,
    `/drafts/${encodeURIComponent(draftId)}/support`, { method: 'POST', body: JSON.stringify({ direction }) })

/** Parent only: archive, the usual way to put an essay away. */
export const archiveEssayDraft = (token: string, studentName: string, draftId: string) =>
  call<EssayDraftSummary>(token, studentName, `/drafts/${encodeURIComponent(draftId)}/archive`, { method: 'POST' })

/** Parent only: undo an archive. */
export const restoreEssayDraft = (token: string, studentName: string, draftId: string) =>
  call<EssayDraftSummary>(token, studentName, `/drafts/${encodeURIComponent(draftId)}/restore`, { method: 'POST' })

export type EssaySupportLevel = 'modeled' | 'guided' | 'independent'

export type EssayRatingWord = 'not_yet' | 'developing' | 'secure'

export interface EssayProposalPart { part: string; quote: string; observation: string }

export interface EssayProposal {
  id: string
  draft_id: string
  status: 'pending' | 'approved' | 'edited' | 'rejected'
  created_at: string
  title: string
  exercise_label: string
  /** The student's own words, shown beside the parts. */
  text: string
  proposal: {
    parts: EssayProposalPart[]
    ratings: Record<string, EssayRatingWord>
    secure: boolean
    support: EssaySupportLevel
    band: string
    exercise: EssayExercise
  }
  decision: null | {
    status: string
    by_role: string
    decided_at: string
    /** The household calendar day it was decided on (the approver's zone). */
    day?: string
    /** What the parent approved, in words. Absent for a rejection. */
    final?: null | {
      ratings: Record<string, EssayRatingWord>
      secure: boolean
      support: EssaySupportLevel | null
    }
    edits: Record<string, { proposed: unknown; chosen: unknown }>
    counted: boolean
    applied: { composition: boolean; argument: boolean }
  }
}

/** Parent only: Bede's proposed readings, newest first. */
export const listEssayProposals = (token: string, studentName: string) =>
  call<{ proposals: EssayProposal[] }>(token, studentName, '/proposals')

/** Parent only: ask Bede again for a reading of a finished piece. */
export const requestEssayProposal = (token: string, studentName: string, draftId: string) =>
  call<{ id: string; status: string }>(token, studentName, `/drafts/${encodeURIComponent(draftId)}/proposal`,
    { method: 'POST' })

export interface EssayDecisionRequest {
  action: 'accept' | 'edit' | 'reject'
  ratings?: Record<string, EssayRatingWord>
  /** The approver's time zone, so "a day" is the household's calendar day. */
  time_zone?: string
  secure?: boolean
  support?: EssaySupportLevel
}

/** Parent only: accept, edit or reject, once. */
export const decideEssayProposal = (token: string, studentName: string, proposalId: string,
  body: EssayDecisionRequest) =>
  call<{ id: string; status: string }>(token, studentName, `/proposals/${encodeURIComponent(proposalId)}/decision`,
    { method: 'POST', body: JSON.stringify(body) })

export interface EssaySupportView {
  band: string
  ladder: { index: number; band: string; exercise: EssayExercise; label: string; secure: boolean }[]
  rung: number
  inferred_rung: number
  support: EssaySupportLevel
  inferred_support: EssaySupportLevel
  override: { support?: EssaySupportLevel; rung?: number } | null
  offered: EssayExercise[]
  can_override: boolean
}

/** Parent only: where the student is and what support Essay Studio gives. */
export const getEssaySupport = (token: string, studentName: string) =>
  call<EssaySupportView>(token, studentName, '/support')

/** Parent only: the override (nulls go back to what approved work suggests). */
export const setEssaySupport = (token: string, studentName: string,
  body: { support?: EssaySupportLevel | null; rung?: number | null }) =>
  call<EssaySupportView>(token, studentName, '/support', { method: 'PUT', body: JSON.stringify(body) })
