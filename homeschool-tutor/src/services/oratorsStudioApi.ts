/**
 * Orator's Studio: the client half of homeschool-api/routers/orators_studio.py.
 * An attempt's words are sent to be lined up with the passage and are never
 * kept. A finished rehearsal is recorded for the parent (which passage, and
 * that it was rehearsed), except prayer, Scripture and devotional verse,
 * which the server never records.
 */
import { jsonCaller, who } from './jsonCaller'
import type {
  CheckMeta, Comparison, OratorTransport, OwnFileKind, OwnFileResult, OwnPassageResult, Rehearsal, StudioPassage,
  StudioPassageSummary, StudioStatus,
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

export const compareAttempt = (
  token: string, student: string, passageId: string, turn: number, text: string, ownText?: string,
  meta?: CheckMeta,
) =>
  call<Comparison>(token, `/${who(student)}/compare`, {
    method: 'POST',
    body: JSON.stringify({
      passage_id: passageId, turn, text, ...(ownText === undefined ? {} : { own_text: ownText }),
      ...(meta ? { aid: meta.aid, lines_shown: meta.linesShown, mode: meta.mode, rehearsal_id: meta.rehearsalId } : {}),
    }),
  })

export const makeOwnPassage = (token: string, student: string, text: string, prayerOrScripture = false) =>
  call<OwnPassageResult>(token, `/${who(student)}/own-passage`, {
    method: 'POST', body: JSON.stringify({ text, prayer_or_scripture: prayerOrScripture }),
  })

export const readOwnFile = (token: string, student: string, kind: OwnFileKind, contentBase64: string) =>
  call<OwnFileResult>(token, `/${who(student)}/own-passage/file`, {
    method: 'POST', body: JSON.stringify({ kind, content_base64: contentBase64 }),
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
  compare: (id, turn, text, ownText, meta) => compareAttempt(token, student, id, turn, text, ownText, meta),
  finish: (id, rehearsalId) => finishRehearsal(token, student, id, rehearsalId),
  ownPassage: (text, faith) => makeOwnPassage(token, student, text, faith),
  readFile: (kind, b64) => readOwnFile(token, student, kind, b64),
})
