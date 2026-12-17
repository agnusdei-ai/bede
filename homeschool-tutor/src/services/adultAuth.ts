// Sign-in without a password for the parent and school administrator
// (homeschool-api/routers/adult_signin.py).
import {
  authenticateSecurityKey, registerSecurityKey,
  type JsonCreationOptions, type JsonRequestOptions,
} from './webauthn'
import { getOrCreateDeviceId } from '../utils/deviceId'

const BASE = '/api/auth/adult'

export interface AdultStatus {
  enrolled: boolean
  methods: ('passkey' | 'authenticator_and_pin')[]
  passkeys_available: boolean
  email_recovery: boolean
  /** false when setup never gave anyone a password. */
  password?: boolean
}

export class AdultAuthError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}

async function post<T>(path: string, body?: object, token?: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(body ?? {}),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new AdultAuthError(typeof err.detail === 'string' ? err.detail : '', res.status)
  }
  return res.json()
}

/** null when the server has no such sign-in, or cannot be reached. */
export async function fetchAdultStatus(): Promise<AdultStatus | null> {
  try {
    const res = await fetch(`${BASE}/status`)
    if (!res.ok) return null
    const data = await res.json()
    return Array.isArray(data?.methods) ? data : null
  } catch {
    return null
  }
}

interface Challenge<T> { ceremony_id: string; options: T }

async function assertion(path: string, token?: string) {
  const c = await post<Challenge<JsonRequestOptions>>(path, undefined, token)
  return { ceremony_id: c.ceremony_id, credential: await authenticateSecurityKey(c.options) }
}

function deviceFields(locale: string) {
  const deviceId = getOrCreateDeviceId()
  return { locale, ...(deviceId ? { device_id: deviceId } : {}) }
}

type Session = { access_token: string }

export async function signInWithPasskey(locale: string): Promise<string> {
  const proof = await assertion('/login/passkey/options')
  return (await post<Session>('/login/passkey', { ...proof, ...deviceFields(locale) })).access_token
}

export async function signInWithCode(pin: string, code: string, locale: string): Promise<string> {
  return (await post<Session>('/login/code', { pin, code, ...deviceFields(locale) })).access_token
}

/** `currentPin` is sent only for an emailed link, which needs it. */
const ticketBody = (ticket: string, currentPin?: string) => ({ ticket, ...(currentPin ? { pin: currentPin } : {}) })

/** The Kit to keep, if a new one was made (`kit` is empty when the family keeps theirs). */
export interface IssuedKit { kit: string; id: string; replaced: boolean }
type Enrolled = { recovery_kit: string | null; kit_id?: string; replaced?: boolean }
const issued = (done: Enrolled): IssuedKit => ({ kit: done.recovery_kit ?? '', id: done.kit_id ?? '', replaced: !!done.replaced })

export async function enrolPasskey(ticket: string, pin: string, needsPin: boolean): Promise<IssuedKit> {
  const c = await post<Challenge<JsonCreationOptions>>(
    '/enrol/passkey/options', ticketBody(ticket, needsPin ? pin : undefined))
  const credential = await registerSecurityKey(c.options)
  return issued(await post<Enrolled>('/enrol/passkey', { ticket, pin, ceremony_id: c.ceremony_id, credential }))
}

export function startAuthenticator(ticket: string, pin: string, needsPin: boolean) {
  return post<{ secret: string; otpauth_uri: string }>(
    '/enrol/authenticator/options', ticketBody(ticket, needsPin ? pin : undefined))
}

export async function finishAuthenticator(ticket: string, pin: string, code: string): Promise<IssuedKit> {
  return issued(await post<Enrolled>('/enrol/authenticator', { ticket, pin, code }))
}

export type SecondFactor = { fingerprint: true } | { code: string } | { recovery_kit: string }

/** The PIN and one other factor give a fresh setup link. */
export async function recover(pin: string, factor: SecondFactor): Promise<string> {
  const proof = 'fingerprint' in factor ? await assertion('/login/passkey/options') : factor
  return (await post<{ enrolment_url: string }>('/recovery/verify', { pin, ...proof })).enrolment_url
}

export async function emailSetupLink(): Promise<void> {
  await post('/recovery/email')
}

export async function elevateWithPasskey(token: string): Promise<void> {
  const proof = await assertion('/elevate/options', token)
  await post('/elevate', proof, token)
}

export async function elevateWithCode(token: string, pin: string, code: string): Promise<void> {
  await post('/elevate', { pin, code }, token)
}
