/**
 * Emailing the session notes is offered only where the installation chose
 * it (docs/DECISIONS.md entry 53). The summary screen asks the server and
 * shows the email form only on a clear yes; any other answer hides it.
 */
import { act, cleanup, render, screen } from '@testing-library/react'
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

let enabledAnswer: Response | Error = json({ enabled: false })
const fetchMock = vi.fn(async (url: string) => {
  if (String(url).endsWith('/tutor/summary')) return json({ summary: 'A good morning.' })
  if (String(url).endsWith('/tutor/email-summary/enabled')) {
    if (enabledAnswer instanceof Error) throw enabledAnswer
    return enabledAnswer.clone()
  }
  return json({}, 404)
})

function seedPastTheCap() {
  const started = new Date(Date.now() - 121 * 60_000)
  useSessionStore.setState({
    token: 'tok', role: 'parent',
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

async function reachTheSummary() {
  seedPastTheCap()
  render(
    <MemoryRouter initialEntries={['/session']}>
      <Routes>
        <Route path="/session" element={<TutorSession />} />
        <Route path="/" element={<div />} />
      </Routes>
    </MemoryRouter>,
  )
  await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
  expect(screen.getByText('A good morning.')).toBeTruthy()
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  vi.stubGlobal('fetch', fetchMock)
  fetchMock.mockClear()
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals() })

describe('the session-notes email form', () => {
  it('is not offered when the installation has it off', async () => {
    enabledAnswer = json({ enabled: false })
    await reachTheSummary()
    expect(screen.queryByLabelText(en.tutorSession.emailLabel)).toBeNull()
  })

  it('is offered when the installation turned it on', async () => {
    enabledAnswer = json({ enabled: true })
    await reachTheSummary()
    expect(screen.getByLabelText(en.tutorSession.emailLabel)).toBeTruthy()
  })

  it('is not offered when the server cannot say (an older server, or no answer)', async () => {
    enabledAnswer = json({}, 404)
    await reachTheSummary()
    expect(screen.queryByLabelText(en.tutorSession.emailLabel)).toBeNull()
    cleanup()
    enabledAnswer = new TypeError('Load failed')
    await reachTheSummary()
    expect(screen.queryByLabelText(en.tutorSession.emailLabel)).toBeNull()
  })
})
