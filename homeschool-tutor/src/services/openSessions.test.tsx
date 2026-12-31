import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import OpenSessions from '../components/OpenSessions'
import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'
import { RETRY_MS, SAVES_LEFT_MS, SAVES_STUCK_MS, fetchSignInPaused, trackRequest, trackSaves } from './openSessions'

const answer = vi.fn()
const sent = () => answer.mock.calls.filter(([url]) => url === '/api/auth/logout')
  .map(([, init]) => init.headers.Authorization)

beforeEach(() => {
  vi.useFakeTimers()
  answer.mockReset().mockResolvedValue(new Response('{}'))
  vi.stubGlobal('fetch', answer)
  useSessionStore.setState({ token: 'tok', role: 'child' })
})
afterEach(async () => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  useSessionStore.setState({ token: null, role: null })
  await i18n.changeLanguage('en')
})

describe('signing out', () => {
  it('clears this device at once and tells the server', async () => {
    useSessionStore.getState().logout()
    expect(useSessionStore.getState().token).toBeNull()
    await vi.runAllTimersAsync()
    expect(sent()).toEqual(['Bearer tok'])
  })

  it('still signs out here when the server cannot be reached', async () => {
    answer.mockRejectedValue(new TypeError('Failed to fetch'))
    useSessionStore.getState().logout()
    await vi.runAllTimersAsync()
    expect(useSessionStore.getState().token).toBeNull()
    expect(sent()).toHaveLength(1 + RETRY_MS.length)  // a few tries, then no more
  })

  it.each([429, 503])('tries again when the server answers %i', async (status) => {
    answer.mockResolvedValueOnce(new Response('{}', { status }))
    useSessionStore.getState().logout()
    await vi.runAllTimersAsync()
    expect(sent()).toEqual(['Bearer tok', 'Bearer tok'])
  })

  it('takes any other answer as final', async () => {
    answer.mockResolvedValue(new Response('{}', { status: 401 }))
    useSessionStore.getState().logout()
    await vi.runAllTimersAsync()
    expect(sent()).toHaveLength(1)
  })

  it('waits as long as it takes for saves queued behind one another', async () => {
    let saved = () => {}
    trackSaves(new Promise<void>((resolve) => { saved = resolve }))
    useSessionStore.getState().logout()
    await vi.advanceTimersByTimeAsync(SAVES_LEFT_MS * 3)
    expect(sent()).toEqual([])
    saved()
    await vi.advanceTimersByTimeAsync(10)
    expect(sent()).toHaveLength(1)
  })

  it('does not wait forever for an essay save that is never answered', async () => {
    let end = () => {}
    trackSaves(new Promise<void>((resolve) => { end = resolve }))
    useSessionStore.getState().logout()
    await vi.advanceTimersByTimeAsync(SAVES_STUCK_MS - 1000)
    expect(sent()).toEqual([])
    await vi.advanceTimersByTimeAsync(1200)
    expect(sent()).toHaveLength(1)
    end()
  })

  it('lets a last save reach the server first', async () => {
    let saved = () => {}
    trackRequest(new Promise<void>((resolve) => { saved = resolve }))
    useSessionStore.getState().logout()
    await vi.advanceTimersByTimeAsync(3000)
    expect(sent()).toEqual([])
    saved()
    await vi.advanceTimersByTimeAsync(10)
    expect(sent()).toHaveLength(1)
  })

  it('does not wait forever for a request that never ends', async () => {
    let end = () => {}
    trackRequest(new Promise<void>((resolve) => { end = resolve }))
    useSessionStore.getState().logout()
    await vi.advanceTimersByTimeAsync(SAVES_LEFT_MS + 200)
    expect(sent()).toHaveLength(1)
    end()
  })

  it('ends a sign-in that another one replaces, and not the same one twice', async () => {
    useSessionStore.getState().setAuth('tok', 'child')
    useSessionStore.getState().setAuth('new', 'parent')
    await vi.runAllTimersAsync()
    expect(sent()).toEqual(['Bearer tok'])
  })
})

it('a server that cannot answer is not called an update', async () => {
  answer.mockRejectedValue(new TypeError('Failed to fetch'))
  expect(await fetchSignInPaused()).toBe(false)
  answer.mockResolvedValue(new Response('{}', { status: 502 }))
  expect(await fetchSignInPaused()).toBe(false)
})

describe('who is signed in', () => {
  const row = (over: object) => ({
    role: 'child', name: 'Sample Learner', device: 'ipad', this_device: false,
    since: '2026-12-29T15:00:00Z', until: '2026-12-29T19:00:00Z', ...over,
  })

  it.each([
    ['en', 'Sample Learner, iPad, since ', 'Parent, Mac, since ', '(this sign-in)'],
    ['es', 'Sample Learner, iPad, desde ', 'Adulto, Mac, desde ', '(esta sesión)'],
  ])('reads as name, device and times, with nothing to press (%s)', async (lang, child, parent, mine) => {
    vi.useRealTimers()
    await i18n.changeLanguage(lang)
    answer.mockResolvedValue(new Response(JSON.stringify(
      [row({}), row({ role: 'parent', name: null, device: 'mac', this_device: true })])))
    render(<OpenSessions token="tok" />)
    const lines = (await screen.findAllByRole('listitem')).map((li) => li.textContent)
    expect(lines[0]).toContain(child)
    expect(lines[1]).toContain(parent)
    expect(lines[1]).toContain(mine)
    expect(screen.getByText(i18n.t('openSessions.help'))).toBeTruthy()
    expect(screen.queryByRole('button')).toBeNull()
  })
})
