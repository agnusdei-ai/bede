/**
 * The voice speed row, through the real TutorSession: it sits in the More
 * menu, never in the lesson bar, and it is there only while Bede's voice can
 * speak (GET /tutor/voice) and is not muted.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import en from '../i18n/locales/en.json'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import { resetVoiceGateForTests } from '../hooks/useTextToSpeech'
import { resetVoiceSpeedForTests } from '../hooks/useVoiceSpeed'

vi.mock('../components/SocraticChat', () => ({ default: () => null }))
vi.mock('../components/MeetBede', () => ({ default: () => null }))
vi.mock('../hooks/useMeetBede', () => ({ useMeetBede: () => ({ seen: true, markSeen: () => {} }) }))

import TutorSession from './TutorSession'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

let voice = { configured: true, where: 'local', available: true }
const fetchMock = vi.fn(async (url: string) => {
  const u = String(url)
  if (u.endsWith('/tutor/voice')) return json(voice)
  if (u.endsWith('/feedback/enabled')) return json({ enabled: false })
  return json({}, 404)
})

function seed(extra: Partial<SessionConfig> = {}) {
  useSessionStore.setState({
    token: 'tok', role: 'child',
    sessionConfig: {
      student_name: 'Ada', grade: '3', grade_stage: '3-5',
      subjects: ['morning_time', 'mathematics'], session_cap_minutes: 120, ...extra,
    } as unknown as SessionConfig,
    essayDraftId: null, oratorsStudioOpen: false,
    sessionStartedAt: new Date(), subjectStartedAt: new Date(),
    currentSubject: 'morning_time', currentSubjectIndex: 0, subjectsCompleted: [], subjectStart: 0,
    displayMessages: [], isStreaming: false,
  })
}

function renderSession() {
  const { container } = render(
    <MemoryRouter initialEntries={['/session']}>
      <Routes><Route path="/session" element={<TutorSession />} /></Routes>
    </MemoryRouter>,
  )
  return container.querySelector('header')!
}

const openMore = (header: HTMLElement) => {
  fireEvent.click(within(header).getByRole('button', { name: en.tutorSession.more }), { detail: 1 })
  return within(header).getByRole('group', { name: en.tutorSession.more })
}

beforeEach(() => {
  voice = { configured: true, where: 'local', available: true }
  resetVoiceGateForTests()
  resetVoiceSpeedForTests()
  localStorage.clear()
  vi.stubGlobal('fetch', fetchMock)
  fetchMock.mockClear()
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('voice speed in the lesson', () => {
  it('is a row in More, not in the lesson bar, when Bede can speak', async () => {
    seed()
    const header = renderSession()
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).endsWith('/tutor/voice'))).toBe(true))
    expect(within(header).queryByRole('group', { name: en.voiceSpeed.label })).toBeNull()
    const panel = openMore(header)
    const speed = await within(panel).findByRole('group', { name: en.voiceSpeed.label })
    fireEvent.click(within(speed).getByRole('button', { name: en.voiceSpeed.slow }))
    expect(localStorage.getItem('bede-voice-speed')).toBe('slow')
  })

  it('is not offered when Bede\'s voice is not available', async () => {
    voice = { configured: false, where: null as unknown as string, available: false }
    seed()
    const header = renderSession()
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).endsWith('/tutor/voice'))).toBe(true))
    const panel = openMore(header)
    // Give the answer time to land; the row must still be absent.
    await new Promise((r) => setTimeout(r, 20))
    expect(within(panel).queryByRole('group', { name: en.voiceSpeed.label })).toBeNull()
    expect(screen.queryByTestId('voice-speed-control')).toBeNull()
  })

  it('is not offered while Bede is muted', async () => {
    seed({ voice_narration_enabled: false })
    const header = renderSession()
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).endsWith('/tutor/voice'))).toBe(true))
    const panel = openMore(header)
    await new Promise((r) => setTimeout(r, 20))
    expect(within(panel).queryByRole('group', { name: en.voiceSpeed.label })).toBeNull()
  })
})
