/**
 * When the session cap is reached, TutorSession shows "wrapping up" and ends
 * the session 4 seconds later. That pending end is cancelled when a parent
 * ends the session by hand inside those seconds, and when the page goes away,
 * so the end of the session never runs twice.
 */
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import en from '../i18n/locales/en.json'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'

vi.mock('../components/SocraticChat', () => ({ default: () => null }))
vi.mock('../components/MeetBede', () => ({ default: () => null }))
vi.mock('../components/DebugOverlay', () => ({ default: () => null }))
vi.mock('../hooks/useMeetBede', () => ({ useMeetBede: () => ({ seen: true, markSeen: () => {} }) }))

import TutorSession from './TutorSession'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const fetchMock = vi.fn(async (url: string) => {
  if (String(url).endsWith('/tutor/summary')) return json({ summary: 'A good morning.' })
  return json({}, 404)
})
const summaryCalls = () => fetchMock.mock.calls.filter(([u]) => String(u).endsWith('/tutor/summary')).length

function seedPastTheCap(role: 'child' | 'parent') {
  const started = new Date(Date.now() - 121 * 60_000)
  useSessionStore.setState({
    token: 'tok', role,
    sessionConfig: {
      student_name: 'Ada', grade: '7', grade_stage: '6-8',
      subjects: ['morning_time', 'mathematics'], session_cap_minutes: 120,
    } as unknown as SessionConfig,
    essayDraftId: null, oratorsStudioOpen: false,
    sessionStartedAt: started, subjectStartedAt: started,
    currentSubject: 'morning_time', currentSubjectIndex: 0, subjectsCompleted: [], subjectStart: 0,
    displayMessages: [], isStreaming: false,
  })
}

function renderSession() {
  return render(
    <MemoryRouter initialEntries={['/session']}>
      <Routes>
        <Route path="/session" element={<TutorSession />} />
        <Route path="/" element={<div />} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  vi.stubGlobal('fetch', fetchMock)
  fetchMock.mockClear()
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals() })

describe('the cap\'s wrapping-up pause', () => {
  it('ends the session once when a parent ends it by hand during the pause', async () => {
    seedPastTheCap('parent')
    const { container } = renderSession()
    expect(screen.getByText(en.tutorSession.wrappingUp)).toBeTruthy()
    const header = container.querySelector('header')!
    fireEvent.click(within(header).getByRole('button', { name: en.tutorSession.more }), { detail: 1 })
    const more = within(header).getByRole('group', { name: en.tutorSession.more })
    fireEvent.click(within(more).getByRole('button', { name: en.tutorSession.endSessionTooltip }), { detail: 1 })
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(summaryCalls()).toBe(1)
  })

  it('does nothing once the page has gone away', async () => {
    seedPastTheCap('child')
    const { unmount } = renderSession()
    expect(screen.getByText(en.tutorSession.wrappingUp)).toBeTruthy()
    unmount()
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    // The pending end would have signed the child out.
    expect(useSessionStore.getState().token).toBe('tok')
  })

  it('still ends the session on its own when nobody intervenes', async () => {
    seedPastTheCap('child')
    renderSession()
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(useSessionStore.getState().token).toBeNull()
  })
})
