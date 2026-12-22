/**
 * TutorSession selects the store field by field. The chat's displayMessages
 * change on every streamed chunk, and the page only reads them inside the
 * summary handlers, at call time, so a chunk must not re-render the page.
 */
import { act, cleanup, fireEvent, render, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import en from '../i18n/locales/en.json'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'

const { chatRenders } = vi.hoisted(() => ({ chatRenders: { count: 0 } }))
// The chat is replaced by a counter: it re-renders exactly when the page does.
vi.mock('../components/SocraticChat', () => ({ default: () => { chatRenders.count += 1; return null } }))
vi.mock('../components/MeetBede', () => ({ default: () => null }))
vi.mock('../components/DebugOverlay', () => ({ default: () => null }))
vi.mock('../hooks/useMeetBede', () => ({ useMeetBede: () => ({ seen: true, markSeen: () => {} }) }))

import TutorSession from './TutorSession'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
  const u = String(url)
  if (u.endsWith('/tutor/summary')) return json({ summary: 'A good morning.' })
  return json({}, 404)
})

function seed(role: 'child' | 'parent') {
  useSessionStore.setState({
    token: 'tok', role,
    sessionConfig: {
      student_name: 'Ada', grade: '7', grade_stage: '6-8',
      subjects: ['morning_time', 'mathematics'], session_cap_minutes: 120,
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
      <Routes>
        <Route path="/session" element={<TutorSession />} />
        <Route path="/" element={<div />} />
      </Routes>
    </MemoryRouter>,
  )
  return container.querySelector('header')!
}

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock)
  fetchMock.mockClear()
  chatRenders.count = 0
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('TutorSession and the streamed chat', () => {
  it('does not re-render when a chunk is appended to the chat', async () => {
    seed('child')
    renderSession()
    act(() => { useSessionStore.getState().addUserMessage('Sample answer') })
    await act(async () => {})
    const before = chatRenders.count
    act(() => { useSessionStore.getState().appendAssistantChunk('Sample ') })
    act(() => { useSessionStore.getState().appendAssistantChunk('reply') })
    expect(chatRenders.count).toBe(before)
  })

  it('still sends the live conversation when a parent ends the session', async () => {
    seed('parent')
    const header = renderSession()
    useSessionStore.setState({ currentSubject: 'mathematics' })
    // Added after the page rendered, so only a call-time read can see it.
    act(() => {
      useSessionStore.getState().addUserMessage('Sample late answer')
      useSessionStore.getState().appendAssistantChunk('Sample late reply')
      useSessionStore.getState().finalizeAssistantMessage()
    })
    fireEvent.click(within(header).getByRole('button', { name: en.tutorSession.more }), { detail: 1 })
    const more = within(header).getByRole('group', { name: en.tutorSession.more })
    fireEvent.click(within(more).getByRole('button', { name: en.tutorSession.endSessionTooltip }), { detail: 1 })
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).endsWith('/tutor/summary'))).toBe(true))
    const call = fetchMock.mock.calls.find(([u]) => String(u).endsWith('/tutor/summary'))!
    const body = String(call[1]?.body)
    expect(body).toContain('Sample late answer')
    expect(body).toContain('Sample late reply')
  })

  it('sends nothing said in a faith subject for the summary', async () => {
    seed('parent')
    const header = renderSession()
    act(() => {
      useSessionStore.getState().addUserMessage('Sample prayer')
      useSessionStore.getState().appendAssistantChunk('Sample answer to it')
      useSessionStore.getState().finalizeAssistantMessage()
    })
    fireEvent.click(within(header).getByRole('button', { name: en.tutorSession.more }), { detail: 1 })
    const more = within(header).getByRole('group', { name: en.tutorSession.more })
    fireEvent.click(within(more).getByRole('button', { name: en.tutorSession.endSessionTooltip }), { detail: 1 })
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).endsWith('/tutor/summary'))).toBe(true))
    const call = fetchMock.mock.calls.find(([u]) => String(u).endsWith('/tutor/summary'))!
    expect(JSON.parse(String(call[1]?.body)).conversation_history).toEqual([])
  })
})
