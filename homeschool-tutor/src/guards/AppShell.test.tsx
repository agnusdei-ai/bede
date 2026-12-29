/**
 * The wiring between the idle clock and the explanation.
 *
 * utils/idleTimeout.ts and utils/logoutNotice.ts are both unit-tested on
 * their own, and both pass whether or not AppShell actually calls them —
 * which is the gap this file closes. Mutation-checked: deleting the
 * `setLogoutNotice(notice)` line in AppShell fails these tests, and it
 * failed nothing before they existed.
 */
import { act, cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useSessionStore } from '../store/sessionStore'
import { IDLE_TIMEOUT_MS, IDLE_WARNING_MS } from '../utils/idleTimeout'
import { takeLogoutNotice } from '../utils/logoutNotice'
import { TAB_ANSWER_MS, answerOtherTabs, usedInAnotherTab } from '../services/openSessions'
import AppShell from './AppShell'
import { useLessonSaving } from '../hooks/useLessonSaving'
import type { SessionConfig } from '../types'

function renderShell() {
  return render(
    <MemoryRouter>
      <AppShell><div>lesson</div></AppShell>
    </MemoryRouter>,
  )
}

/**
 * Advance both the faked wall clock and the interval timers, then let any
 * promises those callbacks created settle.
 *
 * Deliberately not @testing-library's `waitFor`: it polls on REAL timers, so
 * under `vi.useFakeTimers()` it never gets a second look and just times out
 * after five seconds. Everything asserted here settles inside this act()
 * instead, so the assertions can be plain and immediate.
 */
async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
  })
}

/** Let mount-time promises (the initial token validation) resolve. */
async function flush() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0)
  })
}

beforeEach(() => {
  sessionStorage.clear()
  vi.useFakeTimers()
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200 }) as unknown as Response))
  useSessionStore.setState({ token: 'live-token', role: 'child', isStreaming: false, voiceActive: false })
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  useSessionStore.setState({ token: null, role: null, isStreaming: false, voiceActive: false })
})

describe('when the server answers the sign-in check', () => {
  const answers = (status: number) => vi.stubGlobal('fetch', vi.fn(async () => (
    { ok: false, status } as unknown as Response)))

  it.each([500, 502, 503])('%i is not a sign-out: it could not check', async (status) => {
    answers(status)
    renderShell()
    await flush()
    expect(useSessionStore.getState().token).toBe('live-token')
  })

  it.each([401, 403])('%i signs out', async (status) => {
    answers(status)
    renderShell()
    await flush()
    expect(useSessionStore.getState().token).toBeNull()
  })
})

describe('being signed out for sitting still', () => {
  it('records a reason the login screen can show', async () => {
    // The whole point. Before this, the session vanished and the login page
    // appeared with no explanation at all.
    renderShell()
    await advance(IDLE_TIMEOUT_MS + 1000)

    expect(useSessionStore.getState().token).toBe(null)
    expect(takeLogoutNotice()).toBe('inactivity')
  })

  it('warns before it acts, and the warning is not the logout', async () => {
    renderShell()
    await advance(IDLE_TIMEOUT_MS - IDLE_WARNING_MS + 1000)

    expect(screen.queryByRole('status')).not.toBeNull()
    // Still signed in — a warning that logs you out is not a warning.
    expect(useSessionStore.getState().token).toBe('live-token')
    expect(takeLogoutNotice()).toBe(null)
  })

  it('does nothing at all while the session is well inside the window', async () => {
    renderShell()
    await advance(IDLE_TIMEOUT_MS / 2)

    expect(screen.queryByRole('status')).toBeNull()
    expect(useSessionStore.getState().token).toBe('live-token')
    expect(takeLogoutNotice()).toBe(null)
  })
})

describe('listening to Bede is not being idle', () => {
  it('does not sign a child out mid-passage', async () => {
    // A child sitting still while Bede reads produces no input events. That
    // used to be indistinguishable from an abandoned tab.
    renderShell()
    useSessionStore.setState({ voiceActive: true })
    await advance(IDLE_TIMEOUT_MS + 1000)

    expect(useSessionStore.getState().token).toBe('live-token')
    expect(takeLogoutNotice()).toBe(null)
  })

  it('does not sign a parent out while a reply is still streaming', async () => {
    renderShell()
    useSessionStore.setState({ isStreaming: true })
    await advance(IDLE_TIMEOUT_MS + 1000)

    expect(useSessionStore.getState().token).toBe('live-token')
    expect(takeLogoutNotice()).toBe(null)
  })

  it('starts the full window over once Bede stops, rather than resuming a countdown', async () => {
    renderShell()
    useSessionStore.setState({ voiceActive: true })
    await advance(IDLE_TIMEOUT_MS + 1000)
    useSessionStore.setState({ voiceActive: false })

    // Half a window after a long reading: nowhere near expiry, because the
    // clock restarted rather than resuming from under the reading.
    await advance(IDLE_TIMEOUT_MS / 2)
    expect(useSessionStore.getState().token).toBe('live-token')

    // And it does still expire eventually — this is a reset, not an exemption.
    await advance(IDLE_TIMEOUT_MS)
    expect(useSessionStore.getState().token).toBe(null)
    expect(takeLogoutNotice()).toBe('inactivity')
  })
})

describe('a token the server no longer accepts', () => {
  it('is explained differently from walking away', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 401 }) as unknown as Response))
    renderShell()
    await flush()

    expect(useSessionStore.getState().token).toBe(null)
    expect(takeLogoutNotice()).toBe('session-expired')
  })
})


describe('the idle sign-out saves the open lesson first', () => {
  // Owner direction 2026-11-29: when the parent opted in, a lesson abandoned
  // until the idle sign-out still keeps its last subject.
  function Lesson() { useLessonSaving(); return <div>lesson</div> }
  function seed(save: boolean) {
    useSessionStore.setState({
      sessionConfig: { student_name: 'Ada', grade: '4', grade_stage: '3-5', subjects: ['history'],
        session_cap_minutes: 120, save_lesson_conversations: save } as unknown as SessionConfig,
      currentSubject: 'history',
      displayMessages: [
        { id: '1', role: 'assistant', content: 'What did you notice about Rome?', timestamp: new Date() },
        { id: '2', role: 'user', content: 'It had seven hills', timestamp: new Date() },
      ],
    })
  }
  const saves = () => (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls
    .filter(([u, i]) => String(u).includes('/transcripts/') && (i as RequestInit | undefined)?.method === 'POST')
    .map(([, i]) => i as RequestInit)

  it('saves before signing out, with the session still signed in', async () => {
    seed(true)
    render(<MemoryRouter><AppShell><Lesson /></AppShell></MemoryRouter>)
    await flush() // the lesson mounts once the sign-in is validated
    await advance(IDLE_TIMEOUT_MS + 1000)
    expect(useSessionStore.getState().token).toBe(null)
    expect(saves()).toHaveLength(1)
    const body = JSON.parse(String(saves()[0].body))
    expect(body.subjects).toEqual(['history'])
    expect(body.messages.map((m: { content: string }) => m.content))
      .toEqual(['What did you notice about Rome?', 'It had seven hills'])
    expect(JSON.stringify(saves()[0].headers)).toContain('live-token')
  })

  it('saves nothing when the parent has not turned saving on', async () => {
    seed(false)
    render(<MemoryRouter><AppShell><Lesson /></AppShell></MemoryRouter>)
    await flush() // the lesson mounts once the sign-in is validated
    await advance(IDLE_TIMEOUT_MS + 1000)
    expect(useSessionStore.getState().token).toBe(null)
    expect(saves()).toHaveLength(0)
  })
})

describe('two tabs sharing one sign-in', () => {
  // Another tab is another copy of the store, so it is played by the function
  // each AppShell answers with (services/openSessions.ts).
  const shared = `h.${btoa(JSON.stringify({ sid: 'one-sign-in' }))}.s`
  const other = `h.${btoa(JSON.stringify({ sid: 'someone-else' }))}.s`
  const channels = new Set<FakeChannel>()
  class FakeChannel {
    onmessage: ((e: { data: unknown }) => void) | null = null
    constructor() { channels.add(this) }
    postMessage(data: unknown) {
      for (const c of channels) if (c !== this) queueMicrotask(() => c.onmessage?.({ data }))
    }
    close() { channels.delete(this) }
  }
  const signOuts = () => vi.mocked(fetch).mock.calls.filter(([u]) => String(u).endsWith('/auth/logout')).length

  beforeEach(() => {
    channels.clear()
    vi.stubGlobal('BroadcastChannel', FakeChannel)
    useSessionStore.setState({ token: shared, role: 'child', lessonPaused: false })
  })

  it.each([
    ['is in use', shared, true, 0],
    ['is forgotten too', shared, false, 1],
    ['belongs to another sign-in', other, true, 1],
  ])('an idle tab signs out here, and on the server unless the other tab %s', async (_what, token, inUse, ended) => {
    const stop = answerOtherTabs(token, () => inUse)
    renderShell()
    await advance(IDLE_TIMEOUT_MS + 20_000)
    expect(useSessionStore.getState().token).toBe(null)
    expect(signOuts()).toBe(ended)
    stop()
  })

  it('a person pressing sign out ends it for every tab', async () => {
    const stop = answerOtherTabs(shared, () => true)
    renderShell()
    useSessionStore.getState().logout()
    await advance(1000)
    expect(signOuts()).toBe(1)
    stop()
  })

  it.each([
    ['in use', () => {}, 0, 'yes'],
    ['with Bede speaking, however long ago it was touched', () => useSessionStore.setState({ voiceActive: true }), IDLE_TIMEOUT_MS * 2, 'yes'],
    ['with a paused lesson asleep', () => useSessionStore.setState({ lessonPaused: true }), IDLE_TIMEOUT_MS * 2, 'yes'],
    ['nobody has touched', () => {}, IDLE_TIMEOUT_MS + 1, 'no'],
  ])('a tab %s answers for itself', async (_what, set, wait, says) => {
    act(set)
    renderShell()
    // One check short, so the untouched tab has not signed itself out yet.
    if (says === 'no') vi.setSystemTime(Date.now() + wait)
    else await advance(wait)
    const asked = usedInAnotherTab(shared)
    await advance(TAB_ANSWER_MS)
    expect(await asked).toBe(says === 'yes')
  })
})

it('an answer about an earlier sign-in does not end the next one', async () => {
  let answer = (_r: Response) => {}
  vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>((r) => { answer = r })))
  renderShell()
  await flush()
  const late = answer
  act(() => useSessionStore.setState({ token: 'next-person' }))
  await act(async () => { late({ ok: false, status: 401 } as unknown as Response) })
  expect(useSessionStore.getState().token).toBe('next-person')
})
