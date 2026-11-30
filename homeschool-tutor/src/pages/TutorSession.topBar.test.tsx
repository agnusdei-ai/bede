/**
 * The lesson top bar, rebuilt after the demo's (#941), through the real
 * TutorSession: every control the old one-row bar held is still reachable,
 * in the bar or as a row in its More menu, and each still does what it did.
 * The layout at real widths and text sizes was measured in Chromium (see
 * utils/lessonHeaderLayout.test.ts); jsdom evaluates no CSS.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import en from '../i18n/locales/en.json'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import * as L from '../utils/lessonHeaderLayout'

vi.mock('../components/SocraticChat', () => ({ default: () => null }))
vi.mock('../components/MeetBede', () => ({ default: () => <div data-testid="meet-bede" /> }))
vi.mock('../components/FeedbackModal', () => ({ default: () => <div data-testid="feedback-modal" /> }))
vi.mock('../components/DebugOverlay', () => ({ default: () => <div data-testid="debug-overlay" /> }))
// Seen once already, so the lesson (not the introduction) is on screen.
vi.mock('../hooks/useMeetBede', () => ({ useMeetBede: () => ({ seen: true, markSeen: () => {} }) }))

import TutorSession from './TutorSession'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

let feedbackOn = true
const fetchMock = vi.fn(async (url: string) => {
  const u = String(url)
  if (u.endsWith('/feedback/enabled')) return json({ enabled: feedbackOn })
  if (u.includes('/orators-studio/') && u.endsWith('/status')) return json({ available: true, reason: null })
  if (u.endsWith('/tutor/summary')) return json({ summary: 'A good morning.' })
  return json({}, 404)
})

const plan = (extra: Partial<SessionConfig> = {}) => ({
  student_name: 'Ada', grade: '7', grade_stage: '6-8',
  subjects: ['morning_time', 'mathematics', 'language_arts'],
  session_cap_minutes: 120,
  ...extra,
}) as unknown as SessionConfig

function seed(role: 'child' | 'parent', extra: Partial<SessionConfig> = {}) {
  useSessionStore.setState({
    token: 'tok', role, sessionConfig: plan(extra), essayDraftId: null, oratorsStudioOpen: false,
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
        <Route path="/" element={<div data-testid="login-screen" />} />
      </Routes>
    </MemoryRouter>,
  )
  return container.querySelector('header')!
}

/** Opens More and returns its panel. */
function openMore(header: HTMLElement): HTMLElement {
  fireEvent.click(within(header).getByRole('button', { name: en.tutorSession.more }), { detail: 1 })
  return within(header).getByRole('group', { name: en.tutorSession.more })
}

beforeEach(() => {
  feedbackOn = true
  vi.stubGlobal('fetch', fetchMock)
  fetchMock.mockClear()
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('the lesson top bar', () => {
  it('is the size container the layout is measured against', () => {
    seed('child')
    const header = renderSession()
    expect(header.className).toBe(L.HEADER_CLASS)
  })

  it('wires every bar control to the layout that sizes it by the bar\'s width', () => {
    seed('child')
    const header = renderSession()
    const hasClass = (el: Element | null, cls: string) => expect(el?.getAttribute('class')).toBe(cls)
    const essay = within(header).getByRole('button', { name: en.essayStudio.title })
    const [short, full] = Array.from(essay.querySelectorAll('span'))
    hasClass(short, L.ESSAY_SHORT_LABEL_CLASS)
    hasClass(full, L.ESSAY_FULL_LABEL_CLASS)
    expect(essay.className).toContain(L.NARROW_BUTTON_PADDING_CLASS)
    hasClass(essay.closest('[data-testid="essay-entry"]')!.parentElement, L.ESSAY_SLOT_CLASS)
    const orator = within(header).getByRole('button', { name: en.oratorsStudio.title })
    hasClass(orator.querySelector('span'), L.ORATOR_LABEL_CLASS)
    hasClass(orator.closest('[data-testid="orator-entry"]')!.parentElement, L.ORATOR_SLOT_CLASS)
    const more = within(header).getByRole('button', { name: en.tutorSession.more })
    hasClass(more.querySelector('span'), L.MORE_WORD_CLASS)
    hasClass(more.closest('[data-testid="more-menu"]')!.parentElement, L.MORE_SLOT_CLASS)
    const subject = within(header).getByRole('button', { name: new RegExp(en.tutorSession.learningSubject) })
    hasClass(subject, L.SUBJECT_BUTTON_CLASS)
    hasClass(subject.parentElement, L.LESSON_CLASS)
    hasClass(within(header).getByRole('timer').parentElement, L.STATUS_CLASS)
    hasClass(essay.closest('[data-testid="essay-entry"]')!.parentElement!.parentElement, L.ACTIONS_CLASS)
    hasClass(within(header).getByText('Ada'), L.NAME_CLASS)
  })

  it('keeps the subject, the clock and both studios in the bar, beside More', () => {
    seed('child')
    const header = renderSession()
    within(header).getByRole('button', { name: new RegExp(en.tutorSession.learningSubject) })
    within(header).getByRole('timer')
    within(header).getByRole('button', { name: en.essayStudio.title })
    within(header).getByRole('button', { name: en.oratorsStudio.title })
    within(header).getByRole('button', { name: en.tutorSession.more })
  })

  it('moves the rest into More, for a child', async () => {
    seed('child')
    const header = renderSession()
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    const more = openMore(header)
    // Bar-level icons are gone from the bar itself.
    const outside = within(header).getAllByRole('button').filter((b) => !more.contains(b))
    for (const name of [en.tutorSession.logoutTooltip, en.tutorSession.meetBedeAgainTooltip, en.tutorSession.feedback]) {
      expect(outside.some((b) => b.textContent?.trim() === name)).toBe(false)
    }
    const names = within(more).getAllByRole('button').map((b) => b.textContent?.trim())
    await waitFor(() => expect(within(more).getByRole('button', { name: en.tutorSession.feedback })).toBeTruthy())
    expect(names).toEqual(expect.arrayContaining([
      en.oratorsStudio.title, en.themePicker.backgroundTheme, en.tutorSession.meetBedeAgainTooltip,
      en.tutorSession.logoutTooltip, en.chat.debugShow,
    ]))
    // A parent's control is not offered to a child.
    expect(within(more).queryByRole('button', { name: en.tutorSession.endSessionTooltip })).toBeNull()
    // The name heads the menu, since a phone's bar has no room for it.
    expect(within(more).getByText('Ada')).toBeTruthy()
  })

  it('every More row is named by the words it shows', async () => {
    seed('parent')
    const header = renderSession()
    const more = openMore(header)
    await within(more).findByRole('button', { name: en.tutorSession.feedback })
    for (const b of within(more).getAllByRole('button')) {
      const shown = b.textContent?.trim() ?? ''
      expect(shown.length, b.outerHTML).toBeGreaterThan(0)
      const label = b.getAttribute('aria-label')
      // An aria-label may add to the visible name, never replace it.
      if (label) expect(label.startsWith(shown), `${label} / ${shown}`).toBe(true)
      expect(b.className).toContain('min-h-[44px]')
    }
  })

  it('offers a parent End session in More, and it ends the session with a summary', async () => {
    seed('parent')
    const header = renderSession()
    const more = openMore(header)
    expect(within(more).queryByRole('button', { name: en.tutorSession.meetBedeAgainTooltip })).toBeNull()
    fireEvent.click(within(more).getByRole('button', { name: en.tutorSession.endSessionTooltip }), { detail: 1 })
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).endsWith('/tutor/summary'))).toBe(true))
    expect(await screen.findByText(en.tutorSession.summaryTitle)).toBeTruthy()
  })

  it('Log out in More signs out and goes to the login screen', () => {
    seed('child')
    const header = renderSession()
    fireEvent.click(within(openMore(header)).getByRole('button', { name: en.tutorSession.logoutTooltip }), { detail: 1 })
    expect(useSessionStore.getState().token).toBeNull()
    expect(screen.getByTestId('login-screen')).toBeTruthy()
  })

  it('Meet Bede again in More reopens the introduction', () => {
    seed('child')
    const header = renderSession()
    expect(screen.queryByTestId('meet-bede')).toBeNull()
    fireEvent.click(within(openMore(header)).getByRole('button', { name: en.tutorSession.meetBedeAgainTooltip }), { detail: 1 })
    expect(screen.getByTestId('meet-bede')).toBeTruthy()
  })

  it('Feedback in More opens the feedback form, and is offered only where feedback is set up', async () => {
    seed('child')
    let header = renderSession()
    let more = openMore(header)
    fireEvent.click(await within(more).findByRole('button', { name: en.tutorSession.feedback }), { detail: 1 })
    expect(screen.getByTestId('feedback-modal')).toBeTruthy()
    cleanup()
    feedbackOn = false
    seed('child')
    header = renderSession()
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    more = openMore(header)
    await new Promise((r) => setTimeout(r, 10))
    expect(within(more).queryByRole('button', { name: en.tutorSession.feedback })).toBeNull()
  })

  it('the debug toggle in More shows and hides the debug panel', () => {
    seed('child')
    const header = renderSession()
    fireEvent.click(within(openMore(header)).getByRole('button', { name: en.chat.debugShow }), { detail: 1 })
    expect(screen.getByTestId('debug-overlay')).toBeTruthy()
    const toggle = within(openMore(header)).getByRole('button', { name: en.chat.debugHide })
    // The changing name says the state; aria-pressed as well would announce it twice.
    expect(toggle.hasAttribute('aria-pressed')).toBe(false)
    fireEvent.click(toggle, { detail: 1 })
    expect(screen.queryByTestId('debug-overlay')).toBeNull()
  })

  it('keeps the debug toggle last, set apart behind a divider', () => {
    seed('parent')
    const header = renderSession()
    const rows = within(openMore(header)).getAllByRole('button')
    const debug = rows[rows.length - 1]
    expect(debug.textContent?.trim()).toBe(en.chat.debugShow)
    expect(debug.parentElement?.className).toContain('border-t')
  })

  it('respects the appearance lock: no theme row for a child, still one for a parent', () => {
    seed('child', { appearance_locked: true })
    let header = renderSession()
    expect(within(openMore(header)).queryByRole('button', { name: /^Background theme/ })).toBeNull()
    cleanup()
    seed('parent', { appearance_locked: true })
    header = renderSession()
    within(openMore(header)).getByRole('button', { name: /^Background theme/ })
  })

  it("Orator's Studio's More row opens its panel in place, then the studio", async () => {
    seed('child')
    const header = renderSession()
    const more = openMore(header)
    const row = within(within(more).getByTestId('orator-entry-menu')).getByRole('button', { name: en.oratorsStudio.title })
    fireEvent.click(row, { detail: 1 })
    fireEvent.click(await within(more).findByRole('button', { name: en.oratorsStudio.open }), { detail: 1 })
    expect(useSessionStore.getState().oratorsStudioOpen).toBe(true)
    expect(within(header).queryByRole('group', { name: en.tutorSession.more })).toBeNull()
  })
})
