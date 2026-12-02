/**
 * A paused lesson is time on the clock like any other: the mandatory hourly
 * break and the session cap still arrive on time. Drives the real
 * TutorSession with the real SocraticChat, pauses with the chat's own Pause
 * button, and lets the clock run.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import en from '../i18n/locales/en.json'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import { resetVoiceGateForTests } from '../hooks/useTextToSpeech'

vi.mock('../components/MeetBede', () => ({ default: () => null }))
vi.mock('../components/DebugOverlay', () => ({ default: () => null }))
vi.mock('../hooks/useMeetBede', () => ({ useMeetBede: () => ({ seen: true, markSeen: () => {} }) }))

import TutorSession from './TutorSession'
import AppShell from '../guards/AppShell'
import { IDLE_TIMEOUT_MS } from '../utils/idleTimeout'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const fetchMock = vi.fn(async (url: string) => {
  const u = String(url)
  if (u.includes('/tutor/chat')) {
    return new Response('data: {"type":"text","content":"Hello."}\n\ndata: {"type":"done"}\n\n',
      { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
  }
  if (u.endsWith('/tutor/summary')) return json({ summary: 'A good morning.' })
  if (u.includes('/tutor/voice')) return json({ configured: false, where: null, available: false })
  if (u.includes('/auth/validate')) return json({ valid: true })
  return json({}, 404)
})

function seed(minutesAgo: number, cap: number) {
  const started = new Date(Date.now() - minutesAgo * 60_000)
  useSessionStore.setState({
    token: 'tok', role: 'child',
    sessionConfig: {
      student_name: 'Ada', grade: '7', grade_stage: '6-8',
      subjects: ['science', 'mathematics'], session_cap_minutes: cap,
    } as unknown as SessionConfig,
    essayDraftId: null, oratorsStudioOpen: false,
    sessionStartedAt: started, subjectStartedAt: started,
    currentSubject: 'science', currentSubjectIndex: 0, subjectsCompleted: [], subjectStart: 0,
    displayMessages: [], isStreaming: false,
  })
}

function renderSession() {
  render(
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
  resetVoiceGateForTests()
  sessionStorage.clear()
  Element.prototype.scrollIntoView = vi.fn()
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); sessionStorage.clear() })

describe('a pause never holds back the clock', () => {
  it('the mandatory hourly break still arrives while paused', async () => {
    seed(59, 120)
    renderSession()
    fireEvent.click(await screen.findByRole('button', { name: en.chat.pauseLesson }))
    expect(screen.queryByText(en.tutorSession.breakTimeTitle)).toBeNull()
    await act(async () => { await vi.advanceTimersByTimeAsync(90_000) })
    expect(screen.getByText(en.tutorSession.breakTimeTitle)).toBeTruthy()
  })

  it('the session cap still ends the session while paused', async () => {
    seed(118.5, 120)
    renderSession()
    fireEvent.click(await screen.findByRole('button', { name: en.chat.pauseLesson }))
    expect(screen.queryByText(en.tutorSession.wrappingUp)).toBeNull()
    await act(async () => { await vi.advanceTimersByTimeAsync(120_000) })
    expect(screen.getByText(en.tutorSession.wrappingUp)).toBeTruthy()
  })

  it('the session cap still ends a paused child session that has gone to sleep', async () => {
    // 85 minutes in, cap 120: sleep comes at about 115, the cap at 120.
    seed(85, 120)
    render(
      <MemoryRouter initialEntries={['/session']}>
        <AppShell>
          <Routes>
            <Route path="/session" element={<TutorSession />} />
            <Route path="/" element={<div>sign-in page</div>} />
          </Routes>
        </AppShell>
      </MemoryRouter>,
    )
    fireEvent.click(await screen.findByRole('button', { name: en.chat.pauseLesson }))
    await act(async () => { await vi.advanceTimersByTimeAsync(IDLE_TIMEOUT_MS + 30_000) })
    expect(screen.getByText(en.common.sleepMessage)).toBeTruthy()
    expect(useSessionStore.getState().token).toBe('tok')
    await act(async () => { await vi.advanceTimersByTimeAsync(8 * 60_000) })
    // The cap's own 4-second "wrapping up" pause is set by an effect that
    // runs once React renders, so give it its few seconds.
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000) })
    expect(useSessionStore.getState().token).toBe(null)
    expect(screen.queryByText(en.common.sleepMessage)).toBeNull()
  })
})
