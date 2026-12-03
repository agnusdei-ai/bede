/**
 * Orator's Studio: the client half of homeschool-api/routers/orators_studio.py.
 * An attempt's words are sent to be lined up with the passage and are never
 * kept. A finished rehearsal is recorded for the parent (which passage, and
 * that it was rehearsed), except prayer, Scripture and devotional verse,
 * which the server never records.
 */
import { jsonCaller, who } from './jsonCaller'
import type {
  Comparison, OratorTransport, Rehearsal, StudioPassage, StudioPassageSummary, StudioStatus,
} from './oratorsStudioTypes'

export * from './oratorsStudioTypes'

const BASE = '/api/orators-studio'

const call = jsonCaller(BASE, "Orator's Studio")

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

/** The household transport: the learner's own routes. */
export const householdOratorTransport = (token: string, student: string): OratorTransport => ({
  passages: () => fetchOratorPassages(token, student),
  passage: (id) => fetchOratorPassage(token, student, id),
  compare: (id, turn, text) => compareAttempt(token, student, id, turn, text),
  finish: (id, rehearsalId) => finishRehearsal(token, student, id, rehearsalId),
})
