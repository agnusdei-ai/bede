/**
 * Opt-in lesson saving, through the real TutorSession: a subject is saved as
 * the child moves on, the rest when they sign out, each line once, and
 * nothing at all unless the parent turned saving on. See
 * utils/lessonSaving.ts and routers/transcripts.py (which enforces the SAVED
 * setting on its own).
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

const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => json({}, 404))

const plan = (save: boolean) => ({
  student_name: 'Ada', grade: '4', grade_stage: '3-5',
  subjects: ['history', 'mathematics'],
  session_cap_minutes: 120,
  save_lesson_conversations: save,
}) as unknown as SessionConfig

const msg = (id: string, role: 'user' | 'assistant' | 'system', content: string) =>
  ({ id, role, content, timestamp: new Date('2026-11-29T10:00:00Z') })

function seed(save: boolean) {
  useSessionStore.setState({
    token: 'tok', role: 'child', sessionConfig: plan(save), essayDraftId: null,
    sessionStartedAt: new Date(), subjectStartedAt: new Date(),
    currentSubject: 'history', currentSubjectIndex: 0, subjectsCompleted: [], subjectStart: 0,
    displayMessages: [
      msg('1', 'assistant', 'What did you notice about Rome?'),
      msg('2', 'user', 'It had seven hills'),
    ],
  })
}

/** Opens the top bar's More menu and returns its Log out row. */
function logOutButton(container: HTMLElement): HTMLElement {
  const header = container.querySelector('header')!
  fireEvent.click(within(header).getByRole('button', { name: en.tutorSession.more }))
  return within(header).getByRole('button', { name: en.tutorSession.logoutTooltip })
}

const saves = () => fetchMock.mock.calls
  .filter(([u, i]) => String(u).includes('/transcripts/') && i?.method === 'POST')
  .map(([, i]) => JSON.parse(String(i!.body)))

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock)
  fetchMock.mockClear()
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('lesson saving in the real session', () => {
  it('saves the finished subject on moving on, then the rest on sign-out, each line once', async () => {
    seed(true)
    const { container } = render(<MemoryRouter><TutorSession /></MemoryRouter>)

    act(() => { useSessionStore.getState().nextSubject() })
    await waitFor(() => expect(saves()).toHaveLength(1))
    expect(saves()[0]).toMatchObject({ student_name: 'Ada', subjects: ['history'] })
    expect(saves()[0].messages.map((m: { content: string }) => m.content))
      .toEqual(['What did you notice about Rome?', 'It had seven hills'])

    act(() => {
      useSessionStore.setState((s) => ({
        displayMessages: [...s.displayMessages, msg('3', 'user', '[START]'), msg('4', 'assistant', 'Count by fives with me')],
      }))
    })
    // Log out is a row in the top bar's More menu (rebuilt after the demo's).
    fireEvent.click(logOutButton(container))
    await waitFor(() => expect(saves()).toHaveLength(2))
    expect(saves()[1].subjects).toEqual(['mathematics'])
    // The sentinel and the system "Moving to" note are not saved, and the
    // first subject's lines are not sent again.
    expect(saves()[1].messages.map((m: { content: string }) => m.content)).toEqual(['Count by fives with me'])
  })

  it('sends nothing when the parent has not turned saving on', async () => {
    seed(false)
    const { container } = render(<MemoryRouter><TutorSession /></MemoryRouter>)
    act(() => { useSessionStore.getState().nextSubject() })
    fireEvent.click(logOutButton(container))
    await new Promise((r) => setTimeout(r, 20))
    expect(saves()).toHaveLength(0)
  })
})
