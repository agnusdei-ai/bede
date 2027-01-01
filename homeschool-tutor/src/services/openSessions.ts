// Signing out on the server, whether sign-in is paused for an update, and who
// is signed in (homeschool-api/routers/open_sessions.py).

const BASE = '/api'

/** Longest a sign-out waits for the answers to requests already sent. */
export const SAVES_LEFT_MS = 10_000
/** Longest it waits for an essay's last saves: past this the connection is dead, not slow. */
export const SAVES_STUCK_MS = 5 * 60_000
/** Waits before asking a busy or restarting server again. */
export const RETRY_MS = [1_000, 5_000, 15_000]
/** How long another tab has to say it is in use. */
export const TAB_ANSWER_MS = 300
/** A lesson or essay closing with the sign-out sends its last save as it goes. */
const CLOSING_MS = 100

const sending = new Set<Promise<unknown>>()

/** Remember a request until the server answers it (GlobalAuthInterceptor). */
export function trackRequest(request: Promise<unknown>): void {
  const done = () => { sending.delete(request) }
  sending.add(request)
  request.then(done, done)
}

const saving = new Set<Promise<unknown>>()

/**
 * Remember saves that go one after another until the last is done. The next
 * one is not sent yet, so trackRequest cannot see it, and a sign-out sent
 * between the two would have the server refuse the last words.
 */
export function trackSaves(saves: Promise<unknown>): void {
  const done = () => { saving.delete(saves) }
  saving.add(saves)
  saves.then(done, done)
}

const pause = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

/**
 * Ends this sign-in on the server. This device is signed out already and does
 * not wait. The last saves go first: the server refuses them once the sign-in
 * has ended. If the server cannot be reached, it counts this sign-in as open
 * until its token expires (core/open_sessions.py), and nobody is told off.
 *
 * `idle` is a tab signing itself out because nobody touched it. A copied tab
 * shares the sign-in, so another tab still using it keeps it.
 */
export async function signOutOnServer(token: string, idle = false): Promise<void> {
  await pause(CLOSING_MS)
  const stuck = Date.now() + SAVES_STUCK_MS
  while (saving.size > 0 && Date.now() < stuck) {
    await Promise.race([Promise.allSettled([...saving]), pause(stuck - Date.now())])
  }
  const giveUp = Date.now() + SAVES_LEFT_MS
  while (sending.size > 0 && Date.now() < giveUp) {
    await Promise.race([Promise.allSettled([...sending]), pause(giveUp - Date.now())])
  }
  if (idle && await usedInAnotherTab(token)) return
  for (const wait of [...RETRY_MS, null]) {
    try {
      const res = await fetch(`${BASE}/auth/logout`, {
        method: 'POST', headers: { Authorization: `Bearer ${token}` }, keepalive: true,
      })
      if (res.status !== 429 && res.status < 500) return
    } catch {
      // Not reached: the same as an answer of "not now".
    }
    if (wait === null) return
    await pause(wait)
  }
}

const TABS = 'bede-tabs'

/** Which sign-in a token is, without passing the token itself between tabs. */
function signInId(token: string): string | null {
  try {
    const sid = JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/'))).sid
    return typeof sid === 'string' ? sid : null
  } catch {
    return null
  }
}

/** Tell other tabs with this sign-in, when they ask, whether this one is in use. */
export function answerOtherTabs(token: string, inUse: () => boolean): () => void {
  const id = signInId(token)
  if (!id || typeof BroadcastChannel === 'undefined') return () => {}
  const channel = new BroadcastChannel(TABS)
  channel.onmessage = (e) => { if (e.data?.ask === id && inUse()) channel.postMessage({ inUse: id }) }
  return () => channel.close()
}

export async function usedInAnotherTab(token: string): Promise<boolean> {
  const id = signInId(token)
  if (!id || typeof BroadcastChannel === 'undefined') return false
  const channel = new BroadcastChannel(TABS)
  const yes = new Promise<boolean>((resolve) => {
    channel.onmessage = (e) => { if (e.data?.inUse === id) resolve(true) }
  })
  channel.postMessage({ ask: id })
  const used = await Promise.race([yes, pause(TAB_ANSWER_MS).then(() => false)])
  channel.close()
  return used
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
