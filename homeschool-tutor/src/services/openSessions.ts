// Signing out on the server, whether sign-in is paused for an update, and who
// is signed in (homeschool-api/routers/open_sessions.py).

const BASE = '/api'

/** Longest a sign-out waits for saves that are still being sent. */
export const SAVES_LEFT_MS = 10_000
/** A lesson or essay closing with the sign-out sends its last save as it goes. */
const CLOSING_MS = 100

const sending = new Set<Promise<unknown>>()

/** Remember a request until the server answers it (GlobalAuthInterceptor). */
export function trackRequest(request: Promise<unknown>): void {
  const done = () => { sending.delete(request) }
  sending.add(request)
  request.then(done, done)
}

const pause = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

/**
 * Ends this sign-in on the server. This device is signed out already and does
 * not wait. The last saves go first: the server refuses them once the sign-in
 * has ended. If the server cannot be reached, it counts this sign-in as open
 * until its token expires (core/open_sessions.py), and nobody is told off.
 */
export async function signOutOnServer(token: string): Promise<void> {
  await pause(CLOSING_MS)
  const giveUp = Date.now() + SAVES_LEFT_MS
  while (sending.size > 0 && Date.now() < giveUp) {
    await Promise.race([Promise.allSettled([...sending]), pause(giveUp - Date.now())])
  }
  try {
    await fetch(`${BASE}/auth/logout`, {
      method: 'POST', headers: { Authorization: `Bearer ${token}` }, keepalive: true,
    })
  } catch {
    // See above.
  }
}

/** True only when the server says so; a server that cannot answer is not "being updated". */
export async function fetchSignInPaused(): Promise<boolean> {
  try {
    const res = await fetch(`${BASE}/auth/sign-in-state`, { cache: 'no-store' })
    return res.ok && (await res.json()).paused === true
  } catch {
    return false
  }
}

export interface OpenSession {
  role: 'parent' | 'child' | 'educator'
  name: string | null
  device: string
  since: string
  until: string
  this_device: boolean
}

export async function fetchOpenSessions(token: string): Promise<OpenSession[]> {
  const res = await fetch(`${BASE}/admin/sessions`, { headers: { Authorization: `Bearer ${token}` } })
  if (!res.ok) throw new Error('Could not load who is signed in')
  const rows = await res.json()
  return Array.isArray(rows) ? rows : []
}
