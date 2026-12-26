/**
 * A paused child lesson goes to sleep at the idle limit instead of signing
 * out (owner direction, PR #990). Everyone else is signed out exactly as
 * before. Drives the real AppShell with faked timers.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import en from '../i18n/locales/en.json'
import { useSessionStore } from '../store/sessionStore'
import { IDLE_TIMEOUT_MS, IDLE_WARNING_MS } from '../utils/idleTimeout'
import { takeLogoutNotice } from '../utils/logoutNotice'
import AppShell from './AppShell'

let tokenValid = true
const fetchMock = vi.fn(async (_url: string) => ({ ok: tokenValid, status: tokenValid ? 200 : 401 }) as unknown as Response)
const validations = () => fetchMock.mock.calls.filter(([u]) => String(u).includes('/auth/validate')).length

function renderShell() {
  return render(<MemoryRouter><AppShell><div>lesson</div></AppShell></MemoryRouter>)
}
async function advance(ms: number) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms) })
}
const sleepButton = () => screen.queryByRole('button', { name: new RegExp(en.common.sleepWake) })

beforeEach(() => {
  sessionStorage.clear()
  tokenValid = true
  fetchMock.mockClear()
  vi.useFakeTimers()
  vi.stubGlobal('fetch', fetchMock)
  useSessionStore.setState({ token: 'live-token', role: 'child', isStreaming: false, voiceActive: false, lessonPaused: true })
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  useSessionStore.setState({ token: null, role: null, isStreaming: false, voiceActive: false, lessonPaused: false })
})

describe('a paused child lesson sleeps instead of signing out', () => {
  it('sleeps at the idle limit, stays signed in, warns no one, and sends nothing while asleep', async () => {
    renderShell()
    await advance(IDLE_TIMEOUT_MS - IDLE_WARNING_MS + 1000)
    expect(screen.queryByText(en.common.idleWarning)).toBeNull()  // nothing is lost, so no warning
    await advance(IDLE_WARNING_MS + 15_000)
    expect(sleepButton()).not.toBeNull()
    expect(screen.getByText(en.common.sleepMessage)).toBeTruthy()
    expect(useSessionStore.getState().token).toBe('live-token')
    expect(takeLogoutNotice()).toBe(null)

    const before = fetchMock.mock.calls.length
    await advance(60 * 60_000)  // an hour asleep: twelve token checks would have run
    expect(fetchMock.mock.calls.length).toBe(before)
    expect(useSessionStore.getState().token).toBe('live-token')
  })

  it('a tap wakes it back to the same paused lesson, after checking the sign-in', async () => {
    renderShell()
    await advance(IDLE_TIMEOUT_MS + 15_000)
    const before = validations()
    fireEvent.click(sleepButton()!)
    await advance(0)
    expect(validations()).toBe(before + 1)
    expect(sleepButton()).toBeNull()
    expect(screen.getByText('lesson')).toBeTruthy()
    expect(useSessionStore.getState().lessonPaused).toBe(true)
    expect(useSessionStore.getState().token).toBe('live-token')
    // Awake again, the full window starts over: no sleep a moment later.
    await advance(60_000)
    expect(sleepButton()).toBeNull()
  })

  it('a key press wakes it too', async () => {
    renderShell()
    await advance(IDLE_TIMEOUT_MS + 15_000)
    fireEvent.keyDown(window, { key: 'Enter' })
    await advance(0)
    expect(sleepButton()).toBeNull()
  })

  it('waking with a sign-in that ended while asleep goes to sign-in with the usual notice', async () => {
    renderShell()
    await advance(IDLE_TIMEOUT_MS + 15_000)
    tokenValid = false
    fireEvent.click(sleepButton()!)
    await advance(0)
    expect(useSessionStore.getState().token).toBe(null)
    expect(takeLogoutNotice()).toBe('session-expired')
    expect(sleepButton()).toBeNull()
  })
})

describe('everyone else is signed out exactly as before', () => {
  it('a child whose lesson is NOT paused is signed out at the idle limit', async () => {
    useSessionStore.setState({ lessonPaused: false })
    renderShell()
    await advance(IDLE_TIMEOUT_MS - IDLE_WARNING_MS + 1000)
    expect(screen.getByText(en.common.idleWarning)).toBeTruthy()
    await advance(IDLE_WARNING_MS + 15_000)
    expect(useSessionStore.getState().token).toBe(null)
    expect(takeLogoutNotice()).toBe('inactivity')
    expect(sleepButton()).toBeNull()
  })

  it('a parent is signed out at the idle limit even with a paused lesson', async () => {
    useSessionStore.setState({ role: 'parent' })
    renderShell()
    await advance(IDLE_TIMEOUT_MS + 15_000)
    expect(useSessionStore.getState().token).toBe(null)
    expect(takeLogoutNotice()).toBe('inactivity')
    expect(sleepButton()).toBeNull()
  })
})
