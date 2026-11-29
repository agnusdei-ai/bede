/**
 * Essay Studio's button is in the lesson's top bar on every subject (owner
 * direction 2026-11-29), and starting an essay there opens the studio the
 * chat draws, through the store. This renders the real TutorSession on
 * Morning Time, the subject every session opens on.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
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

const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  if (url.includes('/essay-studio/') && url.includes('/status')) {
    return json({ available: true, reason: null, persistence: 'saved', stage_band: 'logic', active: null,
      suggested: 'narrative', exercises: [{ id: 'narrative', label: 'Narrative' }] })
  }
  if (url.endsWith('/drafts') && init?.method === 'POST') return json({ id: 'd7', version: 1 }, 201)
  return json({}, 404)
})

const PLAN = {
  student_name: 'Ada', grade: '7', grade_stage: '6-8',
  subjects: ['morning_time', 'mathematics', 'language_arts'],
  session_cap_minutes: 120,
} as unknown as SessionConfig

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock)
  fetchMock.mockClear()
  useSessionStore.setState({
    token: 'tok', role: 'child', sessionConfig: PLAN, essayDraftId: null,
    sessionStartedAt: new Date(), subjectStartedAt: new Date(),
    currentSubject: 'morning_time', currentSubjectIndex: 0,
  })
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('the Essay Studio button in the top bar', () => {
  it('is in the header on Morning Time and opens a Language Arts essay', async () => {
    const { container } = render(<MemoryRouter><TutorSession /></MemoryRouter>)
    const header = container.querySelector('header')!
    fireEvent.click(within(header).getByRole('button', { name: en.essayStudio.title }))
    fireEvent.click(await screen.findByRole('button', { name: en.essayStudio.cardStart }))
    await waitFor(() => expect(useSessionStore.getState().essayDraftId).toBe('d7'))
    const post = fetchMock.mock.calls.find(([u, i]) => String(u).endsWith('/drafts') && i?.method === 'POST')!
    expect(JSON.parse(String(post[1]!.body))).toMatchObject({ subject: 'language_arts' })
  })
})
