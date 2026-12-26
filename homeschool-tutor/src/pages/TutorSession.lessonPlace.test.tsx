/**
 * Leaving a subject saves where it stopped (POST /lesson-bookmarks), and a
 * parent ending the session reports the subject they ended on. Through the
 * real TutorSession; see the server half in
 * homeschool-api/tests/test_lesson_journey_grade3_math.py.
 */
import { act, cleanup, fireEvent, render, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import en from '../i18n/locales/en.json'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'

vi.mock('../components/SocraticChat', () => ({ default: () => null }))
vi.mock('../components/MeetBede', () => ({ default: () => null }))

import TutorSession from './TutorSession'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const fetchMock = vi.fn(async (url: string, _init?: RequestInit) =>
  String(url).endsWith('/tutor/summary') ? json({ summary: 'A good morning.' }) : json({}, 404))

const msg = (id: string, role: 'user' | 'assistant' | 'system', content: string) =>
  ({ id, role, content, timestamp: new Date('2026-12-01T10:00:00Z') })

function seed(role: 'child' | 'parent', subjects: string[]) {
  useSessionStore.setState({
    token: 'tok', role,
    // Saving lesson conversations is off: the place is kept regardless.
    sessionConfig: {
      student_name: 'Ada', grade: '3', grade_stage: '3-5', subjects, session_cap_minutes: 120,
    } as unknown as SessionConfig,
    essayDraftId: null, sessionStartedAt: new Date(), subjectStartedAt: new Date(),
    currentSubject: 'mathematics', currentSubjectIndex: 0, subjectsCompleted: [], subjectStart: 0,
    isStreaming: false,
    displayMessages: [
      msg('1', 'assistant', 'What is 3 groups of 4?'),
      msg('2', 'user', '12'),
      msg('3', 'assistant', 'Yes. What is 5 groups of 6?'),
    ],
  })
}

const posts = (part: string) => fetchMock.mock.calls
  .filter(([u, i]) => String(u).includes(part) && i?.method === 'POST')
  .map(([u, i]) => ({ url: String(u), body: JSON.parse(String(i!.body)) }))

function fromMore(container: HTMLElement, name: string) {
  const header = container.querySelector('header')!
  fireEvent.click(within(header).getByRole('button', { name: en.tutorSession.more }))
  fireEvent.click(within(header).getByRole('button', { name }))
}

beforeEach(() => { vi.stubGlobal('fetch', fetchMock); fetchMock.mockClear() })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('the saved place', () => {
  it('is sent for a child signing out, with lesson saving off', async () => {
    seed('child', ['mathematics', 'art_music'])
    const { container } = render(<MemoryRouter><TutorSession /></MemoryRouter>)
    fromMore(container, en.tutorSession.logoutTooltip)
    await waitFor(() => expect(posts('/lesson-bookmarks/')).toHaveLength(1))
    const [sent] = posts('/lesson-bookmarks/')
    expect(sent.url).toContain('/lesson-bookmarks/Ada')
    expect(sent.body.subject).toBe('mathematics')
    expect(sent.body.messages.map((m: { content: string }) => m.content))
      .toEqual(['What is 3 groups of 4?', '12', 'Yes. What is 5 groups of 6?'])
    expect(posts('/transcripts/')).toHaveLength(0)
  })

  it('is sent on moving on, and the next subject\'s first words still belong to it', async () => {
    seed('child', ['mathematics', 'art_music'])
    const { container } = render(<MemoryRouter><TutorSession /></MemoryRouter>)
    // The chat opens the new subject in the same commit, before the save runs.
    act(() => {
      useSessionStore.getState().nextSubject()
      useSessionStore.getState().startAssistantStream()
    })
    await waitFor(() => expect(posts('/lesson-bookmarks/')).toHaveLength(1))
    expect(posts('/lesson-bookmarks/')[0].body.subject).toBe('mathematics')
    act(() => {
      useSessionStore.getState().appendAssistantChunk('Look at this painting.')
      useSessionStore.getState().finalizeAssistantMessage()
      useSessionStore.getState().addUserMessage('A field')
      useSessionStore.getState().finalizeAssistantMessage()
    })
    fromMore(container, en.tutorSession.logoutTooltip)
    await waitFor(() => expect(posts('/lesson-bookmarks/')).toHaveLength(2))
    expect(posts('/lesson-bookmarks/')[1].body).toEqual({
      subject: 'art_music',
      messages: [
        { role: 'assistant', content: 'Look at this painting.' },
        { role: 'user', content: 'A field' },
      ],
    })
  })

  it('marks an error card as an aside, which never supplies the question', async () => {
    seed('child', ['mathematics'])
    act(() => useSessionStore.setState((s) => ({
      displayMessages: [...s.displayMessages,
        { ...msg('4', 'assistant', 'Did your Wi-Fi drop?'), tool: 'error' }],
    })))
    const { container } = render(<MemoryRouter><TutorSession /></MemoryRouter>)
    fromMore(container, en.tutorSession.logoutTooltip)
    await waitFor(() => expect(posts('/lesson-bookmarks/')).toHaveLength(1))
    expect(posts('/lesson-bookmarks/')[0].body.messages.map((m: { aside?: boolean }) => !!m.aside))
      .toEqual([false, false, false, true])
  })

  it('sends a faith card as an aside, and counts an earlier card when finding the next subject\'s start', async () => {
    seed('child', ['mathematics', 'art_music'])
    act(() => useSessionStore.setState((s) => ({
      displayMessages: [{ ...msg('0', 'assistant', 'Did your Wi-Fi drop?'), tool: 'error' }, ...s.displayMessages],
    })))
    const { container } = render(<MemoryRouter><TutorSession /></MemoryRouter>)
    act(() => useSessionStore.getState().nextSubject())
    await waitFor(() => expect(posts('/lesson-bookmarks/')).toHaveLength(1))
    act(() => useSessionStore.setState((s) => ({
      displayMessages: [...s.displayMessages,
        msg('5', 'assistant', 'Look at this painting.'),
        { ...msg('6', 'assistant', 'Who do you thank for it?'), tool: 'connect_to_faith' },
        msg('7', 'user', 'A field')],
    })))
    fromMore(container, en.tutorSession.logoutTooltip)
    await waitFor(() => expect(posts('/lesson-bookmarks/')).toHaveLength(2))
    expect(posts('/lesson-bookmarks/')[1].body.messages).toEqual([
      { role: 'assistant', content: 'Look at this painting.' },
      { role: 'assistant', content: 'Who do you thank for it?', aside: true },
      { role: 'user', content: 'A field' },
    ])
  })

  it('sends the whole visit uncut, after the saved conversation', async () => {
    seed('child', ['mathematics'])
    useSessionStore.setState((s) => ({
      sessionConfig: { ...s.sessionConfig!, save_lesson_conversations: true },
      displayMessages: Array.from({ length: 80 }, (_, i) =>
        msg(String(i), i % 2 ? 'user' : 'assistant', `${i} ${'word '.repeat(400)}end`)),
    }))
    const { container } = render(<MemoryRouter><TutorSession /></MemoryRouter>)
    fromMore(container, en.tutorSession.logoutTooltip)
    await waitFor(() => expect(posts('/lesson-bookmarks/')).toHaveLength(1))
    const order = fetchMock.mock.calls.map(([u]) => String(u))
      .filter((u) => /transcripts|lesson-bookmarks/.test(u))
    expect(order[0]).toContain('/transcripts/')
    // The server holds a whole visit back for one safety line, so it must see all of it.
    const sent = posts('/lesson-bookmarks/')[0].body.messages
    expect(sent).toHaveLength(80)
    expect(sent[0].content.startsWith('0 word')).toBe(true)
    // Too big for a keepalive request, which the browser would refuse.
    const place = fetchMock.mock.calls.find(([u]) => String(u).includes('/lesson-bookmarks/'))!
    expect(place[1]!.keepalive).toBe(false)
  })

  it('keeps a short save alive, and tries again without it if the browser refuses', async () => {
    const usual = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation((url: string, init?: RequestInit) =>
      String(url).includes('/lesson-bookmarks/') && init?.keepalive
        ? Promise.reject(new TypeError('keepalive budget'))
        : usual(url, init))
    seed('child', ['mathematics'])
    const { container } = render(<MemoryRouter><TutorSession /></MemoryRouter>)
    fromMore(container, en.tutorSession.logoutTooltip)
    await waitFor(() => expect(posts('/lesson-bookmarks/')).toHaveLength(2))
    const sends = fetchMock.mock.calls.filter(([u]) => String(u).includes('/lesson-bookmarks/'))
    expect(sends.map(([, i]) => i!.keepalive)).toEqual([true, false])
    fetchMock.mockImplementation(usual)
  })

  it('is not sent when the child said nothing', () => {
    seed('child', ['mathematics'])
    useSessionStore.setState({ displayMessages: [msg('1', 'assistant', 'What is 3 groups of 4?')] })
    const { container } = render(<MemoryRouter><TutorSession /></MemoryRouter>)
    fromMore(container, en.tutorSession.logoutTooltip)
    expect(posts('/lesson-bookmarks/')).toHaveLength(0)
  })
})

describe('a parent ending on the subject they are in', () => {
  it('reports that subject to the summary', async () => {
    seed('parent', ['mathematics'])
    const { container } = render(<MemoryRouter><TutorSession /></MemoryRouter>)
    fromMore(container, en.tutorSession.endSessionTooltip)
    await waitFor(() => expect(posts('/tutor/summary')).toHaveLength(1))
    expect(posts('/tutor/summary')[0].body.subjects_completed).toEqual(['mathematics'])
  })

  it('asks for the summary only after the place is saved, so the summary\'s note stands', async () => {
    let finish!: () => void
    const usual = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation((url: string, init?: RequestInit) => String(url).includes('/lesson-bookmarks/')
      ? new Promise<Response>((r) => { finish = () => r(json({ saved: true })) })
      : usual(url, init))
    seed('parent', ['mathematics'])
    const { container } = render(<MemoryRouter><TutorSession /></MemoryRouter>)
    fromMore(container, en.tutorSession.endSessionTooltip)
    await waitFor(() => expect(posts('/lesson-bookmarks/')).toHaveLength(1))
    await act(() => new Promise((r) => setTimeout(r, 30)))
    expect(posts('/tutor/summary')).toHaveLength(0)
    // A sign-out during the wait must not empty what the summary is written from.
    act(() => useSessionStore.setState({ displayMessages: [] }))
    await act(async () => finish())
    await waitFor(() => expect(posts('/tutor/summary')).toHaveLength(1))
    expect(posts('/tutor/summary')[0].body.conversation_history.length).toBeGreaterThan(0)
    fetchMock.mockImplementation(usual)
  })
})
