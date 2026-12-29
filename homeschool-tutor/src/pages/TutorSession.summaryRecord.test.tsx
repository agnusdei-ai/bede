/**
 * What "End session & generate summary" tells the server: every subject that
 * was taught, the one still open included, and enough minutes to reach back to
 * the first answer. The summary's math movement and saved place depend on both.
 */
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'

vi.mock('../components/SocraticChat', () => ({ default: () => null }))
vi.mock('../components/MeetBede', () => ({ default: () => null }))
vi.mock('../components/DebugOverlay', () => ({ default: () => null }))
vi.mock('../hooks/useMeetBede', () => ({ useMeetBede: () => ({ seen: true, markSeen: () => {} }) }))

import TutorSession from './TutorSession'

const fetchMock = vi.fn(async (url: string, _init?: RequestInit) =>
  new Response(JSON.stringify(String(url).endsWith('/tutor/summary') ? { summary: 'Done.' } : {}), {
    status: String(url).endsWith('/tutor/summary') ? 200 : 404,
    headers: { 'Content-Type': 'application/json' },
  }))

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

function endLesson() {
  const started = new Date(Date.now() - 10.5 * 60_000)
  useSessionStore.setState({
    token: 'tok', role: 'parent',
    sessionConfig: {
      student_name: 'Ada', grade: '3', grade_stage: '3-5',
      subjects: ['mathematics', 'art_music'], session_cap_minutes: 120,
    } as unknown as SessionConfig,
    essayDraftId: null, oratorsStudioOpen: false,
    sessionStartedAt: started, subjectStartedAt: started,
    currentSubject: 'mathematics', currentSubjectIndex: 0, subjectsCompleted: [], subjectStart: 0,
    displayMessages: [], isStreaming: false,
  })
  const { container } = render(
    <MemoryRouter initialEntries={['/session']}>
      <Routes><Route path="/session" element={<TutorSession />} /></Routes>
    </MemoryRouter>,
  )
  const header = container.querySelector('header')!
  fireEvent.click(within(header).getByRole('button', { name: i18n.t('tutorSession.more') }), { detail: 1 })
  const more = within(header).getByRole('group', { name: i18n.t('tutorSession.more') })
  fireEvent.click(within(more).getByRole('button', { name: i18n.t('tutorSession.endSessionTooltip') }), { detail: 1 })
}

describe('the parent summary request', () => {
  it('names the subject still open and rounds the minutes up', async () => {
    vi.stubGlobal('fetch', fetchMock)
    endLesson()
    await screen.findByText('Done.')
    const call = fetchMock.mock.calls.find(([u]) => String(u).endsWith('/tutor/summary'))!
    const body = JSON.parse(String(call[1]!.body))
    expect(body.subjects_completed).toEqual(['mathematics'])
    expect(body.duration_minutes).toBe(11)
  })

  // The server gives one answer for notes it withheld and notes it could not
  // write. The screen says one neutral line for both: no cause, no retry.
  it.each(['en', 'es'])('says only that there are no notes, whatever the reason (%s)', async (lang) => {
    await i18n.changeLanguage(lang)
    const line = i18n.t('tutorSession.unableToGenerateSummary')
    expect(line).not.toMatch(/API|connection|conexi|again|nuevo|safe|segur|private|privad/i)
    for (const [status, detail] of [[503, 'one reason'], [500, 'another reason']] as const) {
      vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ detail }), { status })))
      endLesson()
      expect(await screen.findByText(line)).toBeTruthy()
      expect(screen.queryByText(new RegExp(detail))).toBeNull()
      cleanup()
    }
    await i18n.changeLanguage('en')
  })
})
