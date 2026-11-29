/**
 * A reload keeps the saved plan but not the session, and must start one.
 *
 * Found by the Essay Studio browser journey: a grade 4 learner whose plan was
 * only Language Arts reloaded the page and came back to Morning Time, the
 * store's default subject, with no session start time. With no start time
 * the session cap and the mandatory hourly break never run (getPhase reads a
 * null start as "study" forever). This renders the real TutorSession with a
 * persisted plan and no session, and checks it starts one from the plan.
 */
import { render, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'

vi.mock('../components/SocraticChat', () => ({ default: () => null }))
vi.mock('../components/MeetBede', () => ({ default: () => null }))
vi.mock('../services/api', async (orig) => ({
  ...(await orig<typeof import('../services/api')>()),
  isFeedbackEnabled: () => Promise.resolve(false),
  fetchStudentConfig: vi.fn(),
}))

import TutorSession from './TutorSession'

const PLAN = {
  student_name: 'Sample Writer',
  grade: '4',
  subjects: ['language_arts'],
  session_cap_minutes: 120,
} as unknown as SessionConfig

describe('TutorSession after a reload', () => {
  beforeEach(() => {
    useSessionStore.setState({
      token: 'tok', role: 'child', sessionConfig: PLAN,
      sessionStartedAt: null, subjectStartedAt: null,
      currentSubject: 'morning_time', currentSubjectIndex: 0,
    })
  })

  it('starts a session from the saved plan instead of the default subject', async () => {
    render(<MemoryRouter><TutorSession /></MemoryRouter>)
    await waitFor(() => expect(useSessionStore.getState().sessionStartedAt).not.toBeNull())
    expect(useSessionStore.getState().currentSubject).toBe('language_arts')
  })

  it('does not restart a session that is already running', async () => {
    const started = new Date(Date.now() - 10 * 60_000)
    useSessionStore.setState({ sessionStartedAt: started, currentSubject: 'language_arts' })
    render(<MemoryRouter><TutorSession /></MemoryRouter>)
    await new Promise((r) => setTimeout(r, 20))
    expect(useSessionStore.getState().sessionStartedAt).toBe(started)
  })
})
