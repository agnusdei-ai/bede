import type { DiagramSpec } from '../components/Diagram'
import type { SessionConfig, Subject, ChatMessage, StreamChunk, NarrationAssessmentData, LearnerProfileData, LearnerBehaviorCheck, MasteryProfileSummary, UsageSummary, AgenticLoopStats, LicenseStatus, AIProviderStatus, AIProviderName, AIProviderCheckResult, WorkLedger, PodWorkRoster, TodayPlan, CatalogBook } from '../types'
import type { ReplyDepth, TimeOfDay } from '../store/sessionStore'
import type { MathLesson } from './k2MathTypes'
import type { MapCell, MapLesson, MapAnswerResult } from './mapPracticeTypes'
import type { PhonicsLesson, PhonicsAnswerResult } from './k2PhonicsTypes'
import type { LogicLesson, LogicAnswerResult } from './logicPracticeTypes'
import type { MusicLesson, MusicAnswerResult } from './musicPracticeTypes'
import type { SpellingLesson, SpellingAnswerResult } from './k2SpellingTypes'
import type { HandwritingDoneResult, HandwritingLesson } from './k2HandwritingTypes'
import type { JsonCreationOptions, JsonRequestOptions } from './webauthn'
export type {
  CounterColor, CountersPiece, MathLesson, MathPiece, MathTask, NumberBondPiece, TenFramePiece,
} from './k2MathTypes'
import { logDebug } from '../hooks/debugBus'
import { getOrCreateDeviceId } from '../utils/deviceId'
import { isNetworkFailure, StreamTruncatedError } from '../utils/networkFailure'
import { ApiRequestError } from '../utils/requestFailure'

const BASE = '/api'

export async function getUpperRelease(grade: string, week: number) {
  const res = await fetch(`${BASE}/catalog/upper/release?grade=${encodeURIComponent(grade)}&week=${week}`)
  if (!res.ok) throw new Error(`Could not load curriculum (${res.status})`)
  return res.json()
}

export async function getGrade8Release(week: number, pathway: string) {
  const res = await fetch(`${BASE}/catalog/grade8/release?week=${week}&pathway=${encodeURIComponent(pathway)}`)
  if (!res.ok) throw new Error(`Could not load curriculum (${res.status})`)
  return { ...await res.json(), atlas_url: `${BASE}/catalog/grade8/atlas`,
    visual_source_url: `${BASE}/catalog/grade8/visual-source` }
}

// ── Auth ────────────────────────────────────────────────────────────────────

export type MfaMethod = 'webauthn' | 'totp'

export interface LoginResult {
  accessToken: string
  role: string
  // True when accessToken is only a "parent_pending" stepping-stone — the
  // password was correct, but an enrolled security key/TOTP code is still
  // required before a real "parent" token is issued (see /mfa/*/authenticate).
  mfaRequired: boolean
  mfaMethods: MfaMethod[]
}

/** The login and MFA-completion responses, as the backend sends them. */
interface LoginResponse {
  access_token: string
  role: string
  mfa_required?: boolean
  mfa_methods?: MfaMethod[]
}

function toLoginResult(data: LoginResponse): LoginResult {
  return {
    accessToken: data.access_token,
    role: data.role,
    mfaRequired: !!data.mfa_required,
    mfaMethods: data.mfa_methods ?? [],
  }
}

export interface AvailableLocale {
  code: string
  name: string
}

// Public, pre-auth — Login.tsx calls this before a token exists to decide
// whether to render the language toggle at all. Empty array on an
// English-only deployment (the default), same "toggle just isn't there"
// behavior as before this feature existed.
export async function fetchAvailableLocales(): Promise<AvailableLocale[]> {
  // Throws when the server did not answer: "could not ask" must not read as
  // "only English is offered", which Login.tsx acts on.
  const res = await fetch(`${BASE}/auth/locales`)
  if (!res.ok) throw new ApiRequestError(res.status, 'Could not load the language choices')
  const data = await res.json()
  return data.locales ?? []
}

export async function login(
  role: 'parent' | 'child',
  credential: string,
  locale?: string,
  // Child only: the learner signing in. When that learner has their own PIN
  // (core/child_pin.py), only that PIN signs in as them; otherwise the
  // shared family PIN works exactly as before and this changes nothing.
  studentName?: string,
): Promise<LoginResult> {
  // P9 device revocation (core/device_registry.py) — identifies this
  // physical device so a parent can later revoke it (see fetchDevices/
  // revokeDevice below) if it's lost or compromised. null when
  // localStorage is unavailable (getOrCreateDeviceId's own fallback);
  // JSON.stringify drops a null-valued key entirely, so an omitted
  // device_id here is indistinguishable from an older client that never
  // sent one — LoginRequest.device_id is optional server-side for exactly
  // that reason.
  const deviceId = getOrCreateDeviceId()
  const res = await fetch(`${BASE}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      role,
      credential,
      ...(locale ? { locale } : {}),
      ...(deviceId ? { device_id: deviceId } : {}),
      ...(role === 'child' && studentName?.trim() ? { student_name: studentName.trim() } : {}),
    }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new ApiRequestError(res.status, typeof err.detail === 'string' ? err.detail : err.detail?.message || 'Login failed')
  }
  return toLoginResult(await res.json())
}

// ── Per-child PINs (core/child_pin.py) ───────────────────────────────────────
// Setting, changing and clearing need a current elevation; ElevationPrompt
// catches the 403 and retries, so these call sites need not know.

export interface ChildPinState {
  has_pin: boolean
  locked: boolean
  changed_at: string | null
}

export async function fetchChildPins(token: string): Promise<Record<string, ChildPinState>> {
  const res = await fetch(`${BASE}/pod/child-pins`, { headers: { Authorization: `Bearer ${token}` } })
  if (!res.ok) throw new Error('Failed to load child PINs')
  return (await res.json()).children ?? {}
}

export async function setChildPin(token: string, studentName: string, pin: string): Promise<void> {
  const res = await fetch(`${BASE}/pod/child-pins/${encodeURIComponent(studentName)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ pin }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(typeof err.detail === 'string' ? err.detail : 'Could not save the PIN')
  }
}

export async function clearChildPin(token: string, studentName: string): Promise<void> {
  const res = await fetch(`${BASE}/pod/child-pins/${encodeURIComponent(studentName)}`, {
    method: 'DELETE',
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error('Could not remove the PIN')
}

export async function logout(token: string): Promise<void> {
  try {
    await fetch(`${BASE}/auth/logout`, { method: 'POST', headers: { Authorization: `Bearer ${token}` } })
  } catch {
    // best-effort — parent/child tokens are stateless JWTs anyway
  }
}

// ── Parent MFA: FIDO2 security keys + TOTP ───────────────────────────────────

export type RecoverySecretKind = 'pin' | 'code' | null

export interface MfaStatus {
  webauthn_available: boolean
  security_keys: Array<{ id: number; nickname: string; created_at: string }>
  totp_enabled: boolean
  // Which shape of the "something you know" recovery factor is enrolled,
  // if either — mutually exclusive (see services/parent_recovery.py).
  recovery_secret: RecoverySecretKind
}

export async function fetchMfaStatus(token: string): Promise<MfaStatus> {
  const res = await fetch(`${BASE}/mfa/status`, { headers: { Authorization: `Bearer ${token}` } })
  if (!res.ok) throw new Error('Failed to load security settings')
  return res.json()
}

async function postJson<T = unknown>(path: string, token: string, body?: unknown): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || 'Request failed')
  }
  return res.json()
}

// Enrollment (requires a full parent session):
export const webauthnRegisterOptions = (token: string) =>
  postJson<JsonCreationOptions>('/mfa/webauthn/register/options', token)
export const webauthnRegisterVerify = (token: string, credential: object, nickname: string) =>
  postJson('/mfa/webauthn/register/verify', token, { credential, nickname })

export async function deleteSecurityKey(token: string, keyId: number): Promise<void> {
  const res = await fetch(`${BASE}/mfa/webauthn/${keyId}`, { method: 'DELETE', headers: { Authorization: `Bearer ${token}` } })
  if (!res.ok) throw new Error('Failed to remove security key')
}

export const enrollTotp = (token: string): Promise<{ secret: string; otpauth_uri: string }> =>
  postJson('/mfa/totp/enroll', token)
export const confirmTotp = (token: string, code: string) => postJson('/mfa/totp/confirm', token, { code })

export async function disableTotp(token: string): Promise<void> {
  const res = await fetch(`${BASE}/mfa/totp`, { method: 'DELETE', headers: { Authorization: `Bearer ${token}` } })
  if (!res.ok) throw new Error('Failed to disable authenticator app')
}

// Completing a pending login (requires the "parent_pending" token):
export const webauthnAuthOptions = (pendingToken: string) =>
  postJson<JsonRequestOptions>('/mfa/webauthn/authenticate/options', pendingToken)
export const webauthnAuthVerify = async (pendingToken: string, credential: object): Promise<LoginResult> =>
  toLoginResult(await postJson<LoginResponse>('/mfa/webauthn/authenticate/verify', pendingToken, { credential }))
export const totpAuthVerify = async (pendingToken: string, code: string): Promise<LoginResult> =>
  toLoginResult(await postJson<LoginResponse>('/mfa/totp/authenticate/verify', pendingToken, { code }))

// Change password (requires a full parent session — the non-emergency
// counterpart to the recovery flow below):
export async function changePassword(token: string, currentPassword: string, newPassword: string): Promise<void> {
  await postJson('/mfa/change-password', token, { current_password: currentPassword, new_password: newPassword })
}

// ── Privileged-access step-up (P8, core/elevation.py) ────────────────────
// Management-plane actions (the audit log, licensing, the AI provider
// switch, any auth/recovery factor change, permanent student deletion)
// additionally require a recent elevation. ElevationPrompt.tsx is what
// actually calls this — it intercepts the 403 those endpoints return when
// unelevated and prompts for the password itself, so no individual call
// site above needs to know elevation exists at all.
export interface ElevationResult {
  elevated: boolean
  expiresAt: string
  ttlSeconds: number
}

export async function elevateSession(token: string, password: string, totpCode?: string): Promise<ElevationResult> {
  const res = await fetch(`${BASE}/auth/elevate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ password, totp_code: totpCode || '' }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    // /auth/elevate's own failures are always plain-string details (wrong
    // password, missing/invalid TOTP, no session id) — never the structured
    // {elevation_required: true} shape the endpoints IT unlocks return.
    throw new Error(typeof err.detail === 'string' ? err.detail : 'Could not confirm your password')
  }
  const data = await res.json()
  return { elevated: data.elevated, expiresAt: data.expires_at, ttlSeconds: data.ttl_seconds }
}

// ── P9 device revocation (core/device_registry.py) ────────────────────────
// "Revoke that lost tablet" — the visible device list
// docs/DEVICE_IDENTITY_DESIGN.md calls "the feature families actually ask
// for". See utils/deviceId.ts for what device_id is and is not (a
// revocation mechanism, not a cryptographic identity).

export interface DeviceInfo {
  device_id: string
  first_seen_at: string
  last_seen_at: string
  last_role: string
  last_user_agent: string
  revoked: boolean
  revoked_at: string | null
}

export async function fetchDevices(token: string): Promise<DeviceInfo[]> {
  const res = await fetch(`${BASE}/admin/devices`, { headers: { Authorization: `Bearer ${token}` } })
  if (!res.ok) throw new Error('Failed to load devices')
  return res.json()
}

// require_elevated_parent server-side (P8) — revoking a device is exactly
// the class of consequential, hard-to-undo-by-retrying action step-up
// exists for. ElevationPrompt.tsx (App.tsx) handles the 403 this can
// return the same way it handles every other elevation-gated call; this
// function needs no awareness of that itself.
export async function revokeDevice(token: string, deviceId: string): Promise<DeviceInfo> {
  const res = await fetch(`${BASE}/admin/devices/${encodeURIComponent(deviceId)}/revoke`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(typeof err.detail === 'string' ? err.detail : 'Failed to revoke device')
  }
  return res.json()
}

// A parent explicitly binds a registered device to one configured learner.
// Switching rotates the server-side nonce, invalidating prior child tokens.
export async function assignChildLearner(token: string, deviceId: string, studentName: string): Promise<void> {
  const res = await fetch(`${BASE}/auth/child-devices/${encodeURIComponent(deviceId)}/learner`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({ student_name: studentName }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(typeof err.detail === 'string' ? err.detail : 'Could not assign learner to this device')
  }
}

// Recovery PIN/code enrollment (the "something you know" leg of account
// recovery below) — mutually exclusive; enrolling one clears the other.

export async function enrollRecoveryPin(token: string, pin: string): Promise<void> {
  await postJson('/mfa/recovery-pin/enroll', token, { pin })
}

export async function disableRecoveryPin(token: string): Promise<void> {
  const res = await fetch(`${BASE}/mfa/recovery-pin`, { method: 'DELETE', headers: { Authorization: `Bearer ${token}` } })
  if (!res.ok) throw new Error('Failed to remove the recovery PIN')
}

export const enrollRecoveryCode = (token: string): Promise<{ recovery_code: string }> =>
  postJson('/mfa/recovery-code/enroll', token)

export async function disableRecoveryCode(token: string): Promise<void> {
  const res = await fetch(`${BASE}/mfa/recovery-code`, { method: 'DELETE', headers: { Authorization: `Bearer ${token}` } })
  if (!res.ok) throw new Error('Failed to remove the recovery code')
}

// ── Parent account recovery (public — no session required; that's the point) ─

export interface RecoveryMethods {
  recovery_secret: RecoverySecretKind
  totp: boolean
  webauthn: boolean
  recovery_possible: boolean
}

export async function fetchRecoveryMethods(): Promise<RecoveryMethods> {
  const res = await fetch(`${BASE}/auth/recovery/methods`)
  if (!res.ok) {
    // A parent who just tripped the login lockout is exactly who needs this
    // call to succeed next — AccountRecovery.tsx tells a transient 429 apart
    // from a genuine "recovery isn't configured" failure via this flag,
    // rather than showing the same permanent-looking message for both.
    const err = new Error('Could not check account recovery availability') as Error & { status?: number }
    err.status = res.status
    throw err
  }
  return res.json()
}

export async function recoveryWebauthnOptions(): Promise<JsonRequestOptions> {
  const res = await fetch(`${BASE}/auth/recovery/webauthn/options`, { method: 'POST' })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || 'No security key is enrolled')
  }
  return res.json()
}

export interface RecoveryVerifyPayload {
  // Either a recovery PIN or a recovery code — whichever this parent
  // enrolled (they're mutually exclusive; the backend tries both).
  recovery_secret?: string
  totp_code?: string
  webauthn_credential?: object
}

export async function verifyRecovery(payload: RecoveryVerifyPayload): Promise<{ recovery_token: string }> {
  const res = await fetch(`${BASE}/auth/recovery/verify`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || 'Could not verify enough recovery factors')
  }
  return res.json()
}

export async function resetPasswordRecovery(recoveryToken: string, newPassword: string): Promise<void> {
  const res = await fetch(`${BASE}/auth/recovery/reset-password`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${recoveryToken}` },
    body: JSON.stringify({ new_password: newPassword }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || 'Could not reset the password')
  }
}

// ── Streaming tutor chat ─────────────────────────────────────────────────────

/** Strips the "data:image/png;base64," prefix a canvas data URL carries. */
function stripDataUrlPrefix(dataUrl: string): string {
  const idx = dataUrl.indexOf(',')
  return idx === -1 ? dataUrl : dataUrl.slice(idx + 1)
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

/** A random id for one lesson turn. Null when the browser has no Web Crypto,
 *  in which case the server records every attempt, exactly as before. */
export function newTurnId(): string | null {
  const c: Crypto | undefined = typeof crypto === 'undefined' ? undefined : crypto
  if (!c || typeof c.getRandomValues !== 'function') return null
  const bytes = c.getRandomValues(new Uint8Array(16))
  return `turn-${Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')}`
}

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

/** Shared line-buffered SSE parser used by the tutor, sandbox, and
 *  voice-streaming chat streams — generic over the event shape since the
 *  voice stream (VoiceStreamEvent, see services/voiceApi.ts) and tutor
 *  chat stream (StreamChunk) differ, but both are a sequence of plain-JSON
 *  "data: " lines ending in a {type: 'done'} sentinel. A body that ends without that sentinel
 *  throws StreamTruncatedError rather than ending quietly, so half an
 *  answer can never pass for a whole one. */
export async function* parseSSEStream<T extends { type: string }>(res: Response, signal?: AbortSignal, silenceMs = SSE_STALL_TIMEOUT_MS): AsyncGenerator<T> {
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

export async function* streamTutorChat(
  token: string,
  config: SessionConfig,
  subject: Subject,
  history: ChatMessage[],
  childMessage: string,
  signal?: AbortSignal,
  drawingImageDataUrl?: string | null,
  timeOfDay?: TimeOfDay | null,
  localDate?: string | null,
  sessionId?: string | null,
  timeRemainingSeconds?: number | null,
  previousSubject?: Subject | null,
  localHour?: number | null,
  replyDepth?: ReplyDepth | null
): AsyncGenerator<StreamChunk> {
  // The debug panel is the only way a report like "greeting doesn't match
  // the time of day" or "wrong week's poem" can actually be diagnosed
  // remotely — neither value was ever traced anywhere before, so a family
  // hitting either had no way to show what the client thought "now" was.
  logDebug(`streamTutorChat local_date=${localDate ?? 'null'} local_time_of_day=${timeOfDay ?? 'null'}`)
  // See TUTOR_MAX_ATTEMPTS above for why this loop exists and what it
  // deliberately will not retry.
  // Set at the first retryable failure: the whole retry budget runs from there.
  let retryDeadline: number | undefined
  // One id for this turn, reused by every retry below, so the server lets
  // exactly one attempt record the child's work (services/turn_replay.py).
  // A retry that reached the server after an earlier attempt had already
  // saved something used to save it a second time.
  const turnId = newTurnId()
  for (let attempt = 1; ; attempt++) {
    // Set before the first yield, so a failure that arrives after the child
    // has already seen part of Bede's reply is final rather than restarting
    // the sentence they are mid-way through reading.
    let delivered = false
    try {
      const res = await withRequestDeadline((requestSignal) => fetch(`${BASE}/tutor/chat`, {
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
          local_time_of_day: timeOfDay ?? null,
          // The device's hour at session start (TutorRequest.local_hour).
          local_hour: localHour ?? null,
          local_date: localDate ?? null,
          // Keys this sitting's mastery estimate when the deployment is set to
          // keep no profile between sessions (see the backend's
          // retain_mastery_profiles). Ignored entirely otherwise.
          session_id: sessionId ?? null,
          turn_id: turnId,
          // The subject the child just came from, so Bede marks the change
          // instead of greeting them again (TutorRequest.previous_subject).
          previous_subject: previousSubject ?? null,
          // Seconds left on whichever of the child's clocks runs out first
          // (TutorSession.tsx's taskBudgetSecs). Lets Bede decline to START a
          // narration or a drawing the block cannot hold, rather than the
          // timer cutting the child off mid-task — see the backend's
          // _time_remaining_note and services/action_governance.py. Null
          // during a break, and null here disables both rules rather than
          // assuming the worst.
          time_remaining_seconds: timeRemainingSeconds ?? null,
          // The learner's own "Answer faster" / "Think longer" for this
          // sitting (TutorRequest.reply_depth). Automatic sends nothing.
          reply_depth: replyDepth && replyDepth !== 'auto' ? replyDepth : null,
        }),
        signal: requestSignal,
      }), signal, SSE_STALL_TIMEOUT_MS)

      if (!res.ok) {
        if (res.status === 403 && (await errorCode(res)) === 'parental_consent_required') {
          throw new ParentalConsentRequiredError()
        }
        throw new Error('Tutor request failed — check your connection')
      }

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
 * Pulls text out of a narration file the child already has — e.g. exported
 * from a smart pen/notebook app like inq (https://inq.shop), whose own AI
 * already transcribed their handwriting to a .txt/.pdf. There's no public
 * inq API to integrate against, so this is the realistic integration
 * surface: the family exports the file themselves and uploads it here. The
 * returned text is meant to be dropped into the normal chat input for the
 * child to review/edit before sending, and `cut` says the end of a long file
 * was left out — see homeschool-api's
 * services/document_extraction.py.
 */
export async function extractNarrationText(token: string, filename: string, contentBase64: string): Promise<{ text: string; cut: boolean }> {
  const res = await fetch(`${BASE}/tutor/extract-narration`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ filename, content_base64: contentBase64 }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || 'Could not read that file — try a .txt or .pdf export instead.')
  }
  const data = await res.json()
  return { text: data.text, cut: data.cut === true }
}

// ── Sandbox (parent-only, direct-answer, nothing persisted) ──────────────────

export async function* streamSandboxChat(
  token: string,
  sandboxPin: string,
  history: ChatMessage[],
  message: string,
  customInstructions: string,
  signal?: AbortSignal,
  educatorPlanning = false,
  pages?: { text: string; cloudConsent: boolean }
): AsyncGenerator<StreamChunk> {
  const res = await fetch(`${BASE}/sandbox/${educatorPlanning ? 'educator-chat' : 'chat'}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({
      ...(educatorPlanning ? {} : { sandbox_pin: sandboxPin }),
      conversation_history: history,
      message,
      custom_instructions: customInstructions,
      ...(pages ? { page_text: pages.text, cloud_consent: pages.cloudConsent } : {}),
    }),
    signal,
  })

  if (res.status === 401) throw new Error(educatorPlanning ? 'Please sign in again with your educator passkey' : 'Incorrect sandbox PIN')
  if (res.status === 404) throw new Error('Sandbox mode is not enabled on this deployment')
  if (!res.ok) throw new Error('Sandbox request failed — check your connection')

  yield* parseSSEStream<StreamChunk>(res)
}

export interface SandboxPageRoute {
  local_available: boolean
  cloud_provider: string | null
}

export async function fetchSandboxPageRoute(token: string): Promise<SandboxPageRoute> {
  const res = await fetch(`${BASE}/sandbox/pages/route`, { headers: { Authorization: `Bearer ${token}` } })
  if (!res.ok) throw new Error('Could not check where pages would be read')
  return res.json()
}

export async function readSandboxPages(
  token: string,
  body: { sandbox_pin: string; pages: { data: string }[]; cloud_consent: boolean }
): Promise<{ text: string; pages_read: number }> {
  const res = await fetch(`${BASE}/sandbox/pages`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify(body),
  })
  if (res.ok) return res.json()
  if (res.status === 401) throw new Error('Incorrect sandbox PIN')
  const detail = (await res.json().catch(() => ({})))?.detail
  const message = typeof detail === 'string' ? detail : detail?.message
  throw new Error(message || 'Bede could not read those pages. Please try again.')
}

// ── Weekly parent report ─────────────────────────────────────────────────────

export type ReportSection = 'waiting' | 'done' | 'standout' | 'held' | 'not_reached' | 'coming_up'

export const REPORT_SECTIONS: ReportSection[] = ['waiting', 'done', 'standout', 'held', 'not_reached', 'coming_up']

export interface WeeklyReportData {
  days: number
  sections: ReportSection[]
  content: {
    waiting?: { quiz_readings: number; practice_sets: number; essay_readings: number }
    done?: { label: string; completed: number; unaided: number; with_a_hint: number; with_help: number }[]
    standout?: string[]
    held?: { subject: string; days_held: number }[]
    not_reached?: { subject: string; days_since: number | null }[]
    coming_up?: { subject: string | null; note: string }[]
  }
}

export async function fetchWeeklyReport(token: string, studentName: string): Promise<WeeklyReportData | null> {
  const res = await fetch(`${BASE}/diagnostic/${encodeURIComponent(studentName)}/weekly-report`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  return res.ok ? res.json() : null
}

export async function fetchReportSections(token: string): Promise<ReportSection[]> {
  const res = await fetch(`${BASE}/diagnostic/report-settings`, { headers: { Authorization: `Bearer ${token}` } })
  if (!res.ok) throw new Error('Could not load your report layout.')
  return (await res.json()).sections
}

export async function saveReportSections(token: string, sections: ReportSection[]): Promise<ReportSection[]> {
  const res = await fetch(`${BASE}/diagnostic/report-settings`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ sections }),
  })
  if (!res.ok) throw new Error('Could not save your report layout.')
  return (await res.json()).sections
}

export async function proposeReportSections(
  token: string,
  body: { sandbox_pin: string; request: string }
): Promise<ReportSection[]> {
  const res = await fetch(`${BASE}/sandbox/report-settings/propose`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify(body),
  })
  if (res.ok) return (await res.json()).sections
  if (res.status === 401) throw new Error('Incorrect sandbox PIN')
  const detail = (await res.json().catch(() => ({})))?.detail
  throw new Error(typeof detail === 'string' ? detail : 'Bede could not suggest a change. Tick the parts you want instead.')
}

// ── Admin ────────────────────────────────────────────────────────────────────

export interface SystemStatus {
  voice_profiles_enrolled: number
  student_names: string[]
  locale: string
  encryption: string
  key_storage: string
  audit_log: string
  usage: UsageSummary
  license: LicenseStatus | null
  /** Whether a lesson could reach Bede's model right now. Absent on an
   *  older server. `not_checked` is a cloud model, which real turns check. */
  model?: ModelReadiness
  /** The Ollama on Bede's computer. Null when it is not Ollama or has not
   *  answered; absent on an older server. */
  model_server?: ModelServerStatus | null
  /** How many children can be in a lesson at the same time on this
   *  installation; null when there is no limit. Absent on an older server. */
  children_at_once?: number | null
}

export interface ModelServerStatus {
  installed: string
  minimum: string
  update_needed: boolean
}

export interface ModelReadiness {
  state: 'ready' | 'not_ready' | 'fallback' | 'checking' | 'not_checked'
  reason: string | null
  since: string | null
  checked_at: string | null
  failures: number
}

export async function fetchLicenseStatus(token: string): Promise<LicenseStatus | null> {
  const res = await fetch(`${BASE}/admin/license`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error('Could not load license status')
  const data = await res.json()
  return data.license
}

/** Applies a new license key (renewal/upgrade) — verified server-side and
 *  effective immediately, no restart. Throws with the server's own message
 *  on an invalid or expired key. */
export async function applyLicenseKey(token: string, licenseKey: string): Promise<LicenseStatus | null> {
  const res = await fetch(`${BASE}/admin/license`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ license_key: licenseKey }),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    const detail: unknown = data?.detail
    const reason = typeof detail === 'string' ? detail :
      Array.isArray(detail) ? detail
        .map((entry: unknown) =>
          typeof entry === 'object' && entry !== null && 'msg' in entry &&
          typeof entry.msg === 'string' ? entry.msg : '')
        .filter(Boolean).join('; ') : ''
    throw new Error(reason || 'Could not apply that activation code. Verify the full code and try again.')
  }
  return data.license
}

export async function fetchAIProviderStatus(token: string): Promise<AIProviderStatus> {
  const res = await fetch(`${BASE}/admin/ai-provider`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error('Could not load AI provider status')
  return res.json()
}

/** Switches which configured adapter serves as primary — effective
 *  immediately (no .env edit, no restart). Pass `null` to clear the
 *  override and revert to this deployment's env-configured order. Throws
 *  with the server's own message if the chosen provider isn't configured. */
export async function setAIProvider(token: string, provider: AIProviderName | null): Promise<AIProviderStatus> {
  const res = await fetch(`${BASE}/admin/ai-provider`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ provider }),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.detail || 'Could not switch AI provider')
  return data
}

/** Chooses which configured adapter is tried first if primary errors —
 *  only meaningful with 3+ adapters configured. Pass `null` to clear the
 *  override and revert to whichever adapter is next in the env order. */
export async function setAIProviderSecondary(token: string, provider: AIProviderName | null): Promise<AIProviderStatus> {
  const res = await fetch(`${BASE}/admin/ai-provider/secondary`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ provider }),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.detail || 'Could not switch the failover AI provider')
  return data
}

/** Sends each configured AI provider one tiny request and returns, in plain
 *  words, whether it answered and why not. Each check is a real, billed
 *  request, so the server allows one every 30 seconds. */
export async function checkAIProviders(token: string): Promise<AIProviderCheckResult[]> {
  const res = await fetch(`${BASE}/admin/ai-provider/check`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}` },
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.detail || 'Could not check the AI providers')
  return data.results ?? []
}

export async function fetchSystemStatus(token: string): Promise<SystemStatus> {
  const res = await fetch(`${BASE}/admin/status`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error('Status unavailable')
  return res.json()
}

export async function fetchStudentUsage(token: string, studentName: string): Promise<UsageSummary> {
  const res = await fetch(`${BASE}/admin/usage/${encodeURIComponent(studentName)}`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error(`Failed to load usage for ${studentName}`)
  return res.json()
}

export async function fetchAgenticLoopStats(token: string, days: number): Promise<AgenticLoopStats> {
  const res = await fetch(`${BASE}/admin/agentic-loop-stats?days=${encodeURIComponent(days)}`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error('Failed to load tool-loop stats')
  return res.json()
}

// ── Pod session configs ──────────────────────────────────────────────────────

/** The consent notice changed between the parent reading it and agreeing. */
export class ConsentNoticeChangedError extends Error {
  constructor() {
    super('notice_changed')
    this.name = 'ConsentNoticeChangedError'
  }
}

/** A collection request refused until a parent finishes the consent step. */
export class ParentalConsentRequiredError extends Error {
  constructor() {
    super('parental_consent_required')
    this.name = 'ParentalConsentRequiredError'
  }
}

async function errorCode(res: Response): Promise<string | null> {
  try {
    const body = await res.json()
    const code = body?.detail?.error
    return typeof code === 'string' ? code : null
  } catch {
    return null
  }
}

export interface HouseholdConsent {
  needs_consent: boolean
  install_ack: boolean
  notice_hash: string
  notice_version: string
  notice_text: string
  /** paused/withdrawn: a parent stopped collection for this child, so the
   *  server refuses any save that includes them. */
  students: { student_name: string; consented: boolean; stale: boolean; paused?: boolean; withdrawn?: boolean }[]
}

export interface ConsentGrantResult {
  granted: string[]
  already: string[]
  refreshed: string[]
}

export interface ParentProfile {
  parent_display_name: string | null
}

/** The adult's optional greeting name (parent-only). null = none set. */
export async function fetchParentProfile(token: string): Promise<ParentProfile> {
  const res = await fetch(`${BASE}/household/profile`, { headers: { Authorization: `Bearer ${token}` } })
  if (!res.ok) throw new ApiRequestError(res.status, 'Failed to load your name')
  return res.json()
}

/** An empty value clears it. The server cleans the name and returns what it kept. */
export async function saveParentName(token: string, name: string): Promise<ParentProfile> {
  const res = await fetch(`${BASE}/household/profile`, {
    method: 'PUT',
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({ parent_display_name: name }),
  })
  if (!res.ok) throw new ApiRequestError(res.status, 'Failed to save your name')
  return res.json()
}

export async function clearParentName(token: string): Promise<ParentProfile> {
  const res = await fetch(`${BASE}/household/profile`, { method: 'DELETE', headers: { Authorization: `Bearer ${token}` } })
  if (!res.ok) throw new ApiRequestError(res.status, 'Failed to clear your name')
  return res.json()
}

export async function fetchHouseholdConsent(token: string): Promise<HouseholdConsent> {
  const res = await fetch(`${BASE}/household/consent`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new ApiRequestError(res.status, 'Failed to load consent status')
  return res.json()
}

export async function grantHouseholdConsent(
  token: string,
  noticeHash: string,
  parentLabel: string,
): Promise<ConsentGrantResult> {
  const res = await fetch(`${BASE}/household/consent`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ notice_hash: noticeHash, parent_label: parentLabel }),
  })
  if (res.status === 409 && (await errorCode(res)) === 'notice_changed') {
    throw new ConsentNoticeChangedError()
  }
  if (!res.ok) throw new ApiRequestError(res.status, 'Failed to record consent')
  return res.json()
}

/** A saved plan as GET /pod/configs returns it: the config plus the token
 *  the save's change check compares (homeschool-api/routers/pod.py). */
export type StoredSessionConfig = SessionConfig & { config_version?: string }

/** Student name -> the `config_version` this page last read or saved. */
export type ConfigVersions = Record<string, string>

/** POST /pod/configs refused the whole save: these students' stored plans
 *  changed after this page read them (another device or tab saved, a child
 *  changed a setting, or one was deleted). Nothing was written. */
export class PodConfigChangedError extends Error {
  readonly students: string[]
  constructor(students: string[]) {
    super('config_changed_elsewhere')
    this.name = 'PodConfigChangedError'
    this.students = students
  }
}

export function configVersionsOf(configs: StoredSessionConfig[]): ConfigVersions {
  const out: ConfigVersions = {}
  for (const c of configs) if (c.config_version) out[c.student_name] = c.config_version
  return out
}

/**
 * Saves the household. With `configVersions` (Parent Setup always sends it)
 * the server checks each saved student against what this page read and
 * refuses the whole save with PodConfigChangedError if any changed since;
 * the new versions come back. Without it the save is unchecked, as before.
 */
export async function savePodConfigs(
  token: string,
  configs: SessionConfig[],
  consentNoticeHash?: string | null,
  configVersions?: ConfigVersions,
): Promise<ConfigVersions> {
  const body: Record<string, unknown> = { configs }
  if (consentNoticeHash) body.consent_notice_hash = consentNoticeHash
  if (configVersions) body.config_versions = configVersions
  const res = await fetch(`${BASE}/pod/configs`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify(body),
  })
  if (res.status === 409) {
    let detail: { error?: unknown; students?: unknown } | undefined
    try { detail = (await res.json())?.detail } catch { detail = undefined }
    if (detail?.error === 'notice_changed') throw new ConsentNoticeChangedError()
    if (detail?.error === 'config_changed_elsewhere') {
      const students = Array.isArray(detail.students)
        ? detail.students.filter((s): s is string => typeof s === 'string')
        : []
      throw new PodConfigChangedError(students)
    }
  }
  if (!res.ok) throw new Error('Failed to save pod configuration')
  if (res.status === 204) return {}
  try {
    const out = (await res.json())?.config_versions
    return out && typeof out === 'object' ? (out as ConfigVersions) : {}
  } catch {
    return {}
  }
}

export async function listPodConfigs(token: string): Promise<StoredSessionConfig[]> {
  const res = await fetch(`${BASE}/pod/configs`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error('Failed to load pod configuration')
  return res.json()
}

export async function fetchStudentConfig(token: string, studentName: string): Promise<SessionConfig> {
  const res = await fetch(`${BASE}/pod/configs/${encodeURIComponent(studentName)}`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new ApiRequestError(res.status, `No configuration found for ${studentName} — ask a parent to set up today's pod.`)
  return res.json()
}

// ── Today's plan (routers/pod.py) ─────────────────────────────────────────
// Parent-only writes. The child's tablet reads the plan with the rest of its
// config (fetchStudentConfig).

export class CollectionPausedError extends Error {
  constructor() {
    super('collection_paused')
    this.name = 'CollectionPausedError'
  }
}

/** The server refused a day longer than it allows. */
export class TodayTooLongError extends Error {
  constructor() {
    super('today_too_long')
    this.name = 'TodayTooLongError'
  }
}

export async function saveTodayPlan(
  token: string, studentName: string, plan: TodayPlan,
): Promise<{ today: TodayPlan; config_version: string }> {
  const res = await fetch(`${BASE}/pod/today/${encodeURIComponent(studentName)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify(plan),
  })
  if (res.status === 423) throw new CollectionPausedError()
  if (res.status === 403 && (await errorCode(res.clone())) === 'parental_consent_required') {
    throw new ParentalConsentRequiredError()
  }
  if (res.status === 422 && (await errorCode(res.clone())) === 'today_too_long') {
    throw new TodayTooLongError()
  }
  if (!res.ok) throw new ApiRequestError(res.status, "Failed to save today's plan")
  return res.json()
}

export async function clearTodayPlan(token: string, studentName: string): Promise<{ config_version: string }> {
  const res = await fetch(`${BASE}/pod/today/${encodeURIComponent(studentName)}`, {
    method: 'DELETE',
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new ApiRequestError(res.status, "Failed to clear today's plan")
  return res.json()
}

/** The books on one year's list for one subject (routers/catalog.py). */
export async function fetchBooks(token: string, year: number, subject: Subject): Promise<CatalogBook[]> {
  const res = await fetch(`${BASE}/catalog/${year}/books?subject=${encodeURIComponent(subject)}`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new ApiRequestError(res.status, 'Failed to load the book list')
  return res.json()
}

// ── Saved lesson conversations (routers/transcripts.py) ────────────────────
// Saved only when the parent turned on "Keep this child's lesson
// conversations" (SessionConfig.save_lesson_conversations); the server reads
// the SAVED setting on every save and answers 403 lesson_saving_off
// otherwise. Listing and reading are parent-only; deleting needs a current
// elevation, which ElevationPrompt handles. See docs/DATA_RETENTION.md.

export interface TranscriptMessage {
  role: 'user' | 'assistant'
  content: string
  timestamp: string
}

export interface SavedConversationSummary {
  id: number
  session_date?: string
  subjects?: string[]
  duration_minutes?: number
  message_count?: number
  expires_on?: string
  _corrupt?: boolean
}

export interface SavedConversationList {
  transcripts: SavedConversationSummary[]
  retention_days: number
  saving_on: boolean
}

export interface SavedConversation {
  id: number
  student_name: string
  subjects: string[]
  duration_minutes: number
  messages: TranscriptMessage[]
  saved_at: string
  expires_on: string
}

const PLACE_SAVE_TIMEOUT_MS = 10_000
/** Browsers refuse keepalive requests past 64 KB in flight, shared with the
 *  conversation save, so only a short visit asks for it. */
const PLACE_KEEPALIVE_BYTES = 30_000

/** A line of the visit. `aside` marks a faith or error card: the server checks
 *  it with the rest and never keeps it as the lesson question. */
export type PlaceMessage = TranscriptMessage & { aside?: boolean }

/** Saves where a subject stopped, so the next session picks it up
 *  (routers/lesson_bookmarks.py, which keeps only Bede's last question). Only
 *  the end of the lesson is sent: browsers allow 64 KB of keepalive requests
 *  in flight in all, and this must not crowd out the conversation save. */
export async function saveLessonPlace(
  token: string,
  studentName: string,
  subject: string,
  messages: PlaceMessage[],
): Promise<boolean> {
  // Bounded: the parent's summary waits for this (useLessonSaving).
  const giveUp = new AbortController()
  const timer = setTimeout(() => giveUp.abort(), PLACE_SAVE_TIMEOUT_MS)
  try {
    // The whole visit, uncut: one safety line or prayer anywhere in it
    // decides what the server keeps.
    const body = JSON.stringify({
      subject,
      messages: messages.map(({ role, content, aside }) => ({ role, content, aside })),
    })
    const send = (keepalive: boolean) => fetch(`${BASE}/lesson-bookmarks/${encodeURIComponent(studentName)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body,
      keepalive,
      signal: giveUp.signal,
    })
    const short = new TextEncoder().encode(body).length <= PLACE_KEEPALIVE_BYTES
    const res = await send(short).catch((err) => {
      if (!short || giveUp.signal.aborted) throw err
      return send(false)
    })
    return res.ok
  } catch {
    return false
  } finally {
    clearTimeout(timer)
  }
}

/** Fire-and-forget save of one lesson segment. Returns whether it was saved;
 *  never throws, since a failed save must never interrupt a lesson or an
 *  end-of-session sign-out. `keepalive` lets it finish while the page
 *  navigates away, within the browser's 64 KB limit for such requests. */
export async function saveLessonConversation(
  token: string,
  studentName: string,
  subjects: string[],
  durationMinutes: number,
  messages: TranscriptMessage[],
): Promise<boolean> {
  try {
    const body = JSON.stringify({
      student_name: studentName,
      subjects,
      duration_minutes: Math.max(0, Math.round(durationMinutes)),
      messages,
    })
    const res = await fetch(`${BASE}/transcripts/${encodeURIComponent(studentName)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body,
      keepalive: body.length < 60_000,
    })
    return res.ok
  } catch {
    return false
  }
}

export async function fetchSavedConversations(token: string, studentName: string): Promise<SavedConversationList> {
  const res = await fetch(`${BASE}/transcripts/${encodeURIComponent(studentName)}?limit=100`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error('Failed to load saved conversations')
  return res.json()
}

export async function fetchSavedConversation(token: string, studentName: string, id: number): Promise<SavedConversation> {
  const res = await fetch(`${BASE}/transcripts/${encodeURIComponent(studentName)}/${id}`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error('Failed to load saved conversation')
  return res.json()
}

export async function deleteSavedConversation(token: string, studentName: string, id: number): Promise<void> {
  const res = await fetch(`${BASE}/transcripts/${encodeURIComponent(studentName)}/${id}`, {
    method: 'DELETE',
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error('Failed to delete saved conversation')
}

export async function deleteAllSavedConversations(token: string, studentName: string): Promise<void> {
  const res = await fetch(`${BASE}/transcripts/${encodeURIComponent(studentName)}`, {
    method: 'DELETE',
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error('Failed to delete saved conversations')
}

/**
 * Permanently deletes a student and ALL of their data — narration history,
 * learner profile, mastery tracking, session transcripts, usage events,
 * voice enrollment, not just today's pod config. Irreversible — the
 * caller (PodDashboard.tsx) requires the parent to type the student's
 * name to confirm before calling this. See docs/DATA_RETENTION.md.
 */
export async function deleteStudentData(token: string, studentName: string): Promise<void> {
  const res = await fetch(`${BASE}/pod/configs/${encodeURIComponent(studentName)}`, {
    method: 'DELETE',
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error(`Failed to delete ${studentName}'s data`)
}

/**
 * Persists the child's own mute/unmute choice for Bede's spoken narration,
 * so it's remembered next session — see SocraticChat.tsx's TTS toggle.
 * Best-effort: a failed save shouldn't interrupt the session the child is
 * already in, so callers should treat this as fire-and-forget.
 */
export async function updateVoiceNarrationPreference(
  token: string,
  studentName: string,
  voiceNarrationEnabled: boolean
): Promise<void> {
  await fetch(`${BASE}/pod/configs/${encodeURIComponent(studentName)}/voice-narration`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ voice_narration_enabled: voiceNarrationEnabled }),
  })
}

// ── Session summary ──────────────────────────────────────────────────────────

export async function fetchSessionSummary(
  token: string,
  config: SessionConfig,
  history: ChatMessage[],
  subjectsCompleted: Subject[],
  durationMinutes: number,
  sessionId?: string | null
): Promise<string> {
  const res = await fetch(`${BASE}/tutor/summary`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({
      session_config: config,
      conversation_history: history,
      subjects_completed: subjectsCompleted,
      duration_minutes: durationMinutes,
      // Lets the summary report (and then release) this session's mastery
      // estimate on deployments that keep no profile between sessions.
      session_id: sessionId ?? null,
    }),
  })
  if (!res.ok) throw new Error('Failed to generate summary')
  const data = await res.json()
  return data.summary
}

// Emails the same summary to a parent-supplied address once via Resend.
// The address is never sent anywhere else and the backend never persists
// it — see homeschool-api/services/email_service.py.
export async function emailSessionSummary(
  token: string,
  email: string,
  config: SessionConfig,
  history: ChatMessage[],
  subjectsCompleted: Subject[],
  durationMinutes: number
): Promise<void> {
  const res = await fetch(`${BASE}/tutor/email-summary`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({
      email,
      session_config: config,
      conversation_history: history,
      subjects_completed: subjectsCompleted,
      duration_minutes: durationMinutes,
    }),
  })
  if (!res.ok) {
    if (res.status === 429) throw new Error('This trial has already sent its one email.')
    throw new Error('Could not send the email — please try again later.')
  }
}

// ── Beta feedback ──────────────────────────────────────────────────────────
// Routes CX/UX/content-quality feedback to the operator's own inbox — never
// persisted server-side beyond that one email. See
// homeschool-api/routers/feedback.py.

export type FeedbackCategory = 'cx' | 'ux' | 'content_quality' | 'other' | 'onboarding' | 'beta_survey'

/** Checked before showing the feedback button at all, so it never appears
 *  only to fail on submit on a deployment where FEEDBACK_EMAIL isn't set. */
export async function isFeedbackEnabled(): Promise<boolean> {
  try {
    const res = await fetch(`${BASE}/feedback/enabled`)
    if (!res.ok) return false
    const data = await res.json()
    return Boolean(data.enabled)
  } catch {
    return false
  }
}

/** Whether this installation lets a parent email the session notes (off
 *  unless chosen, docs/DECISIONS.md entry 53). Any failure reads as off, so
 *  the form never appears only to be refused. */
export async function isSessionNotesEmailEnabled(token: string): Promise<boolean> {
  try {
    const res = await fetch(`${BASE}/tutor/email-summary/enabled`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!res.ok) return false
    const data = await res.json()
    return data.enabled === true
  } catch {
    return false
  }
}

export async function submitFeedback(
  token: string,
  category: FeedbackCategory,
  message: string,
  rating?: number,
  contactEmail?: string,
): Promise<void> {
  const res = await fetch(`${BASE}/feedback`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({
      category,
      message,
      rating: rating || undefined,
      contact_email: contactEmail?.trim() || undefined,
    }),
  })
  if (!res.ok) throw new Error('Could not send feedback right now — please try again later.')
}

// ── Narration assessments & learner profile ──────────────────────────────────

export async function fetchNarrationAssessments(
  token: string,
  studentName: string
): Promise<NarrationAssessmentData[]> {
  const res = await fetch(`${BASE}/narration/${encodeURIComponent(studentName)}/assessments`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error(`Failed to load assessments for ${studentName}`)
  return res.json()
}

export async function fetchLearnerProfile(
  token: string,
  studentName: string
): Promise<LearnerProfileData | null> {
  const res = await fetch(`${BASE}/narration/${encodeURIComponent(studentName)}/profile`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (res.status === 404) return null
  if (!res.ok) throw new Error(`Failed to load learner profile for ${studentName}`)
  return res.json()
}

export async function fetchLearnerBehaviorCheck(
  token: string,
  studentName: string
): Promise<LearnerBehaviorCheck | null> {
  const res = await fetch(`${BASE}/narration/${encodeURIComponent(studentName)}/behavior-check`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error(`Failed to load the behavior check for ${studentName}`)
  return res.json() // null body when not currently profiled kinesthetic
}

/**
 * Which switchable mastery areas this deployment records. History is a
 * judged engine behind NEW_EVIDENCE_ENGINES_ENABLED (on by default, can be turned off); geography is always
 * on. Any failure reads as "history off", so a row is never shown for an area
 * that cannot have data.
 */
export async function fetchEvidenceAreas(token: string): Promise<{ history: boolean; geography: boolean }> {
  try {
    const res = await fetch(`${BASE}/diagnostic/evidence-areas`, { headers: { Authorization: `Bearer ${token}` } })
    if (!res.ok) return { history: false, geography: true }
    const body = await res.json()
    return { history: body?.history === true, geography: body?.geography !== false }
  } catch {
    return { history: false, geography: true }
  }
}

export async function fetchMasteryProfileSummary(
  token: string,
  studentName: string,
  subjectArea:
    | 'mathematics' | 'composition' | 'phonics' | 'language_exposure' | 'literacy' | 'music_knowledge'
    | 'picture_study' | 'science' | 'nature_study' | 'logic' | 'history' | 'geography' | 'latin' | 'greek'
    | 'spanish_course' | 'computing' | 'health_literacy' = 'mathematics'
): Promise<MasteryProfileSummary | null> {
  const res = await fetch(
    `${BASE}/diagnostic/${encodeURIComponent(studentName)}/summary?subject_area=${subjectArea}`,
    { headers: { Authorization: `Bearer ${token}` } }
  )
  if (res.status === 404) return null
  if (!res.ok) throw new Error(`Failed to load the ${subjectArea} mastery summary for ${studentName}`)
  return res.json()
}

/** The detail the server sends for an area switched off on this deployment
 * (routers/diagnostic.py's AREA_SWITCHED_OFF). */
export const AREA_SWITCHED_OFF = 'area_switched_off'

/**
 * A mastery area that a deployment may switch off (the newer evidence
 * engines, behind NEW_EVIDENCE_ENGINES_ENABLED, on by default). Returns
 * 'off' when the server says the area is switched off, so the Progress page
 * can leave the row out instead of saying nothing has been recorded yet.
 */
export async function fetchSwitchableMasterySummary(
  token: string,
  studentName: string,
  subjectArea: 'picture_study',
): Promise<MasteryProfileSummary | null | 'off'> {
  const res = await fetch(
    `${BASE}/diagnostic/${encodeURIComponent(studentName)}/summary?subject_area=${subjectArea}`,
    { headers: { Authorization: `Bearer ${token}` } }
  )
  if (res.status === 404) {
    const body = await res.json().catch(() => null)
    return body && body.detail === AREA_SWITCHED_OFF ? 'off' : null
  }
  if (!res.ok) throw new Error(`Failed to load the ${subjectArea} mastery summary for ${studentName}`)
  return res.json()
}

/**
 * The work ledger: what this student has actually finished. Distinct from
 * fetchMasteryProfileSummary above, which reports inferred mastery.
 */
export async function fetchStudentActivity(
  token: string,
  studentName: string,
  sinceDays = 90,
): Promise<WorkLedger> {
  const res = await fetch(
    `${BASE}/diagnostic/${encodeURIComponent(studentName)}/activity?since_days=${sinceDays}`,
    { headers: { Authorization: `Bearer ${token}` } }
  )
  if (!res.ok) throw new Error(`Failed to load the work ledger for ${studentName}`)
  return res.json()
}

export interface SubjectCoverage {
  stale_after_days: number
  subjects: Array<{
    subject: string
    label: string
    last_taught: string | null
    days_since: number | null
    needs_attention: boolean
  }>
  note: string
}

/**
 * Which scheduled subjects are actually getting taught. Answers a question
 * a parent could not previously ask — a subject with nothing to show for it
 * might never have been scheduled, or might have been scheduled for six
 * weeks and opened twice. Reports the SCHEDULE, never the child.
 */
export async function fetchSubjectCoverage(
  token: string,
  studentName: string,
): Promise<SubjectCoverage | null> {
  const res = await fetch(
    `${BASE}/diagnostic/${encodeURIComponent(studentName)}/coverage`,
    { headers: { Authorization: `Bearer ${token}` } }
  )
  if (res.status === 404) return null
  if (!res.ok) return null
  return res.json()
}

export interface FormationRecord {
  since_days: number
  subjects: Array<{
    subject: string
    label: string
    days_held: number
    dates: string[]
  }>
  items: Array<{
    date: string
    subject: string
    kind:
      | 'opening_prayer'
      | 'closing_prayer'
      | 'weekly_prayer'
      | 'poem'
      | 'latin_term'
      | 'greek_term'
      | 'saint'
    title: string
  }>
  note: string
}

/**
 * The formation routine's record: which days Morning Time, Scripture,
 * Saints, Latin and Greek were held, and the prayers, poems and words in
 * Bede's lesson those days. Counts and dates of the routine, never anything
 * about the child (services/formation_record.py). Parent-only.
 */
export async function fetchFormationRecord(
  token: string,
  studentName: string,
  days = 30,
): Promise<FormationRecord | null> {
  const res = await fetch(
    `${BASE}/diagnostic/${encodeURIComponent(studentName)}/formation?days=${days}`,
    { headers: { Authorization: `Bearer ${token}` } }
  )
  if (!res.ok) return null
  return res.json()
}

/**
 * The same ledger across the parent's own students, keyed by skill. Used
 * to arrange peer teaching from evidence of completed work — never to rank
 * children, which is why the payload has no per-student total.
 */
export async function fetchPodActivity(
  token: string,
  studentNames: string[],
  sinceDays = 90,
): Promise<PodWorkRoster> {
  // One repeated `students=` parameter per name, NOT a comma-joined list:
  // student_name is free text a parent types (max 50 chars, no character
  // restriction), so a comma in a name would have split it into two
  // students that don't exist and silently returned a short roster.
  const params = new URLSearchParams()
  for (const name of studentNames) params.append('students', name)
  params.set('since_days', String(sinceDays))
  const res = await fetch(
    `${BASE}/diagnostic/pod/activity?${params.toString()}`,
    { headers: { Authorization: `Bearer ${token}` } }
  )
  if (!res.ok) throw new Error('Failed to load the pod work roster')
  return res.json()
}

export async function buildLearnerProfile(
  token: string,
  studentName: string,
  sessionCount: number
): Promise<LearnerProfileData> {
  const res = await fetch(
    `${BASE}/narration/${encodeURIComponent(studentName)}/profile?session_count=${sessionCount}`,
    {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
    }
  )
  if (!res.ok) throw new Error(`Failed to build learner profile for ${studentName}`)
  return res.json()
}


// ── Parent-entered external & classical assessment evidence ─────────────────
// Never merge these values into Bede's diagnostic mastery engine. Scores
// and benchmark categories are reported by the educator, not computed here.
export type EducatorAssessmentFramework = 'dibels8' | 'classical' | 'external_other'
export type EducatorAssessmentAssistance = 'unaided' | 'with_a_hint' | 'with_help'
export type EducatorAssessmentBand =
  | 'not_reported'
  | 'core_negligible_risk'
  | 'core_minimal_risk'
  | 'strategic_some_risk'
  | 'intensive_at_risk'
  // Pre-upgrade labels retained to display older records accurately.
  | 'at_or_above_benchmark'
  | 'below_benchmark'
  | 'well_below_benchmark'
export type EducatorAssessmentScoreUnit = 'count' | 'correct_per_minute' | 'percent' | 'points' | 'other'
export type DibelsGrade = 'K' | '1' | '2' | '3' | '4' | '5' | '6' | '7' | '8'
export type DibelsWindow = 'beginning_of_year' | 'middle_of_year' | 'end_of_year' | 'progress_monitoring'
export interface AssessmentFrameworkMetadata {
  id: EducatorAssessmentFramework
  label: string
  supported_measures: string[]
  measure_units?: Record<string, EducatorAssessmentScoreUnit>
  grades?: DibelsGrade[]
  windows?: DibelsWindow[]
  reported_bands?: EducatorAssessmentBand[]
  administration: string
  interpretation: string
}
export async function fetchAssessmentFrameworks(token: string): Promise<AssessmentFrameworkMetadata[]> {
  const res = await fetch(`${BASE}/diagnostic/assessment-frameworks`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error('Could not load the current assessment framework catalog')
  return res.json()
}

export interface EducatorAssessmentInput {
  framework: EducatorAssessmentFramework
  measure: string
  assessed_on: string
  source_name: string
  score?: number | null
  score_unit?: EducatorAssessmentScoreUnit | null
  reported_band?: EducatorAssessmentBand | null
  assistance?: EducatorAssessmentAssistance | null
  assessed_grade?: DibelsGrade | null
  assessment_window?: DibelsWindow | null
}

export interface EducatorAssessmentRecord extends EducatorAssessmentInput {
  id: number
  student_name: string
  created_at: string
  record_status: 'educator_entered_unverified'
  quality_flags: string[]
}

export async function fetchEducatorAssessments(
  token: string, studentName: string,
): Promise<EducatorAssessmentRecord[]> {
  const res = await fetch(
    `${BASE}/diagnostic/${encodeURIComponent(studentName)}/assessment-records`,
    { headers: { Authorization: `Bearer ${token}` } },
  )
  if (!res.ok) throw new Error('Could not load educator-entered assessments')
  return res.json()
}

export async function saveEducatorAssessment(
  token: string, studentName: string, payload: EducatorAssessmentInput,
): Promise<EducatorAssessmentRecord> {
  const res = await fetch(
    `${BASE}/diagnostic/${encodeURIComponent(studentName)}/assessment-records`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify(payload),
    },
  )
  if (!res.ok) throw new Error('Could not save assessment. Check the fields and try again.')
  return res.json()
}

export async function removeEducatorAssessment(
  token: string, studentName: string, id: number,
): Promise<void> {
  const res = await fetch(
    `${BASE}/diagnostic/${encodeURIComponent(studentName)}/assessment-records/${id}`,
    { method: 'DELETE', headers: { Authorization: `Bearer ${token}` } },
  )
  if (!res.ok) throw new Error('Could not remove assessment')
}


// ── Classroom/household roster capacity from the signed Bede license ───
// Locuto's v1 10-person *messaging* Pod cap never caps the number of
// enrolled learners in a school. Organizational Locuto entitlement
// synchronization is not implemented; the API explicitly says so.
export interface RosterCapacity {
  schema_version: 1
  enrolled_students: number
  licensed_children: number | null
  remaining_licensed_children: number | null
  capacity_authority: 'signed_bede_license' | 'no_active_signed_student_limit'
  locuto_organization_max_children: null
  locuto_entitlement_verified: false
  locuto_messaging_pod_max_members: number
  messaging_limit_applies_to_student_roster: false
  roster_scope: 'one_installation'
}
/** Bede's address for other devices in the home, or null when setup found none. */
export async function fetchTabletAddress(token: string): Promise<string | null> {
  const res = await fetch(`${BASE}/pod/tablet-address`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error('Could not load the tablet address')
  return (await res.json()).origin
}

export async function fetchRosterCapacity(token: string): Promise<RosterCapacity> {
  const res = await fetch(`${BASE}/pod/roster-capacity`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error('Could not load roster capacity')
  return res.json()
}


// ── Standalone Classical Educator pilot ───────────────────────────────────
// This is NOT a parent session and never inherits admin permissions.
export interface InstructorAccount {
  id: string
  username: string
  enabled: boolean
  learner_count: number
}
export interface LocutoCapacity {
  provider: string
  integration_status: 'planning_only_not_connected'
  active_group_messages_enabled: false
  roster_or_student_data_transferred: false
  maximum_members: number
  minimum_members: number
  groups: Array<{ learner_count: number; member_count_including_educator: number }>
}
export interface DibelsProgress {
  source: string
  cannot_establish_causal_learning_efficacy: true
  data_quality: string
  automatic_benchmark_scoring: false
  total_dibels_records: number
  records_excluded_from_comparison: number
  series: Array<{
    measure: string
    assessed_grade: string
    unit: string
    same_instrument_same_grade_only: true
    points: Array<{
      date: string
      assessment_window: string | null
      score_as_reported: number
      difference_from_previous_same_grade_measure: number | null
      risk_category_as_reported: string | null
      source: string
      record_id: number
    }>
  }>
}

async function educatorApi<T>(path: string, token: string, method = 'GET', body?: unknown): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${token}`,
      ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    // Structured school-authorization answers get typed errors so the UI can
    // show the opt-in panel instead of a raw failure. They still extend
    // ApiRequestError, so describeFailure keeps working on them.
    const code = detail?.detail && typeof detail.detail === 'object' ? detail.detail.error : undefined
    if (res.status === 403 && code === 'school_authorization_required') {
      throw new SchoolAuthorizationRequiredError()
    }
    if (res.status === 409 && code === 'notice_changed') throw new NoticeChangedError()
    throw new ApiRequestError(
      res.status, typeof detail.detail === 'string' ? detail.detail : 'Educator request failed')
  }
  return res.status === 204 ? undefined as T : res.json()
}

// ── School data authorization (COPPA readiness) ────────────────────────────
// A school official must read and opt in to storing learner data for a campus
// before any learner data is stored. State comes from the server only.
export class SchoolAuthorizationRequiredError extends ApiRequestError {
  constructor() {
    super(403, 'School authorization required')
    this.name = 'SchoolAuthorizationRequiredError'
  }
}
export class NoticeChangedError extends ApiRequestError {
  constructor() {
    super(409, 'Notice changed')
    this.name = 'NoticeChangedError'
  }
}
export type SchoolAuthorizerRole = 'administrator' | 'teacher'
export interface SchoolDataAuthorization {
  authorized: boolean
  stale: boolean
  notice_hash: string
  notice_version: string
  notice_text: string
  authorized_at: string | null
  authorized_by: SchoolAuthorizerRole | null
}
const schoolAuthPath = (campusId: string) =>
  `/pilot/campuses/${encodeURIComponent(campusId)}/data-authorization`
export const fetchSchoolDataAuthorization = (token: string, campusId: string) =>
  educatorApi<SchoolDataAuthorization>(schoolAuthPath(campusId), token)
export const authorizeSchoolData = (
  token: string, campusId: string,
  body: { notice_hash: string; authorizer_name: string; authorizer_role: SchoolAuthorizerRole },
) => educatorApi<SchoolDataAuthorization>(schoolAuthPath(campusId), token, 'POST', body)
export const revokeSchoolData = (token: string, campusId: string, reason?: string) =>
  educatorApi<unknown>(`${schoolAuthPath(campusId)}/revoke`, token, 'POST',
    reason ? { reason } : {})

export async function fetchEducatorPilotMode(): Promise<{ enabled: boolean; shared_child_pin_disabled: boolean }> {
  const res = await fetch(`${BASE}/auth/educator-mode`)
  if (!res.ok) return { enabled: false, shared_child_pin_disabled: false }
  return res.json()
}

/** Real WebAuthn UV, using the browser-native helper shared with parent MFA. */
export async function educatorPasskeyLogin(username: string): Promise<LoginResult> {
  const { authenticateSecurityKey } = await import('./webauthn')
  const first = await fetch(`${BASE}/auth/educator-passkey/login/options`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username }), cache: 'no-store',
  })
  if (!first.ok) throw new Error('No active educator passkey is available. Contact your school administrator.')
  const ceremony = await first.json()
  const credential = await authenticateSecurityKey(ceremony.options)
  const verified = await fetch(`${BASE}/auth/educator-passkey/login/verify`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, ceremony_id: ceremony.ceremony_id, credential }),
    cache: 'no-store',
  })
  if (!verified.ok) throw new Error('Passkey verification did not succeed. Try again or contact your school.')
  return toLoginResult(await verified.json())
}

export async function educatorPasskeyEnroll(ticket_id: string, ticket_token: string): Promise<void> {
  const { registerSecurityKey } = await import('./webauthn')
  const request = { ticket_id, ticket_token }
  const first = await fetch(`${BASE}/auth/educator-passkey/register/options`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request), cache: 'no-store',
  })
  if (!first.ok) throw new Error('Invitation expired or invalid. Request a new invitation.')
  const ceremony = await first.json()
  const credential = await registerSecurityKey(ceremony.options)
  const verified = await fetch(`${BASE}/auth/educator-passkey/register/verify`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...request, ceremony_id: ceremony.ceremony_id, credential }),
    cache: 'no-store',
  })
  if (!verified.ok) throw new Error('Passkey enrollment could not be verified. Request a fresh invitation.')
}

/** The invite answer. With outbound mail configured the link is emailed and
 * never returned (`sent: true`). With no mail configured, the one-time link
 * comes back once, here, for the issuing administrator to hand over in
 * person (`delivery: 'shown_to_admin'`). Never store it. */
export interface PasskeyInviteResult {
  sent: boolean
  username: string
  delivery?: 'shown_to_admin'
  enrollment_url?: string
  expires_in_minutes?: number
}

export const invitePasskeyInstructor = (token: string, username: string, institutional_email: string) =>
  educatorApi<PasskeyInviteResult>('/auth/educator-passkey/invite',
    token, 'POST', { username, institutional_email })

/** Lost-passkey recovery. Same delivery rules as the invite: emailed when
 * mail is configured (`sent: true`, no link), otherwise the one-time link is
 * returned once for the administrator to hand over in person. */
export interface PasskeyRecoveryResult {
  sent: boolean
  delivery?: 'shown_to_admin'
  enrollment_url?: string
  expires_in_minutes?: number
}

export const recoverPasskeyInstructor = (token: string, educatorId: string, institutional_email: string) =>
  educatorApi<PasskeyRecoveryResult>(`/auth/educator-passkey/recovery/${encodeURIComponent(educatorId)}`,
    token, 'POST', { institutional_email })

export interface EducatorPasskeySummary {
  id: string
  created_at: string
}

export const fetchMyEducatorPasskeys = (token: string) =>
  educatorApi<EducatorPasskeySummary[]>('/auth/educator-passkey/credentials', token)

export const revokeMyEducatorPasskey = (token: string, id: string) =>
  educatorApi<{ revoked: boolean; all_previous_sessions_invalidated: boolean }>(
    `/auth/educator-passkey/credentials/${encodeURIComponent(id)}/revoke`, token, 'POST',
  )

export const fetchInstructors = (token: string) =>
  educatorApi<InstructorAccount[]>('/educators/accounts', token)

export const assignInstructorRoster = (token: string, educatorId: string, configs: SessionConfig[]) =>
  educatorApi<{ learner_count: number; new_learner_count: number; messaging: LocutoCapacity }>(
    `/educators/accounts/${encodeURIComponent(educatorId)}/roster`,
    token, 'PUT', { configs },
  )

export const disableInstructor = (token: string, educatorId: string) =>
  educatorApi<void>(
    `/educators/accounts/${encodeURIComponent(educatorId)}/disable`, token, 'POST',
  )

export const fetchInstructorRoster = (token: string) =>
  educatorApi<SessionConfig[]>('/educators/me/roster', token)

export const fetchInstructorFrameworks = (token: string) =>
  educatorApi<AssessmentFrameworkMetadata[]>('/educators/me/assessment-frameworks', token)

export const fetchInstructorDibelsProgress = (token: string, student: string) =>
  educatorApi<DibelsProgress>(
    `/educators/me/students/${encodeURIComponent(student)}/dibels-progress`, token,
  )

export const saveInstructorAssessment = (
  token: string, student: string, payload: EducatorAssessmentInput,
) =>
  educatorApi<EducatorAssessmentRecord>(
    `/educators/me/students/${encodeURIComponent(student)}/assessments`,
    token, 'POST', payload,
  )

export const fetchInstructorActivity = (token: string, student: string) =>
  educatorApi<{ total: number; skills: unknown[] }>(
    `/educators/me/students/${encodeURIComponent(student)}/activity`, token,
  )


// ── Valor pilot G2 teacher journey (/pilot/me/learners/*) ──────────────────
// UUID-scoped: every call names an immutable learner id the server re-checks
// against the educator's active campus grant. Display names are never keys.

export interface PilotLearner {
  learner_id: string
  campus_id: string
  display_name: string
}

export interface PilotEvidence {
  evidence_id: string
  recorded_at: string
  framework: 'dibels8' | 'classical' | 'external_other'
  measure: string
  assessed_on: string
  source_name: string
  score?: number | null
  score_unit?: string | null
  reported_band?: EducatorAssessmentBand | null
  assistance?: string | null
}

export interface PilotRecommendation {
  recommendation_id: string
  learner_id: string
  status: 'pending' | 'approved' | 'edited' | 'rejected'
  version: number
  // The only state that exists: delivery to a learner is unavailable
  // (Owner Decision 7, #585). Optional so an older server still type-checks.
  delivery_state?: 'NOT_REQUESTED'
  policy_version: string
  source_evidence_ids: string[]
  proposal: string
  rationale: string[]
  authorized_instruction: string | null
  created_at: string
  decided_at: string | null
}

export type PilotRecommendationResult =
  | ({ abstained: false } & PilotRecommendation)
  | { abstained: true; reason: string; policy_version: string }

export interface PilotDecisionInput {
  action: 'approve' | 'edit' | 'reject'
  expected_version: number
  edited_text?: string
  note?: string
}

export interface PilotLedger {
  chain_valid: boolean
  entries: Array<{ seq: number; action: string; educator_id: string; created_at: string; note: string | null }>
}

const pilot = (learnerId: string) => `/pilot/me/learners/${encodeURIComponent(learnerId)}`

export const fetchPilotLearners = (token: string) =>
  educatorApi<PilotLearner[]>('/pilot/me/learners', token)

export const fetchPilotEvidence = (token: string, learnerId: string) =>
  educatorApi<PilotEvidence[]>(`${pilot(learnerId)}/evidence`, token)

export const recordPilotEvidence = (token: string, learnerId: string, entry: EducatorAssessmentInput) =>
  educatorApi<PilotEvidence>(`${pilot(learnerId)}/evidence`, token, 'POST', entry)

export const fetchPilotRecommendations = (token: string, learnerId: string) =>
  educatorApi<PilotRecommendation[]>(`${pilot(learnerId)}/recommendations`, token)

export const requestPilotRecommendation = (token: string, learnerId: string) =>
  educatorApi<PilotRecommendationResult>(`${pilot(learnerId)}/recommendations`, token, 'POST')

export const decidePilotRecommendation = (
  token: string, learnerId: string, recommendationId: string, decision: PilotDecisionInput,
) => educatorApi<PilotRecommendation>(
  `${pilot(learnerId)}/recommendations/${encodeURIComponent(recommendationId)}/decision`,
  token, 'POST', decision,
)

export const fetchPilotLedger = (token: string, learnerId: string) =>
  educatorApi<PilotLedger>(`${pilot(learnerId)}/decisions`, token)

// A teacher-confirmed classroom quiz, saved against one roster learner.
// Classroom evidence only: never an official assessment or an export.
export interface PilotQuizResult {
  result_id: string
  submission_id: string
  recorded_at: string
  status: 'current' | 'superseded'
  supersedes: string | null
  superseded_by: string | null
  replayed: boolean
  title: string
  subject: string
  total: number
  possible: number
}

export const savePilotQuizResult = (
  token: string, learnerId: string,
  body: {
    submission_id: string
    confirmed: true
    quiz: TeacherQuiz
    results: { number: number; points: number | null }[]
    supersedes?: string | null
  },
) => educatorApi<PilotQuizResult>(`${pilot(learnerId)}/quiz-results`, token, 'POST', body)

// ── Canonical DIBELS record + separate teacher observation ────────────────
// Uses the existing campus UUID/learner UUID G1-gated routes. Official forms
// stay at the University of Oregon / authorized provider, not in this app.
export type OfficialMeasureStatus =
  | 'scored' | 'not_administered_by_rule' | 'not_administered_other'
  | 'skipped' | 'not_applicable' | 'interrupted' | 'invalid' | 'voided'
export type OfficialAdministrationState =
  | 'DRAFT' | 'READY_FOR_ADMINISTRATION' | 'IN_PROGRESS'
  | 'COMPLETED_PENDING_REVIEW' | 'FINALIZED' | 'EVIDENCE_AVAILABLE'
  | 'TEACHER_DECISION_PENDING' | 'TEACHER_DECISION_RECORDED'
  | 'INSTRUCTIONAL_PLAN_READY' | 'PROGRESS_MONITORING_SCHEDULED'
  | 'INTERRUPTED' | 'INVALID_ADMINISTRATION'
  | 'VOIDED_BY_TEACHER' | 'SUPERSEDED_WITH_AUDIT_LINK'

export interface OfficialMarks {
  started_at?: string | null
  ended_at?: string | null
  elapsed_seconds?: number | null
  last_item_attempted?: number | null
  correct_marks?: number | null
  error_marks?: number | null
  self_corrections?: number | null
  discontinue_rule_result?: 'not_checked' | 'met' | 'not_met' | 'not_applicable' | null
  interruption?: string | null
  administration_fidelity_note?: string | null
  accuracy_percent?: number | null
  teacher_reviewed?: boolean
}
export interface OfficialScoreEntry {
  measure: string
  administration_status: OfficialMeasureStatus
  raw_score: number | null
  score_unit: string | null
  reason?: string | null
  benchmark_label?: 'Well Below Benchmark' | 'Below Benchmark' | 'At Benchmark' | 'Above Benchmark' | null
  support_label?: 'Most Support' | 'Some Support' | 'Goal' | 'Above Goal' | null
  calculation_version?: string
  official_marks?: OfficialMarks | null
  composite_eligible?: boolean | null
}
export interface OfficialAssessment {
  assessment_id: string
  campus_id: string
  learner_id: string
  administrator_id: string
  instrument: 'dibels8'
  edition: string
  form_id: string
  measure: string
  grade: DibelsGrade
  administration_purpose: 'benchmark' | 'progress_monitoring' | 'instructional_check' | 'teacher_observation'
  instructional_cycle: string
  administered_at: string
  report_source: string
  official_benchmark_window: 'BOY' | 'MOY' | 'EOY' | 'none'
  state: OfficialAdministrationState
  snapshot_sha256: string | null
  scores?: OfficialScoreEntry[]
  finalized_at: string | null
}
export interface TeacherObservation {
  accuracy_fluency?: string
  error_patterns?: string
  administration_circumstances?: string
  narration_comprehension?: string
  curriculum_already_taught?: string
  teacher_interpretation?: string
  suggested_next_step?: string
}
export interface OfficialProposal {
  proposal_id: string
  assessment_id: string
  version: number
  proposed_next_step: string
  rationale: string[]
  status: string
}
export interface OfficialDataDay {
  proposed_next_steps: OfficialProposal[]
  prior_teacher_decisions: Array<{ assessment_id: string; action: string; outcome: { plan_id: string | null; plan_recorded: boolean; delivery_state: 'NOT_REQUESTED' } }>
  boundaries: { changes_official_scores: false; starts_instruction: false; delivers_instruction: false }
}
const officialBase = (campusId: string, learnerId: string) =>
  `/pilot/campuses/${encodeURIComponent(campusId)}/learners/${encodeURIComponent(learnerId)}`
export const fetchOfficialAssessments = (token: string, campusId: string, learnerId: string) =>
  educatorApi<OfficialAssessment[]>(`${officialBase(campusId, learnerId)}/assessments`, token)
export const fetchOfficialAssessment = (token: string, campusId: string, learnerId: string, id: string) =>
  educatorApi<OfficialAssessment>(`${officialBase(campusId, learnerId)}/assessments/${encodeURIComponent(id)}`, token)
export const createOfficialAssessment = (token: string, campusId: string, learnerId: string, payload: object) =>
  educatorApi<OfficialAssessment>(`${officialBase(campusId, learnerId)}/assessments`, token, 'POST', payload)
export const transitionOfficialAssessment = (
  token: string, campusId: string, learnerId: string, id: string, action: string, expectedState: OfficialAdministrationState,
  resolution?: string,
) => educatorApi<OfficialAssessment>(
  `${officialBase(campusId, learnerId)}/assessments/${encodeURIComponent(id)}/transitions`,
  token, 'POST', { action, expected_state: expectedState, ...(resolution ? { resolution } : {}) },
)
export const enterOfficialScores = (
  token: string, campusId: string, learnerId: string, id: string, scores: OfficialScoreEntry[],
) => educatorApi<OfficialAssessment>(
  `${officialBase(campusId, learnerId)}/assessments/${encodeURIComponent(id)}/scores`,
  token, 'PUT', { scores, responses: [] },
)
export const supersedeOfficialAssessment = (
  token: string, campusId: string, learnerId: string, id: string, reason: string,
) => educatorApi<OfficialAssessment>(
  `${officialBase(campusId, learnerId)}/assessments/${encodeURIComponent(id)}/supersede`,
  token, 'POST', { reason },
)

export const recordOfficialObservation = (
  token: string, campusId: string, learnerId: string, id: string, observation: TeacherObservation,
) => educatorApi<{ evidence_id: string }>(
  `${officialBase(campusId, learnerId)}/assessments/${encodeURIComponent(id)}/evidence`,
  token, 'POST', { teacher_observation: observation },
)
export const requestOfficialProposal = (token: string, campusId: string, learnerId: string, id: string) =>
  educatorApi<OfficialProposal | { abstained: true; reason: string }>(
    `${officialBase(campusId, learnerId)}/assessments/${encodeURIComponent(id)}/proposal`, token, 'POST')
export const fetchOfficialDataDay = (token: string, campusId: string, learnerId: string, cycle: string) =>
  educatorApi<OfficialDataDay>(
    `${officialBase(campusId, learnerId)}/data-day?cycle=${encodeURIComponent(cycle)}`, token)
export const decideOfficialProposal = (
  token: string, campusId: string, learnerId: string, id: string, proposalId: string,
  decision: { action: 'approve' | 'edit' | 'reject'; expected_version: number; edited_text?: string; rationale?: string },
) => educatorApi<{ action: string; authorized_text: string | null }>(
  `${officialBase(campusId, learnerId)}/assessments/${encodeURIComponent(id)}/proposals/${encodeURIComponent(proposalId)}/decision`,
  token, 'POST', decision,
)
export const recordOfficialPlan = (token: string, campusId: string, learnerId: string, id: string, text: string) =>
  educatorApi<{ plan_id: string; decision_id: string; delivery_state: 'NOT_REQUESTED'; status: string }>(
    `${officialBase(campusId, learnerId)}/assessments/${encodeURIComponent(id)}/plan`,
    token, 'POST', { plan_text: text },
  )

export interface OfficialTeacherArtifact {
  artifact_type: 'teacher_use_instructional_plan'
  status: 'teacher_approved_for_offline_use'
  campus_id: string; learner_id: string; assessment_id: string; plan_id: string
  decision_id: string; approved_by: string; approval_action: 'approve' | 'edit'
  assessment_snapshot_sha256: string; plan_text: string; prepared_at: string
  based_on: string[]
  delivery_state: 'NOT_REQUESTED'; disclaimer: string
}
export interface OfficialTeacherFollowUp {
  follow_up_id: string; assessment_id: string; plan_id: string; decision_id: string
  campus_id: string; learner_id: string; teacher_id: string; observed_on: string
  teaching_mode: 'in_person' | 'offline'; observation: string; next_step: string | null
  recorded_at: string; evidence_class: 'teacher_reported_follow_up'
  is_official_assessment: false
}

const officialPlanPath = (campusId: string, learnerId: string, assessmentId: string, planId: string) =>
  `${officialBase(campusId, learnerId)}/assessments/${encodeURIComponent(assessmentId)}/plans/${encodeURIComponent(planId)}`

export const fetchTeacherArtifact = (token: string, campusId: string, learnerId: string, assessmentId: string, planId: string) =>
  educatorApi<OfficialTeacherArtifact>(`${officialPlanPath(campusId, learnerId, assessmentId, planId)}/artifact`, token)
export const fetchTeacherFollowUps = (token: string, campusId: string, learnerId: string, assessmentId: string, planId: string) =>
  educatorApi<OfficialTeacherFollowUp[]>(`${officialPlanPath(campusId, learnerId, assessmentId, planId)}/follow-ups`, token)
export const recordTeacherFollowUp = (
  token: string, campusId: string, learnerId: string, assessmentId: string, planId: string,
  body: { observed_on: string; teaching_mode: 'in_person' | 'offline'; observation: string; next_step?: string },
) => educatorApi<OfficialTeacherFollowUp>(
  `${officialPlanPath(campusId, learnerId, assessmentId, planId)}/follow-ups`, token, 'POST', body,
)

// ── Valor pilot: owner-led learner deletion ────────────────────────────────
// Every call needs the administrator passkey; ElevationPrompt asks for it.
// There is deliberately no session plan or session launch here: delivering
// approved instruction to a learner stays unavailable (Owner Decision 7,
// #585; homeschool-api/tests/test_valor_pilot_delivery_disabled.py).

export interface PilotOwnerCampus { campus_id: string; title: string; enabled: boolean }
export interface PilotOwnerLearner extends PilotLearner { enabled: boolean }
export interface PilotDeletionReceipt {
  receipt_id: string
  campus_id: string
  learner_id: string
  actor: string
  deleted_counts: Record<string, number>
  remaining_counts: Record<string, number>
  deleted_at: string
  receipt_sha256: string
  hash_verified?: boolean
}

const owner = (path: string) => `/pilot/owner${path}`

export const fetchPilotOwnerCampuses = (token: string) =>
  educatorApi<PilotOwnerCampus[]>(owner('/campuses'), token)
export interface PilotCampusStopResult {
  campus_id: string
  status: 'disabled'
  memberships_disabled: number
  grants_revoked: number
  prior_educator_sessions_invalidated: boolean
  learner_records_preserved: boolean
}
export const disablePilotOwnerCampus = (token: string, campusId: string, confirmTitle: string) =>
  educatorApi<PilotCampusStopResult>(
    owner(`/campuses/${encodeURIComponent(campusId)}/disable`),
    token, 'POST', { confirm_campus_id: campusId, confirm_title: confirmTitle },
  )
export const fetchPilotOwnerLearners = (token: string, campusId: string) =>
  educatorApi<PilotOwnerLearner[]>(owner(`/campuses/${encodeURIComponent(campusId)}/learners`), token)
export const deletePilotLearner = (
  token: string, campusId: string, learnerId: string, confirmDisplayName: string,
) => educatorApi<PilotDeletionReceipt>(
  owner(`/campuses/${encodeURIComponent(campusId)}/learners/${encodeURIComponent(learnerId)}/delete`),
  token, 'POST', { confirm_learner_id: learnerId, confirm_display_name: confirmDisplayName },
)
export const fetchPilotDeletionReceipts = (token: string) =>
  educatorApi<PilotDeletionReceipt[]>(owner('/deletion-receipts'), token)


// ── Practice Coach (docs/PRACTICE_COACH.md) ──────────────────────────────
// Parent-only. The backend reads, diagnoses and drafts; nothing reaches the
// child until a parent approves a set.

export type TeacherMark = 'correct' | 'incorrect' | 'partial' | 'unmarked'

export interface PracticeItemReading {
  number: number
  prompt: string
  stimulus?: string | null
  diagram?: DiagramSpec | null
  student_response?: string | null
  teacher_mark: TeacherMark
  teacher_correction?: string | null
  confidence: number
  ask_parent?: string | null
  /** The parent left it out because it was read wrongly; the server never
   *  diagnoses, counts or plans from it. */
  excluded?: boolean
}

export interface PracticeSection {
  label: string
  instructions: string
  required_format: 'complete_sentence' | 'single_word' | 'color_fill' | 'free' | 'unknown'
  word_bank: string[]
  items: PracticeItemReading[]
}

export interface GradedAssessment {
  subject: string
  sections: PracticeSection[]
}

export interface PracticeReading {
  id: number
  status: 'needs_review' | 'confirmed'
  assessment: GradedAssessment
  ask_parent: string[]
  teacher_mark_count: { correct: number; total: number; source: 'teacher_marks' }
  /** Pages read by this request (a PDF counts each page). */
  pages_read?: number
}

export interface PracticeSetItem {
  kind: 'drill' | 'sentence_habit' | 'retrieval'
  target: string
  prompt: string
  expected_answer: string
  hint: string
  diagram?: DiagramSpec | null
}

export interface PracticeSetDraft {
  targets: string[]
  mode: 'drill' | 'retrieval'
  est_minutes: number
  items: PracticeSetItem[]
  parent_script: string
  recheck_schedule: string[]
}

export interface PracticePlan {
  summary: string
  diagnosis: {
    errors: { item_ref: string; category: string; evidence: string; audience: 'parent_and_child' | 'parent_only' }[]
    strengths: { category: string; note: string }[]
    ask_parent: string[]
  }
  practice_set: PracticeSetDraft | null
  set_id: number | null
  status: 'draft' | null
}

export interface PracticeDeliveryItem {
  index: number
  prompt: string
  hint: string
  diagram?: DiagramSpec | null
}

export interface PracticeDeliverySet {
  id: number
  items: PracticeDeliveryItem[]
  completed_indices: number[]
}

export interface ReadingRoute {
  local_available: boolean
  // Reads photos. Withheld while photo reading with a cloud provider is off.
  cloud_provider: string | null
  // Drafts a quiz from typed text only (no photos), with the parent's tick.
  draft_provider?: string | null
}

/** A refusal the parent can act on: the backend wants consent to send the
 *  pages to `provider` for this upload only. */
export class PracticeConsentRequired extends Error {
  constructor(public provider: string | null, message: string) {
    super(message)
  }
}

async function practiceFetch<T>(token: string, path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}/practice${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}`, ...(init?.headers || {}) },
  })
  if (!res.ok) {
    let detail: unknown = null
    try { detail = (await res.json())?.detail } catch { /* not json */ }
    if (res.status === 409 && detail && typeof detail === 'object' && (detail as { consent_required?: boolean }).consent_required) {
      const d = detail as { provider: string | null; message: string }
      throw new PracticeConsentRequired(d.provider, d.message)
    }
    throw new Error(typeof detail === 'string' ? detail : 'The practice coach could not complete that step.')
  }
  return res.json()
}

export type VoiceStatus = {
  configured: boolean
  where: 'local' | 'cloud' | null
  /** Why there is no voice: turned off on purpose, or setup not finished. */
  reason?: 'off' | 'not_set_up' | null
  available?: boolean
}

/** A free recording of this week's Art & Music composer work, from GET
 *  /tutor/composer-recording. Only ever a recording a person opened and
 *  confirmed; the browser opens `url` in a new tab itself. */
export interface ComposerRecording {
  title: string
  performer?: string | null
  year?: string | null
  url: string
  host: string
  licence: string
  composer: string
  work_title: string
  movement: string
}

/** This week's free recording link, or null: none for this work, an
 *  installation that keeps everything on this computer, an older server, or any
 *  failure. Sends only a grade and term; nothing about the child. */
export async function fetchComposerRecording(
  token: string,
  grade: string,
  currentTerm: number,
  termSchedule: string,
  localDate: string,
): Promise<ComposerRecording | null> {
  try {
    const qs = new URLSearchParams({
      grade, current_term: String(currentTerm), term_schedule: termSchedule, local_date: localDate,
    })
    const res = await fetch(`${BASE}/tutor/composer-recording?${qs}`, { headers: { Authorization: `Bearer ${token}` } })
    if (!res.ok) return null
    const data = await res.json()
    const r = data?.recording
    if (!r || typeof r.url !== 'string' || !r.url.startsWith('https://') || typeof r.host !== 'string') return null
    return r as ComposerRecording
  } catch {
    return null
  }
}

/** Whether Bede has a voice on this deployment, where it runs, and whether
 *  it can speak right now in this session's language (GET /tutor/voice). Null when it cannot be told, including an older server
 *  without the route, so the notice simply does not show. */
export async function fetchVoiceStatus(token: string): Promise<VoiceStatus | null> {
  try {
    const res = await fetch(`${BASE}/tutor/voice`, { headers: { Authorization: `Bearer ${token}` } })
    if (!res.ok) return null
    const data = await res.json()
    if (typeof data?.configured !== 'boolean') return null
    return {
      configured: data.configured,
      where: data.where === 'local' || data.where === 'cloud' ? data.where : null,
      ...(data.reason === 'off' || data.reason === 'not_set_up' ? { reason: data.reason } : {}),
      ...(typeof data.available === 'boolean' ? { available: data.available } : {}),
    }
  } catch {
    return null
  }
}

/** Whether Practice Coach is on for this installation (PRACTICE_COACH_ENABLED).
 *  Its cards are shown only on a clear yes. A server too old to have this
 *  route (404) always had Coach on, so it reads as on; any other failure
 *  reads as off, since Coach's own routes would fail the same way. */
export async function fetchPracticeCoachEnabled(token: string): Promise<boolean> {
  try {
    const res = await fetch(`${BASE}/practice/status`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (res.status === 404) return true
    if (!res.ok) return false
    const data = await res.json()
    return data?.enabled === true
  } catch {
    return false
  }
}

export const fetchPracticePacks = (token: string) =>
  practiceFetch<{ id: string; display_name: string }[]>(token, '/packs')

export const fetchReadingRoute = (token: string) =>
  practiceFetch<ReadingRoute>(token, '/reading-route')

export const readPracticePhotos = (
  token: string, studentName: string,
  body: {
    subject: string; pages: { data: string }[]; route?: 'local' | 'cloud'; cloud_consent: boolean
    /** A long upload goes in parts: the page number this part starts at, and the record it continues. */
    first_page?: number; continues_record?: number; progress_id?: string
  },
) => practiceFetch<PracticeReading>(token, `/${encodeURIComponent(studentName)}/assessments/read`, {
  method: 'POST', body: JSON.stringify(body),
})

/** How far a reading has got (null when the server does not know). */
export const fetchReadingProgress = (token: string, id: string, educator = false) =>
  practiceFetch<{ stage: 'checking' | 'reading' | 'drafting'; done: number; total: number | null }>(
    token, `${educator ? '/educator' : ''}/progress/${encodeURIComponent(id)}`,
  ).catch(() => null)

export const confirmPracticeReading = (token: string, studentName: string, id: number, assessment: GradedAssessment) =>
  practiceFetch<PracticeReading>(token, `/${encodeURIComponent(studentName)}/assessments/${id}`, {
    method: 'PUT', body: JSON.stringify({ assessment }),
  })

export const planPractice = (token: string, studentName: string, id: number) =>
  practiceFetch<PracticePlan>(token, `/${encodeURIComponent(studentName)}/assessments/${id}/plan`, { method: 'POST' })

export const approvePracticeSet = (token: string, studentName: string, setId: number, practiceSet?: PracticeSetDraft) =>
  practiceFetch<{ id: number; status: 'approved' }>(token, `/${encodeURIComponent(studentName)}/sets/${setId}/approve`, {
    method: 'POST', body: JSON.stringify({ practice_set: practiceSet ?? null }),
  })

export const discardPracticeSet = (token: string, studentName: string, setId: number) =>
  practiceFetch<{ id: number; status: 'discarded' }>(token, `/${encodeURIComponent(studentName)}/sets/${setId}/discard`, {
    method: 'POST',
  })

export const fetchPracticeDelivery = (token: string, studentName: string) =>
  practiceFetch<PracticeDeliverySet[]>(token, `/${encodeURIComponent(studentName)}/delivery`)

export const recordPracticeOutcome = (
  token: string, studentName: string, setId: number, itemIndex: number, response: string,
) => practiceFetch<{ recorded: true; already_recorded: boolean }>(
  token, `/${encodeURIComponent(studentName)}/sets/${setId}/outcomes`, {
    method: 'POST',
    body: JSON.stringify({ item_index: itemIndex, response }),
  },
)

// ── Quizzes and exams drafted from an existing one (docs/PRACTICE_COACH.md) ──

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
  route: ReadingRoute
}

export const fetchQuizOptions = (token: string) =>
  practiceFetch<QuizOptions>(token, '/quiz-options')

export const generateQuiz = (
  token: string, studentName: string,
  body: {
    subject: string; grade: string; kind: QuizKind; level: QuizLevel; question_count: number
    focus?: string; source_text?: string; pages: { data: string }[]; cloud_consent: boolean
    /** A long upload's pages, copied out as text part by part (copyQuizSource). */
    source_pages_text?: string
    progress_id?: string
  },
) => practiceFetch<{ quiz: GeneratedQuiz; report: { answers_recomputed: number; dropped: number; short_by: number } }>(
  token, `/${encodeURIComponent(studentName)}/quizzes/generate`, { method: 'POST', body: JSON.stringify(body) },
)

export interface QuizSourcePart {
  subject: string; pages: { data: string }[]; cloud_consent: boolean; first_page: number; progress_id?: string
}

/** One part of a long quiz source, copied out as text. Nothing is stored. */
export const copyQuizSource = (token: string, studentName: string, body: QuizSourcePart) =>
  practiceFetch<{ text: string; pages_read: number }>(
    token, `/${encodeURIComponent(studentName)}/quizzes/source`, { method: 'POST', body: JSON.stringify(body) },
  )

export const copyEducatorQuizSource = (token: string, body: QuizSourcePart) =>
  practiceFetch<{ text: string; pages_read: number }>(
    token, '/educator/quiz/source', { method: 'POST', body: JSON.stringify(body) },
  )

// Teachers draft on the school's own model only; no learner is named.
export const fetchEducatorQuizOptions = (token: string) =>
  practiceFetch<QuizOptions>(token, '/educator/quiz-options')

export const generateEducatorQuiz = (
  token: string,
  body: Parameters<typeof generateQuiz>[2],
) => practiceFetch<Awaited<ReturnType<typeof generateQuiz>>>(
  token, '/educator/quiz/generate', { method: 'POST', body: JSON.stringify(body) },
)

// ── Teacher quizzes with reviewable answer keys (docs/PRACTICE_COACH.md) ──
// Local model only, nothing stored, no learner named. The teacher keeps a
// quiz as a file they export and import.

export type QuestionType = QuizQuestion['type']
/** teacher: typed by the teacher. page: read off their uploaded page. bede: Bede's suggestion. */
export type KeySource = 'teacher' | 'page' | 'bede'

export interface TeacherQuestion {
  number: number
  type: QuestionType
  prompt: string
  stimulus?: string | null
  options: string[]
  answer: string
  accepted_answers: string[]
  rubric?: string | null
  scoring_guidance?: string | null
  points: number
  key_source: KeySource
  key_approved: boolean
  answer_check?: 'computed' | 'checked' | 'verify' | null
  reading_note?: string | null
}

export interface TeacherQuiz {
  format: 'bede.teacher-quiz'
  version: 1
  title: string
  subject: string
  grade: string
  questions: TeacherQuestion[]
  approved: boolean
}

export interface QuizProblem {
  number: number | null
  problem: string
}

export interface StudentResponse {
  number: number
  response: string | null
}

export type ReviewReason = 'reading_uncertain' | 'not_in_key' | 'response_unclear' | 'rubric_proposal' | 'no_rubric' | 'not_found'

export interface ProposedScore {
  number: number
  response: string | null
  max_points: number
  proposed_points: number | null
  method: 'key_match' | 'numeric' | 'rubric_proposal' | 'teacher_scores'
  needs_teacher: boolean
  reasons: ReviewReason[]
  reading_note?: string | null
  rubric_reason?: string | null
}

/** The server refused to approve or use a quiz; `problems` says what to settle. */
export class TeacherQuizProblems extends Error {
  constructor(public problems: QuizProblem[], message: string) {
    super(message)
  }
}

async function teacherQuizFetch<T>(token: string, path: string, body: unknown): Promise<T> {
  const res = await fetch(`${BASE}/practice/educator/teacher-quiz/${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify(body),
  })
  if (!res.ok) {
    let detail: unknown = null
    try { detail = (await res.json())?.detail } catch { /* not json */ }
    if (detail && typeof detail === 'object') {
      const d = detail as { problems?: QuizProblem[]; consent_required?: boolean; provider?: string; message?: string }
      if (d.problems) throw new TeacherQuizProblems(d.problems, d.message ?? '')
      if (d.consent_required) throw new PracticeConsentRequired(d.provider ?? null, d.message ?? '')
      if (d.message) throw new Error(d.message)
    }
    throw new Error(typeof detail === 'string' ? detail : 'That step could not be completed.')
  }
  return res.json()
}

export const reviewTeacherQuiz = (token: string, quiz: TeacherQuiz) =>
  teacherQuizFetch<{ quiz: TeacherQuiz; problems: QuizProblem[] }>(token, 'review', { quiz })

export const approveTeacherQuiz = (token: string, quiz: TeacherQuiz) =>
  teacherQuizFetch<{ quiz: TeacherQuiz; problems: QuizProblem[] }>(token, 'approve', { quiz })

export const extractTeacherQuiz = (
  token: string,
  body: { subject: string; grade: string; pages: { data: string }[]; source_text?: string; upload_consent: boolean },
) => teacherQuizFetch<{ quiz: TeacherQuiz; problems: QuizProblem[] }>(token, 'extract', body)

export const scoreTeacherQuiz = (
  token: string,
  body: { quiz: TeacherQuiz; pages: { data: string }[]; responses: StudentResponse[]; upload_consent: boolean },
) => teacherQuizFetch<{ results: ProposedScore[]; possible: number; read_by: string | null }>(token, 'score', body)

export const finalizeTeacherQuiz = (
  token: string,
  body: { quiz: TeacherQuiz; results: { number: number; points: number | null }[] },
) => teacherQuizFetch<{ results: { number: number; points: number; max_points: number }[]; total: number; possible: number }>(
  token, 'finalize', body,
)

// ── Map-reading practice for K-2 (homeschool-api/services/map_practice.py) ──
// The server draws every map and checks every answer. Nothing typed is sent:
// an answer is a tapped square, one of the offered choices, or spoken words.

export type { MapCell, MapScene, MapTask, MapReveal, MapLesson, MapAnswerResult } from './mapPracticeTypes'

async function mapPracticeFetch<T>(token: string, path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}/map-practice${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}`, ...(init?.headers || {}) },
  })
  if (!res.ok) throw new Error(`map practice ${res.status}`)
  return res.json()
}

export const fetchMapLesson = (token: string, studentName: string) =>
  mapPracticeFetch<MapLesson>(token, `/${encodeURIComponent(studentName)}/lesson`)

export const answerMapTask = (
  token: string, studentName: string, lessonId: string,
  phase: 'together' | 'your_turn', index: number,
  answer: { cell: MapCell } | { choice: string } | { spoken: string },
) => mapPracticeFetch<MapAnswerResult>(
  token, `/${encodeURIComponent(studentName)}/lessons/${encodeURIComponent(lessonId)}/answers`,
  { method: 'POST', body: JSON.stringify({ phase, index, ...answer }) },
)

// ── K-2 phonics practice (homeschool-api/routers/k2_practice.py) ──────────────
// The server builds every word and checks every answer; nothing a child types
// or says is kept, and nothing here reaches an AI provider.

export type { PhonicsGrapheme, PhonicsTask, PhonicsLesson, PhonicsAnswerResult } from './k2PhonicsTypes'

async function phonicsFetch<T>(token: string, path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}/k2-practice${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}`, ...(init?.headers || {}) },
  })
  if (!res.ok) throw new Error(`phonics practice ${res.status}`)
  return res.json()
}

/** `audio: false` tells the server this device cannot speak the round, so it
 * leaves out questions that work only by ear. It never chooses a level. */
export const fetchPhonicsLesson = (token: string, studentName: string, audio = true) =>
  phonicsFetch<PhonicsLesson>(
    token, `/${encodeURIComponent(studentName)}/phonics/lesson${audio ? '' : '?audio=false'}`,
  )

export const answerPhonicsTask = (
  token: string, studentName: string, lessonId: string,
  phase: 'together' | 'your_turn', index: number,
  answer: { choice: string } | { spoken: string },
) => phonicsFetch<PhonicsAnswerResult>(
  token, `/${encodeURIComponent(studentName)}/phonics/lessons/${encodeURIComponent(lessonId)}/answers`,
  { method: 'POST', body: JSON.stringify({ phase, index, ...answer }) },
)

/** Sound Time's spelling step (grades 1 and 2). The level comes from the
 * child's saved grade; every word is spoken, so it is only asked for when
 * Bede's voice can speak. */
export const fetchSpellingLesson = (token: string, studentName: string) =>
  phonicsFetch<SpellingLesson>(token, `/${encodeURIComponent(studentName)}/spelling/lesson`)

/** One spelling: the tile positions tapped, in order. */
export const answerSpellingTask = (
  token: string, studentName: string, lessonId: string,
  phase: 'together' | 'your_turn', index: number, tiles: number[],
) => phonicsFetch<SpellingAnswerResult>(
  token, `/${encodeURIComponent(studentName)}/spelling/lessons/${encodeURIComponent(lessonId)}/answers`,
  { method: 'POST', body: JSON.stringify({ phase, index, tiles }) },
)

/** A Letter Time lesson (docs/K2_PRACTICE.md §5.2). The level and the letter
 * shapes come from the child's saved grade and handwriting style. */
export const fetchHandwritingLesson = (token: string, studentName: string, audio = true) =>
  phonicsFetch<HandwritingLesson>(
    token, `/${encodeURIComponent(studentName)}/handwriting/lesson${audio ? '' : '?audio=false'}`,
  )

/** That a Letter Time round was finished. Only the count of "Your turn"
 * items is sent: the child's writing never leaves the device. */
export const finishHandwritingRound = (token: string, studentName: string, lessonId: string, written: number) =>
  phonicsFetch<HandwritingDoneResult>(
    token, `/${encodeURIComponent(studentName)}/handwriting/lessons/${encodeURIComponent(lessonId)}/done`,
    { method: 'POST', body: JSON.stringify({ written }) },
  )

/** `audio: false` tells the server this device cannot speak the round. No
 * math question works only by ear, so the lesson is the same either way. */
export const fetchMathLesson = (token: string, studentName: string, audio = true) =>
  phonicsFetch<MathLesson>(
    token, `/${encodeURIComponent(studentName)}/math/lesson${audio ? '' : '?audio=false'}`,
  )

export const answerMathTask = (
  token: string, studentName: string, lessonId: string,
  phase: 'together' | 'your_turn', index: number,
  answer: { choice: string } | { spoken: string },
) => phonicsFetch<PhonicsAnswerResult>(
  token, `/${encodeURIComponent(studentName)}/math/lessons/${encodeURIComponent(lessonId)}/answers`,
  { method: 'POST', body: JSON.stringify({ phase, index, ...answer }) },
)

// ── Music Practice, grades 3-12 (homeschool-api/routers/music_practice.py) ──

async function musicFetch<T>(token: string, path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}/music-practice${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}`, ...(init?.headers || {}) },
  })
  if (!res.ok) throw new Error(`music practice ${res.status}`)
  return res.json()
}

/** A Music Practice lesson. The level (3-5, 6-8 or 9-12) and the focus come
 * from the student's saved grade and saved music record, never from this call. */
export const fetchMusicLesson = (token: string, studentName: string) =>
  musicFetch<MusicLesson>(token, `/${encodeURIComponent(studentName)}/lesson`)

/** One tapped choice. Nothing else is ever sent. */
export const answerMusicTask = (
  token: string, studentName: string, lessonId: string,
  phase: 'together' | 'your_turn', index: number, choice: string,
) => musicFetch<MusicAnswerResult>(
  token, `/${encodeURIComponent(studentName)}/lessons/${encodeURIComponent(lessonId)}/answers`,
  { method: 'POST', body: JSON.stringify({ phase, index, choice }) },
)

// ── Logic practice, grades 3-12 (homeschool-api/routers/logic_practice.py) ──

async function logicFetch<T>(token: string, path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}/logic-practice${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}`, ...(init?.headers || {}) },
  })
  if (!res.ok) throw new Error(`logic practice ${res.status}`)
  return res.json()
}

/** A logic practice lesson. The level (3-5 or 6-12) and the focus come from
 * the student's saved grade and saved logic record, never from this call. */
export const fetchLogicLesson = (token: string, studentName: string) =>
  logicFetch<LogicLesson>(token, `/${encodeURIComponent(studentName)}/lesson`)

/** One tapped choice. Nothing else is ever sent. */
export const answerLogicTask = (
  token: string, studentName: string, lessonId: string,
  phase: 'together' | 'your_turn', index: number, choice: string,
) => logicFetch<LogicAnswerResult>(
  token, `/${encodeURIComponent(studentName)}/lessons/${encodeURIComponent(lessonId)}/answers`,
  { method: 'POST', body: JSON.stringify({ phase, index, choice }) },
)

// ── Play It Back, grades 3-12 (homeschool-api/routers/play_back.py) ──

export interface PlayBackMelody {
  melody_id: string
  /** The note names, in the session's language. */
  notes: string[]
  /** The melody as a WAV, base64. */
  sound: string
}

export interface PlayBackResult {
  heard: boolean
  right: boolean
  /** How many notes from the start were right. */
  matched: number
  next_note?: string
  /** A short fanfare (WAV, base64), sent only when the melody was right. */
  cheer?: string
}

async function playBackFetch<T>(token: string, path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}/play-back${path}`, {
    ...init,
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error(`play it back ${res.status}`)
  return res.json()
}

export const fetchPlayBackMelody = (token: string, studentName: string) =>
  playBackFetch<PlayBackMelody>(token, `/${encodeURIComponent(studentName)}/melody`)

export const sendPlayBackRecording = (token: string, studentName: string, melodyId: string, recording: Blob) => {
  const form = new FormData()
  form.append('recording', recording, 'play-back.wav')
  return playBackFetch<PlayBackResult>(
    token, `/${encodeURIComponent(studentName)}/melodies/${encodeURIComponent(melodyId)}/attempts`,
    { method: 'POST', body: form },
  )
}

export async function reviewLocalRecords(token: string, name: string) {
  const res = await fetch(`${BASE}/pod/records/review`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({ student_name: name }),
    cache: 'no-store',
    redirect: 'error',
  })
  if (!res.ok) throw new Error('Record review failed')
  const data = await res.json()
  if (data.student_name !== name || !data.tables || !data.counts) throw new Error('Invalid records')
  return data as { student_name: string; counts: Record<string, number>; tables: Record<string, unknown[]> }
}
